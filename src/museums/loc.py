"""Library of Congress museum client.

Collection: Prints & Photographs, via the /pictures/search/ listing plus a
per-item detail fetch (https://www.loc.gov/pictures/item/{id}/?fo=json).

As of 2026-08, LOC's bare /pictures/?fo=json route (with an `at=` partial-
response param) no longer serves search results — `at=results,pagination`
now 500s unconditionally, and without it /pictures/ falls back to a generic
homepage payload. /pictures/search/?fo=json still works, but its listing rows
are a thin summary (no rights field, no full-res image URLs), so each item
needs a second GET to its detail page for `resources` (image URLs) and
`unrestricted` (public-domain flag).

The `original-format:poster` facet used by the previous implementation no
longer exists — LOC consolidated original-format values into coarse buckets
(Photo/Print/Drawing, Book/Printed Material, etc.), none of which single out
posters. Format filtering has been dropped; this now crawls the P&P
division's full digitized set (fa=displayed:anywhere). `format_filter`, if
set, is treated as a free-text `q=` search term rather than a format facet —
a much looser match, not a substitute for the old facet.

Pagination: sp=1, sp=2, … (page number, c=100 items per page); total comes
from `search.hits` (no `pagination` object on this endpoint).
Rights filter: detail page's top-level `unrestricted` boolean.
Image URL: best of resources[0]'s larger/large/medium/small CDN URLs.
"""
import time
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set

from PIL import Image

from .base import MuseumAPIClient, MuseumImageProcessor
from .schemas import ArtworkMetadata, ArtworkMetadataFactory, MuseumInfo
from ..config import settings
from ..download.progress_tracker import BaseProgressTracker
from ..utils import sanitize_filename, setup_logging

LOC_SEARCH_URL = "https://www.loc.gov/pictures/search/"


def _best_resource_url(resources: List[Dict[str, Any]]) -> Optional[str]:
    """Highest-res CDN URL available on the first resource entry.

    "larger" is frequently a raw master scan (.tif) rather than a browser-
    decodable derivative — multi-hundred-MB uncompressed TIFFs that are both
    wasteful to fetch and pointless to keep, since process_image immediately
    re-encodes everything to JPEG anyway. Prefer the JPEG-ish derivatives and
    only fall back to a .tif URL (still openable by PIL) if nothing else is
    available.
    """
    if not resources:
        return None
    resource = resources[0]
    fallback = None
    for key in ("larger", "large", "medium", "small"):
        url = resource.get(key)
        if not url:
            continue
        if url.lower().endswith((".tif", ".tiff")):
            if fallback is None:
                fallback = url
            continue
        return url
    return fallback


class LOCArtworkFactory(ArtworkMetadataFactory):
    """Factory for Library of Congress artwork metadata."""

    def __init__(self):
        super().__init__("loc")

    def create_metadata(
        self, data: Dict[str, Any], listing: Optional[Dict[str, Any]] = None
    ) -> Optional[ArtworkMetadata]:
        """`data` is an item detail page (/pictures/item/{id}/?fo=json body);
        `listing` is that item's row from the /pictures/search/ listing,
        used as a fallback for fields the detail page sometimes omits."""
        listing = listing or {}
        item = data.get("item") or {}

        item_id = str(item.get("control_number") or item.get("id") or listing.get("pk") or "")
        if not item_id:
            return None

        if not data.get("unrestricted"):
            return None

        image_url = _best_resource_url(data.get("resources") or [])
        if not image_url:
            image_url = (listing.get("image") or {}).get("full")
        if not image_url:
            return None

        try:
            title = item.get("title") or listing.get("title") or "Untitled"
            if isinstance(title, list):
                title = title[0] if title else "Untitled"

            artist = listing.get("creator")
            if not artist:
                creators = item.get("creators") or []
                artist = creators[0] if creators else "Unknown Artist"

            date_display = item.get("date") or listing.get("created_published_date") or None

            description = item.get("summary") or None

            subjects = item.get("subjects") or []
            keywords = [s if isinstance(s, str) else s.get("title", "") for s in subjects]
            keywords = [k for k in keywords if k]

            return ArtworkMetadata(
                id=item_id,
                accession_number=item_id,
                title=title,
                artist=artist,
                date_display=date_display,
                description=description,
                keywords=keywords,
                is_public_domain=True,
                credit_line="Library of Congress",
                primary_image_url=image_url,
                image_urls={"iiif": image_url},
            )
        except Exception as e:
            self.logger.error(f"Error creating LOC metadata for id={item_id}: {e}")
            return None


@dataclass
class LOCProgressState:
    """State for Library of Congress download progress tracking."""

    processed_ids: Set[str] = field(default_factory=set)
    success_ids: Set[str] = field(default_factory=set)
    failed_ids: Set[str] = field(default_factory=set)
    error_log: Dict[str, Dict[str, str]] = field(default_factory=dict)
    last_page: int = 1
    total_objects: int = 0


class LOCProgressTracker(BaseProgressTracker):
    def __init__(self, progress_file: Path, max_cache_size: int = 10000, save_batch_size: int = 100):
        self.state = LOCProgressState()
        super().__init__(progress_file, max_cache_size, save_batch_size)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "loc")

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


class LOCClient(MuseumAPIClient):
    """Library of Congress Prints & Photographs API client."""

    def __init__(
        self,
        museum_info: MuseumInfo,
        api_key: Optional[str] = None,
        cache_file: Optional[Path] = None,
        progress_tracker: Optional[LOCProgressTracker] = None,
        format_filter: Optional[str] = None,
    ):
        super().__init__(museum_info=museum_info, api_key=api_key, cache_file=cache_file)
        self.progress_tracker = progress_tracker
        self.artwork_factory = LOCArtworkFactory()
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "loc")
        self.format_filter = format_filter

    def _get_auth_header(self) -> str:
        return ""

    def _list_params(self, page: int) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "fo": "json",
            "c": 100,
            "sp": page,
            "fa": "displayed:anywhere",  # only items with a viewable digitized image
        }
        if self.format_filter:
            params["q"] = self.format_filter
        return params

    def get_collection_info(self) -> Dict[str, Any]:
        resp = self.session.get(LOC_SEARCH_URL, params=self._list_params(1))
        resp.raise_for_status()
        hits = (resp.json().get("search") or {}).get("hits", 0)
        return {"total_objects": hits}

    def _fetch_item_detail(self, item_url: str) -> Optional[Dict[str, Any]]:
        resp = self.session.get(item_url, params={"fo": "json"}, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _iter_collection_impl(self, **params) -> Iterator[ArtworkMetadata]:
        start_page = 1
        if self.progress_tracker and isinstance(self.progress_tracker, LOCProgressTracker):
            start_page = self.progress_tracker.state.last_page

        self.logger.info(f"LOC: starting from page {start_page}" + (f" [q={self.format_filter}]" if self.format_filter else ""))
        page = start_page

        while True:
            resp = self.session.get(LOC_SEARCH_URL, params=self._list_params(page), timeout=30)
            resp.raise_for_status()
            body = resp.json()
            results = body.get("results") or []

            if not results:
                break

            if page == start_page and self.progress_tracker:
                if isinstance(self.progress_tracker, LOCProgressTracker):
                    hits = (body.get("search") or {}).get("hits", 0)
                    self.progress_tracker.state.total_objects = hits
                    self.logger.info(f"LOC: total={hits}")

            for item in results:
                item_id = str(item.get("pk") or "")
                if not item_id:
                    continue
                if self.progress_tracker and self.progress_tracker.is_processed(item_id):
                    continue

                item_url = (item.get("links") or {}).get("item")
                if not item_url:
                    continue
                detail = self._fetch_item_detail(item_url)
                time.sleep(self.museum_info.rate_limit)
                if not detail:
                    continue

                metadata = self.artwork_factory.create_metadata(detail, listing=item)
                if metadata:
                    yield metadata

            page += 1
            if self.progress_tracker and isinstance(self.progress_tracker, LOCProgressTracker):
                self.progress_tracker.state.last_page = page
                if page % 10 == 0:
                    self.progress_tracker.force_save()

            self.logger.progress(f"LOC: page {page}")

    def _get_artwork_details_impl(self, artwork_id: str) -> Optional[ArtworkMetadata]:
        detail = self._fetch_item_detail(f"https://www.loc.gov/pictures/item/{artwork_id}/")
        if not detail:
            return None
        return self.artwork_factory.create_metadata(detail)


class LOCImageProcessor(MuseumImageProcessor):
    def process_image(self, image_data: bytes, metadata: ArtworkMetadata) -> tuple[Path, int, int]:
        try:
            image = Image.open(BytesIO(image_data))
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGB")
            width, height = image.size
            filename = self.generate_filename(metadata)
            filepath = self.output_dir / filename
            image.save(filepath, format="JPEG", quality=95)
            return filepath, width, height
        except Exception as e:
            raise RuntimeError(f"Failed to process LOC item {metadata.id}: {e}")

    def generate_filename(self, metadata: ArtworkMetadata) -> str:
        return sanitize_filename(
            id=f"LOC_{metadata.id}",
            title=metadata.title,
            artist=metadata.artist,
            max_length=255,
        )
