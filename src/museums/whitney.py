"""Whitney Museum of American Art client.

Data source: the documented `GET https://whitney.org/api/artworks` REST API
(JSON:API-ish envelope, no auth). See docs/whitney.md for the full writeup
this implementation is based on.

Key constraints from that research:
  - No auth required at all (§7).
  - Page-based pagination via `page`/`per_page` query params; `per_page`
    verified working up to 500 with no visible cap (§3). Stop when the
    returned `data` array is shorter than `per_page`. `meta.total` reflects
    the true collection size (~27,427) with no LACMA-style result-window cap.
  - There is **no rights/public-domain field or query filter of any kind**
    (§5) — worse than LACMA's trusted `publicDomain` param. The only
    available signal is a `©` credit embedded in the unstructured
    `description` HTML field; see `WHITNEYArtworkFactory` in schemas.py for
    the full caveat on why this is a best-effort proxy, not a verified flag.
  - The base rendition (`images[0].url`, no size prefix) is the recommended
    display asset: 1600x1058px, ~570KB JPEG (§6) — the only non-thumbnail
    rendition Whitney serves publicly.
  - No pixel dimensions anywhere in the API response (§10) — populated via a
    partial header read of that same base rendition URL in the factory.
"""
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Set

from .base import MuseumAPIClient, MuseumImageProcessor
from .schemas import ArtworkMetadata, MuseumInfo, WHITNEYArtworkFactory
from ..config import settings
from ..download.progress_tracker import BaseProgressTracker
from ..utils import setup_logging

WHITNEY_PER_PAGE = 500


@dataclass
class WHITNEYProgressState:
    """State for Whitney download progress tracking."""

    processed_ids: Set[str] = field(default_factory=set)
    success_ids: Set[str] = field(default_factory=set)
    failed_ids: Set[str] = field(default_factory=set)
    error_log: Dict[str, Dict[str, str]] = field(default_factory=dict)
    last_page: int = 1
    total_objects: int = 0


class WHITNEYProgressTracker(BaseProgressTracker):
    def __init__(self, progress_file: Path, max_cache_size: int = 10000, save_batch_size: int = 100):
        self.state = WHITNEYProgressState()
        super().__init__(progress_file, max_cache_size, save_batch_size)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "whitney")

    def get_state_dict(self) -> Dict[str, Any]:
        return {
            "processed_ids": list(self.state.processed_ids),
            "success_ids": list(self.state.success_ids),
            "failed_ids": list(self.state.failed_ids),
            "error_log": self.state.error_log,
            "last_page": self.state.last_page,
            "total_objects": self.state.total_objects,
        }

    def restore_state(self, data: Dict[str, Any]) -> None:
        self.state.processed_ids = set(data.get("processed_ids", []))
        self.state.success_ids = set(data.get("success_ids", []))
        self.state.failed_ids = set(data.get("failed_ids", []))
        self.state.error_log = data.get("error_log", {})
        self.state.last_page = data.get("last_page", 1)
        self.state.total_objects = data.get("total_objects", 0)


class WHITNEYClient(MuseumAPIClient):
    """Whitney Museum of American Art API client."""

    def __init__(
        self,
        museum_info: MuseumInfo,
        api_key: Optional[str] = None,
        cache_file: Optional[Path] = None,
        progress_tracker: Optional[WHITNEYProgressTracker] = None,
    ):
        super().__init__(museum_info=museum_info, api_key=api_key, cache_file=cache_file)
        self.progress_tracker = progress_tracker
        self.artwork_factory = WHITNEYArtworkFactory()
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "whitney")

    def _get_auth_header(self) -> str:
        """Whitney's /api/artworks endpoint requires no authentication."""
        return ""

    def _list_page(self, page: int, per_page: int) -> Dict[str, Any]:
        response = self.session.get(
            self.museum_info.base_url,
            params={"page": page, "per_page": per_page},
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    def get_collection_info(self) -> Dict[str, Any]:
        data = self._list_page(page=1, per_page=1)
        total = (data.get("meta") or {}).get("total", 0)
        return {"total_objects": total}

    def _iter_collection_impl(self, **params) -> Iterator[ArtworkMetadata]:
        per_page = params.get("per_page", WHITNEY_PER_PAGE)
        page = 1
        if self.progress_tracker and isinstance(self.progress_tracker, WHITNEYProgressTracker):
            page = max(self.progress_tracker.state.last_page, 1)

        self.logger.progress(f"Whitney: starting from page {page} (per_page={per_page})")
        recorded_total = False

        while True:
            try:
                data = self._list_page(page=page, per_page=per_page)
            except Exception as e:
                self.logger.error(f"Whitney: request failed for page {page}: {e}")
                break

            if not recorded_total and self.progress_tracker and isinstance(
                self.progress_tracker, WHITNEYProgressTracker
            ):
                self.progress_tracker.state.total_objects = (data.get("meta") or {}).get("total", 0)
                recorded_total = True

            entries = data.get("data") or []
            if not entries:
                break

            for entry in entries:
                artwork_id = entry.get("id")
                if artwork_id is None:
                    continue
                str_id = str(artwork_id)
                if self.progress_tracker and self.progress_tracker.is_processed(str_id):
                    continue

                metadata = self.artwork_factory.create_metadata(entry)
                if metadata:
                    yield metadata

            if self.progress_tracker and isinstance(self.progress_tracker, WHITNEYProgressTracker):
                self.progress_tracker.state.last_page = page + 1
                self.progress_tracker.force_save()

            if len(entries) < per_page:
                break

            page += 1
            time.sleep(self.museum_info.rate_limit)

    def _get_artwork_details_impl(self, artwork_id: str) -> Optional[ArtworkMetadata]:
        url = f"{self.museum_info.base_url}/{artwork_id}"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        body = response.json()
        entry = body.get("data")
        if isinstance(entry, list):
            entry = entry[0] if entry else None
        if not entry:
            return None
        return self.artwork_factory.create_metadata(entry)


class WHITNEYImageProcessor(MuseumImageProcessor):
    """Whitney image processor.

    Uses the base class's generate_filename/process_image as-is: the
    default `WHITNEY_` prefix (museum_info.code.upper()) already matches
    what's required.
    """

    def __init__(self, output_dir: Path, museum_info: MuseumInfo):
        super().__init__(output_dir, museum_info)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "whitney")
