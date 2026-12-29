"""Philadelphia Museum of Art (PMA) client.

Data source: the museum's own Next.js collection site, reverse-engineered
(PMA has no public API or open-access program). See docs/philamuseum.md.

Key constraints from that research:
  - No auth required.
  - Algolia has no rights field, so rights must be read per object from the
    page's RSC payload (`Views.RightsType`); only "Public Domain" is kept.
  - Object IDs are enumerated from `sitemap-collections/1..5` (~170k ids).
    The object page also carries every metadata field needed, so no
    separate Algolia lookup is made.
  - Pixel dimensions come from the IIIF `info.json` sidecar of the primary image.
"""
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .base import MuseumAPIClient, MuseumImageProcessor
from ..config import settings
from ..download.progress_tracker import BaseProgressTracker, ProgressState
from .schemas import ArtworkMetadata, MuseumInfo, PHILAMUSEUMArtworkFactory
from ..utils import setup_logging

PHILAMUSEUM_SITE = "https://www.philamuseum.org"
PHILAMUSEUM_SITEMAP_COUNT = 5
PHILAMUSEUM_IIIF_BASE = "https://iiif.micr.io"

_SITEMAP_ID_RE = re.compile(r"/objects/(\d+)</loc>")
_RSC_CHUNK_RE = re.compile(r'self\.__next_f\.push\(\[1,(".*?")\]\)</script>', re.S)
_OBJECT_KEYS = (
    "ObjectID", "ObjectNumber", "Department", "Classification", "Dated",
    "DateBegin", "DateEnd", "Medium", "Dimensions", "CreditLine", "OnView",
    "Titles", "Constituents", "Geography", "Views",
)
_DECODER = json.JSONDecoder()


def parse_object_page(html: str) -> Dict[str, Any]:
    """Pull the object record fields out of the RSC flight chunks of an object page."""
    parts: List[str] = []
    for raw in _RSC_CHUNK_RE.findall(html):
        try:
            parts.append(json.loads(raw))
        except ValueError:
            continue
    text = "".join(parts)

    record: Dict[str, Any] = {}
    for key in _OBJECT_KEYS:
        marker = f'"{key}":'
        start = text.find(marker)
        while start != -1:
            try:
                value, _ = _DECODER.raw_decode(text, start + len(marker))
            except ValueError:
                start = text.find(marker, start + 1)
                continue
            record[key] = value
            break
    return record


@dataclass
class PHILAMUSEUMProgressState(ProgressState):
    """PMA progress state — inherits 4 base fields, adds sitemap resume fields."""

    total_objects: int = 0
    sitemap_index: int = 1
    last_offset: int = 0


class PHILAMUSEUMProgressTracker(BaseProgressTracker):
    def __init__(self, progress_file: Path, max_cache_size: int = 10000, save_batch_size: int = 100):
        # State must exist before super().__init__() (its _load_progress calls restore_state)
        self.state = PHILAMUSEUMProgressState()
        super().__init__(progress_file, max_cache_size, save_batch_size)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "philamuseum")

    def get_state_dict(self) -> Dict[str, Any]:
        return {
            "processed_ids": list(self.state.processed_ids),
            "success_ids": list(self.state.success_ids),
            "failed_ids": list(self.state.failed_ids),
            "error_log": self.state.error_log,
            "total_objects": self.state.total_objects,
            "sitemap_index": self.state.sitemap_index,
            "last_offset": self.state.last_offset,
        }

    def restore_state(self, data: Dict[str, Any]) -> None:
        self.state.processed_ids = set(data.get("processed_ids", []))
        self.state.success_ids = set(data.get("success_ids", []))
        self.state.failed_ids = set(data.get("failed_ids", []))
        self.state.error_log = data.get("error_log", {})
        self.state.total_objects = data.get("total_objects", 0)
        self.state.sitemap_index = data.get("sitemap_index", 1)
        self.state.last_offset = data.get("last_offset", 0)


class PHILAMUSEUMClient(MuseumAPIClient):
    """Philadelphia Museum of Art client (object-page scraper + IIIF info.json)."""

    def __init__(
        self,
        museum_info: MuseumInfo,
        api_key: Optional[str] = None,
        cache_file: Optional[Path] = None,
        progress_tracker: Optional[BaseProgressTracker] = None,
    ):
        # Deliberately no HTTP cache: ~170k object pages would grow it to ~30 GB,
        # and resuming uses the progress tracker's sitemap offset instead.
        super().__init__(museum_info=museum_info, api_key=api_key, cache_file=None)
        self.progress_tracker = progress_tracker
        self.artwork_factory = PHILAMUSEUMArtworkFactory()
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "philamuseum")

    def _get_auth_header(self) -> str:
        """PMA's site and iiif.micr.io require no authentication."""
        return ""

    def _fetch_sitemap_ids(self, index: int) -> List[str]:
        resp = self.session.get(
            f"{PHILAMUSEUM_SITE}/sitemap-collections/{index}", timeout=(10, 60)
        )
        resp.raise_for_status()
        return _SITEMAP_ID_RE.findall(resp.text)

    def _fetch_iiif_info(self, short_id: str) -> Optional[Dict[str, Any]]:
        """Best-effort `info.json` read for native pixel size; None on failure."""
        try:
            resp = self.session.get(f"{PHILAMUSEUM_IIIF_BASE}/{short_id}/info.json", timeout=(10, 30))
            resp.raise_for_status()
            data = resp.json()
            return {"width": data.get("width"), "height": data.get("height")}
        except Exception as e:
            self.logger.warning(f"PMA: info.json fetch failed for {short_id}: {e}")
            return None

    def _fetch_object(self, object_id: str) -> Optional[Dict[str, Any]]:
        resp = self.session.get(f"{PHILAMUSEUM_SITE}/objects/{object_id}", timeout=(10, 60))
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        record = parse_object_page(resp.text)
        if record.get("ObjectID") is None:
            return None
        # Only spend an extra request on records that will actually be kept.
        if PHILAMUSEUMArtworkFactory.is_public_domain_record(record):
            micrio = ((record.get("Views") or {}).get("PrimaryView") or {}).get("micrio") or {}
            short_id = micrio.get("shortId")
            if short_id:
                record["iiif_info"] = self._fetch_iiif_info(short_id)
        return record

    def get_collection_info(self) -> Dict[str, Any]:
        """Sitemap URL count (rights can't be aggregated, so PD total is unknown)."""
        total = sum(len(self._fetch_sitemap_ids(i)) for i in range(1, PHILAMUSEUM_SITEMAP_COUNT + 1))
        return {"total_objects": total}

    def _tracker(self) -> Optional[PHILAMUSEUMProgressTracker]:
        if isinstance(self.progress_tracker, PHILAMUSEUMProgressTracker):
            return self.progress_tracker
        return None

    def _iter_collection_impl(self, **params) -> Iterator[ArtworkMetadata]:
        tracker = self._tracker()
        start_index = tracker.state.sitemap_index if tracker else 1
        start_offset = tracker.state.last_offset if tracker else 0

        for index in range(max(1, start_index), PHILAMUSEUM_SITEMAP_COUNT + 1):
            try:
                ids = self._fetch_sitemap_ids(index)
            except Exception as e:
                self.logger.error(f"PMA: failed to fetch sitemap {index}: {e}")
                raise
            self.logger.progress(f"PMA: sitemap {index}/{PHILAMUSEUM_SITEMAP_COUNT}: {len(ids)} objects")
            if tracker and index == start_index:
                offset0 = start_offset
            else:
                offset0 = 0
            if tracker and offset0 == 0:
                tracker.state.total_objects += len(ids)

            for offset in range(offset0, len(ids)):
                object_id = ids[offset]
                if tracker:
                    tracker.state.sitemap_index = index
                    tracker.state.last_offset = offset + 1
                    if tracker.is_processed(object_id):
                        continue
                try:
                    record = self._fetch_object(object_id)
                except Exception as e:
                    self.logger.error(f"PMA: failed to fetch object {object_id}: {e}")
                    continue
                finally:
                    time.sleep(self.museum_info.rate_limit)

                if not record:
                    continue
                metadata = self.artwork_factory.create_metadata(record)
                if metadata:
                    yield metadata

            if tracker:
                tracker.state.sitemap_index = index + 1
                tracker.state.last_offset = 0
                tracker.force_save()

    def _get_artwork_details_impl(self, artwork_id: str) -> Optional[ArtworkMetadata]:
        record = self._fetch_object(str(artwork_id))
        if not record:
            return None
        return self.artwork_factory.create_metadata(record)


class PHILAMUSEUMImageProcessor(MuseumImageProcessor):
    """PMA image processor — base generate_filename/process_image as-is
    (default `PHILAMUSEUM_` prefix matches)."""

    def __init__(self, output_dir: Path, museum_info: MuseumInfo):
        super().__init__(output_dir, museum_info)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "philamuseum")
