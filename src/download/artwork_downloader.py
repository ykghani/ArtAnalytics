import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional, Dict, List, Any
from pathlib import Path
import requests
from sqlalchemy.exc import OperationalError

from ..config import Settings, settings
from ..database.database import Database
from ..database.models import Base
from ..database.repository import ArtworkRepository
from ..museums.base import MuseumAPIClient, MuseumImageProcessor
from ..museums.aic import AICProgressTracker
from ..museums.met import MetProgressTracker
from ..museums.cma import CMAProgressTracker
from ..museums.schemas import ArtworkMetadata
from .progress_tracker import BaseProgressTracker, ProgressState
from ..utils import setup_logging
from .jev_scoring import score_batch

# Import quality scoring from shared package
from artserve_shared.quality_scoring import (
    calculate_quality_scores_for_all_displays,
    calculate_average_quality_score,
)


class IncompleteDownloadError(RuntimeError):
    """The run stopped before the end of the collection."""


class ArtworkDownloader:
    """Generic artwork downloader that works with any museum API client."""

    def __init__(
        self,
        client: MuseumAPIClient,
        image_processor: MuseumImageProcessor,
        progress_tracker: BaseProgressTracker,
        settings=Settings,
    ):
        self.client = client
        self.image_processor = image_processor
        self.progress_tracker = progress_tracker
        self.settings = settings
        self.logger = setup_logging(settings.logs_dir, settings.log_level, None)
        self.rate_limit_delay = (
            1 / settings.rate_limit_delay if settings.rate_limit_delay > 0 else 1.0
        )
        self.max_retries = settings.max_retries
        self.error_rate_delay = settings.error_retry_delay
        self.batch_size = settings.batch_size
        self.max_downloads = settings.max_downloads
        self.max_storage_bytes = (
            int(settings.max_storage_gb * 1024 * 1024 * 1024)
            if settings.max_storage_gb
            else None
        )

        self._retry_count = 0
        self._download_count = 0
        self._total_size_bytes = 0
        self._download_images = False
        self._reached_end = False
        self._stop_reason: Optional[str] = None
        self._saved_position: Dict[str, Any] = {}

        # Initialize database and museums (one-time setup)
        self.db = Database(settings.database_path)
        self.db.create_tables()
        with self.db.session_scope() as session:
            self.db.init_museums(session)

    def _check_limits(self, new_size_bytes: int = 0) -> bool:
        """Check if downloading another image would exceed capacity limits."""
        if self.max_downloads and self._download_count >= self.max_downloads:
            logging.warning(f"Maximum download count ({self.max_downloads}) reached")
            return False

        if self.max_storage_bytes:
            projected_total = self._total_size_bytes + new_size_bytes
            if projected_total > self.max_storage_bytes:
                logging.warning(
                    f"Max storage limit reached. "
                    f"({self._total_size_bytes / (1024**3):.2f}GB / "
                    f"{self.max_storage_bytes / (1024**3):.2f}GB)"
                )
                return False

        return True

    def _should_retry(self, error: Exception) -> bool:
        """Determine if we should retry the download based on error type and retry count."""
        if self._retry_count >= self.max_retries:
            return False

        retriable_errors = (
            "timeout",
            "connection error",
            "network",
            "500",
            "502",
            "503",
            "504",
        )

        error_str = str(error).lower()
        return any(err in error_str for err in retriable_errors)

    def _get_image_data(self, artwork_metadata: ArtworkMetadata) -> Optional[bytes]:
        """Get image data for artwork"""
        try:
            # Check for primary image URL first
            if artwork_metadata.primary_image_url:
                time.sleep(self.rate_limit_delay)
                response = self.client.session.get(artwork_metadata.primary_image_url, timeout=30)
                response.raise_for_status()
                return response.content

            # Legacy/compatibility for AIC image_id if needed
            elif hasattr(artwork_metadata, "image_id") and artwork_metadata.image_id:
                url = self.client.build_image_url(artwork_metadata.image_id)
                response = self.client.session.get(url, timeout=30)
                response.raise_for_status()
                return response.content

            return None

        except Exception as e:
            self.logger.error(f"Error downloading image: {e}")
            return None

    def download_artwork(self, artwork_metadata: ArtworkMetadata) -> None:
        """Download and process a single artwork."""
        try:
            artwork_info = f"{self.client.museum_info.name} ID: {artwork_metadata.id} '{artwork_metadata.title}' by '{artwork_metadata.artist}"

            # Check if artwork exists in database
            existing_artwork = self.artwork_repo.get_artwork(
                self.client.museum_info.code, artwork_metadata.id
            )

            if existing_artwork and existing_artwork.image_path:
                self.logger.debug(f"Artwork {artwork_info} already exists in database")
                self.progress_tracker.log_status(
                    artwork_metadata.id, "skipped", "Already in database"
                )
                return

            if not artwork_metadata.is_public_domain:
                self.logger.debug("Skipping non-public domain artwork")
                self.progress_tracker.log_status(
                    artwork_metadata.id, "skipped", "Not public domain"
                )
                return

            # Process artwork
            if image_data := self._get_image_data(artwork_metadata):
                image_size = len(image_data)
                if not self._check_limits(image_size):
                    self.logger.progress("Download limits reached")
                    self.progress_tracker.log_status(
                        artwork_metadata.id, "skipped", "Download limits reached"
                    )
                    return

                # Process image and capture dimensions
                filepath, width, height = self.image_processor.process_image(
                    image_data, artwork_metadata
                )

                # Calculate quality scores for all display types
                quality_scores = calculate_quality_scores_for_all_displays(width, height)
                avg_score = calculate_average_quality_score(quality_scores)

                # Store dimensions and quality scores in metadata
                artwork_metadata.image_pixel_width = width
                artwork_metadata.image_pixel_height = height
                artwork_metadata.quality_scores = quality_scores
                artwork_metadata.quality_score = avg_score

                # Save to database
                self.artwork_repo.create_or_update_artwork(
                    metadata=artwork_metadata,
                    museum_code=self.client.museum_info.code,
                    image_path=str(filepath),
                )

                self._update_download_stats(image_size)
                self.progress_tracker.log_status(artwork_metadata.id, "success")
                self.logger.artwork(f"Successfully processed artwork: {artwork_info}")
            else:
                self.logger.debug(f"No image available for {artwork_info}")
                self.progress_tracker.log_status(
                    artwork_metadata.id, "skipped", "No image available"
                )
                return

        except Exception as e:
            error_msg = f"Failed to process {artwork_info}: {str(e)}"
            self.logger.error(error_msg)
            self._handle_error(artwork_metadata.id, str(e))

    def _update_download_stats(self, size_bytes: int) -> None:
        """Update download statistics."""
        self._download_count += 1
        self._total_size_bytes += size_bytes

    def download_collection(self, params: Dict[str, Any], limit: Optional[int] = None) -> None:
        """Download all artwork matching the given parameters with batched commits.

        Args:
            params: Query parameters for filtering artworks
            limit: Optional maximum number of artworks to download
        """
        self.logger.progress(
            f"Starting collection download for {self.client.museum_info.name}"
        )
        consecutive_errors = 0
        max_consecutive_errors = 10

        # Batch processing buffers
        batch_buffer = []
        download_images = getattr(self.settings, 'download_images', True)  # Default True for backward compatibility
        self._download_images = download_images

        # Track successful downloads for limit enforcement
        successful_downloads = 0

        # Last resume point with everything before it committed
        self._saved_position = self.progress_tracker.snapshot_position()

        try:
            artwork_iterator = self.client.iter_collection(**params)

            with self.db.session_scope() as session:
                artwork_repo = ArtworkRepository(session)

                while True:
                    # Check if we've reached the limit
                    if limit and successful_downloads >= limit:
                        self.logger.progress(f"Reached download limit of {limit} artworks")
                        # Process remaining batch before ending
                        if batch_buffer:
                            self._process_batch(artwork_repo, batch_buffer, download_images)
                            batch_buffer.clear()
                        break

                    try:
                        artwork = next(artwork_iterator, None)
                    except Exception as e:
                        # A generator that raised is finished: calling next() on
                        # it again would look like the end of the collection.
                        self._process_batch(artwork_repo, batch_buffer, download_images)
                        batch_buffer.clear()
                        raise self._incomplete(f"collection listing failed: {e}") from e

                    try:
                        if artwork is None:
                            # Process remaining batch before ending
                            if batch_buffer:
                                self._process_batch(artwork_repo, batch_buffer, download_images)
                                batch_buffer.clear()
                            self.logger.progress("Reached end of collection")
                            self._reached_end = True
                            break

                        if self.progress_tracker.is_processed(artwork.id) or any(
                            m.id == artwork.id for m, _, _ in batch_buffer
                        ):
                            self.logger.debug(f"Skipping processed art ID: {artwork.id}")
                            continue

                        try:
                            # Prepare artwork for batching
                            result = self._prepare_artwork(artwork, download_images)
                            if result:
                                batch_buffer.append(result)
                                successful_downloads += 1
                                consecutive_errors = 0

                                # Process batch when it reaches batch_size
                                if len(batch_buffer) >= self.batch_size:
                                    self._process_batch(artwork_repo, batch_buffer, download_images)
                                    batch_buffer.clear()

                        except requests.exceptions.HTTPError as e:
                            consecutive_errors += 1
                            self.logger.error(
                                f"HTTP Error downloading artwork {artwork.id}: {str(e)}"
                            )

                            if consecutive_errors >= max_consecutive_errors:
                                self.logger.error("Exceeded max consecutive errors")
                                break

                            time.sleep(self.error_rate_delay)

                    except IncompleteDownloadError:
                        raise

                    except Exception as e:
                        consecutive_errors += 1
                        self.logger.error(f"Error in main download loop: {e}")

                        if consecutive_errors >= max_consecutive_errors:
                            self.logger.error(
                                "Too many consecutive errors, stopping download"
                            )
                            break

                        time.sleep(self.error_rate_delay)

        finally:
            # Force save any pending progress
            self.progress_tracker.force_save()

            summary = self._generate_summary_report()
            self._log_summary(summary)
            self._write_run_summary(summary)

    def _incomplete(self, reason: str) -> IncompleteDownloadError:
        """Record why the run stopped early and build the error to raise."""
        self._stop_reason = reason
        self.logger.error(f"Stopping before end of collection: {reason}")
        return IncompleteDownloadError(reason)

    def _prepare_artwork(
        self,
        artwork_metadata: ArtworkMetadata,
        download_images: bool
    ) -> Optional[tuple[ArtworkMetadata, str, Optional[str]]]:
        """
        Prepare artwork for batch processing.

        Returns:
            Tuple of (metadata, museum_code, image_path) if successful, None otherwise
        """
        try:
            artwork_info = f"{self.client.museum_info.name} ID: {artwork_metadata.id} '{artwork_metadata.title}' by '{artwork_metadata.artist}"

            # Filter: Public domain check
            if not artwork_metadata.is_public_domain:
                self.logger.debug("Skipping non-public domain artwork")
                self.progress_tracker.log_status(
                    artwork_metadata.id, "skipped", "Not public domain"
                )
                return None

            image_path = None
            if download_images:
                # Download and process image if enabled
                if image_data := self._get_image_data(artwork_metadata):
                    image_size = len(image_data)
                    if not self._check_limits(image_size):
                        self.logger.progress("Download limits reached")
                        self.progress_tracker.log_status(
                            artwork_metadata.id, "skipped", "Download limits reached"
                        )
                        return None

                    # Process image and capture dimensions
                    filepath, width, height = self.image_processor.process_image(
                        image_data, artwork_metadata
                    )
                    image_path = str(filepath)

                    # Calculate quality scores for all display types
                    quality_scores = calculate_quality_scores_for_all_displays(width, height)
                    avg_score = calculate_average_quality_score(quality_scores)

                    # Store dimensions and quality scores in metadata
                    artwork_metadata.image_pixel_width = width
                    artwork_metadata.image_pixel_height = height
                    artwork_metadata.quality_scores = quality_scores
                    artwork_metadata.quality_score = avg_score

                    self._update_download_stats(image_size)
                else:
                    self.logger.debug(f"No image available for {artwork_info}")
                    self.progress_tracker.log_status(
                        artwork_metadata.id, "skipped", "No image available"
                    )
                    return None

            # Calculate quality scores from metadata dimensions if not already set
            # (covers metadata-only museums like MIA where pixel dims come from the API)
            if (
                artwork_metadata.quality_score is None
                and artwork_metadata.image_pixel_width
                and artwork_metadata.image_pixel_height
                and artwork_metadata.image_pixel_width > 0
                and artwork_metadata.image_pixel_height > 0
            ):
                quality_scores = calculate_quality_scores_for_all_displays(
                    artwork_metadata.image_pixel_width, artwork_metadata.image_pixel_height
                )
                artwork_metadata.quality_scores = quality_scores
                artwork_metadata.quality_score = calculate_average_quality_score(quality_scores)

            # Not logged as a success yet: that waits for the database commit.
            self.logger.artwork(f"Prepared artwork for batch: {artwork_info}")

            return (artwork_metadata, self.client.museum_info.code, image_path)

        except Exception as e:
            error_msg = f"Failed to prepare {artwork_metadata.id}: {str(e)}"
            self.logger.error(error_msg)
            self._handle_error(artwork_metadata.id, str(e))
            return None

    def _process_batch(
        self,
        artwork_repo: ArtworkRepository,
        batch_buffer: List[tuple[ArtworkMetadata, str, Optional[str]]],
        download_images: bool
    ) -> None:
        """Process a batch of artworks with a single database commit.

        An artwork is logged as a success only once it is committed. If the
        database itself is failing, rewind to the last committed point and stop
        rather than crawl on without saving anything.
        """
        if not batch_buffer:
            return

        unsaved = {metadata.id: metadata for metadata, _, _ in batch_buffer}

        def mark_saved(metadata: ArtworkMetadata) -> None:
            self.progress_tracker.log_status(metadata.id, "success")
            unsaved.pop(metadata.id, None)

        def stop(error: Exception) -> IncompleteDownloadError:
            self.progress_tracker.rewind(self._saved_position, list(unsaved))
            return self._incomplete(f"could not save to the database: {error}")

        try:
            self.logger.progress(f"Processing batch of {len(batch_buffer)} artworks...")
            score_batch(artwork_repo, batch_buffer, self.settings, self.logger)
            artwork_repo.bulk_create_or_update(batch_buffer, commit=True)
            self.logger.progress(f"Successfully committed batch of {len(batch_buffer)} artworks")
            for metadata, _, _ in batch_buffer:
                mark_saved(metadata)

        except Exception as e:
            self.logger.error(f"Failed to process batch: {e}")
            # Without a rollback the session refuses all further work and keeps
            # its lock on the database, blocking every other download too.
            artwork_repo.session.rollback()

            self.logger.progress("Attempting individual processing as fallback...")
            failures: Dict[str, Exception] = {}
            for metadata, museum_code, image_path in batch_buffer:
                try:
                    artwork_repo.create_or_update_artwork(
                        metadata=metadata,
                        museum_code=museum_code,
                        image_path=image_path
                    )
                    mark_saved(metadata)
                except OperationalError as db_error:
                    artwork_repo.session.rollback()
                    raise stop(db_error) from db_error
                except Exception as individual_error:
                    artwork_repo.session.rollback()
                    self.logger.error(f"Failed to process {metadata.id}: {individual_error}")
                    failures[metadata.id] = individual_error

            # One bad record is that record's problem; all of them is ours.
            if len(failures) == len(batch_buffer) > 1:
                last_error = failures[batch_buffer[-1][0].id]
                raise stop(last_error) from last_error

            for artwork_id, error in failures.items():
                self._handle_error(artwork_id, str(error))

        self._saved_position = self.progress_tracker.snapshot_position()

    def _process_page(self, artworks: List[Dict[str, Any]]) -> None:
        """Process a page of artwork data."""
        for art in artworks:
            artwork_id = str(art["id"])

            if self.progress_tracker.is_processed(artwork_id):
                logging.debug(f"Skipping already processed artwork ID: {artwork_id}")
                continue

            self.download_artwork(artwork_id)

    def _handle_error(self, aic_id: int, error_message: str) -> None:
        """Handle download errors with improved categorization."""
        error_type = self._categorize_error(error_message)
        self.progress_tracker.log_status(aic_id, error_type, error_message)

    def _categorize_error(self, error_message: str) -> str:
        """Categorize errors based on error message content."""
        error_message = error_message.lower()

        if any(term in error_message for term in ["timeout", "connection", "network"]):
            return "network_error"
        elif any(term in error_message for term in ["image", "jpg", "jpeg", "png"]):
            return "image_processing_error"
        elif any(term in error_message for term in ["valid", "schema", "format"]):
            return "validation_error"
        elif any(term in error_message for term in ["download", "fetch", "retrieve"]):
            return "download_error"
        elif "skip" in error_message:
            return "skipped"
        else:
            return "other_error"

    def _generate_summary_report(self) -> Dict[str, Any]:
        """Generate summary statistics for the download process."""
        stats = self.progress_tracker.get_statistics()

        success_rate = 0
        if stats["total_processed"] > 0:
            success_rate = (stats["successful"] / stats["total_processed"]) * 100

        report = {
            "museum_code": self.client.museum_info.code,
            "reached_end_of_collection": self._reached_end,
            "stop_reason": self._stop_reason,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "download_mode": "images + metadata" if self._download_images else "metadata only (set DOWNLOAD_IMAGES=true to download images)",
            "total_processed": stats["total_processed"],
            "successful": stats["successful"],
            "failed_downloads": stats["failed"],
            "success_rate": f"{success_rate:.2f}%",
            "error_count": stats["error_count"],
        }

        if self._download_images:
            total_size_gb = self._total_size_bytes / (1024**3)
            avg_size_mb = (self._total_size_bytes / max(stats["successful"], 1)) / (1024**2)
            report["total_storage_used"] = f"{total_size_gb:.2f}GB"
            report["average_file_size"] = f"{avg_size_mb:.2f}MB"

        return report

    def _write_run_summary(self, summary: Dict[str, Any]) -> None:
        """Write machine-readable run_summary.json to the museum data directory."""
        try:
            out_dir = self.image_processor.output_dir.parent
            out_dir.mkdir(parents=True, exist_ok=True)
            summary_path = out_dir / "run_summary.json"
            tmp_path = summary_path.with_suffix(".json.tmp")
            with tmp_path.open("w") as f:
                json.dump(summary, f, indent=2)
            tmp_path.replace(summary_path)
        except Exception as e:
            self.logger.error(f"Failed to write run_summary.json: {e}")

    def _log_summary(self, summary: Dict[str, Any]) -> None:
        self.logger.progress("=" * 50)
        self.logger.progress("DOWNLOAD PROCESS SUMMARY")
        self.logger.progress("=" * 50)
        self.logger.progress(f"Download Mode: {summary['download_mode']}")
        self.logger.progress(f"Total Artworks Processed: {summary['total_processed']}")
        self.logger.progress(f"Successful: {summary['successful']}")
        self.logger.progress(f"Failed: {summary['failed_downloads']}")
        self.logger.progress(f"Success Rate: {summary['success_rate']}")
        if "total_storage_used" in summary:
            self.logger.progress(f"Total Storage Used: {summary['total_storage_used']}")
            self.logger.progress(f"Average File Size: {summary['average_file_size']}")
        self.logger.progress(f"Error Count: {summary['error_count']}")

        if summary.get("error_breakdown"):
            self.logger.progress("\nError Breakdown:")
            for error_type, count in summary["error_breakdown"].items():
                self.logger.progress(f"  {error_type}: {count} occurrences")

        self.logger.progress("=" * 50)
