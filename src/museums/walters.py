"""The Walters Art Museum client.

Data source: static CSV data dumps from
https://github.com/WaltersArtMuseum/api-thewalters-org — there is no live
v2 REST API (v1 closed in 2023, no OAuth/key credential exists to
authenticate against). See docs/walters.md for the full writeup.

Three CSVs are downloaded once and joined in-process (§2/§3 — the whole
catalog comes back in one file with no query/pagination parameters at all):
  - art.csv      — one row per object (the "listing"); only rows with a
                    non-empty `Images` field are kept (§3 — ~20,693/21,877).
  - media.csv     — one row per image, joined on `ObjectID`; its `ImageURL`
                    column already gives the full `/images/raw/{filename}`
                    URL directly (§6) — the display-appropriate rendition,
                    since there is no separate thumbnail/archival rendition.
  - creators.csv  — artist records, joined via art.csv's pipe-delimited
                    `Creators` column.

Rate limiting: no documented limit for either `raw.githubusercontent.com`
or `art.thewalters.org` (§9); the museum_info.rate_limit sleep here throttles
the per-artwork `fetch_remote_image_dimensions()` HTTP call made in
`WALTERSArtworkFactory.create_metadata()` (schemas.py), not CSV parsing.
"""
import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set

from .base import MuseumAPIClient, MuseumImageProcessor
from .schemas import ArtworkMetadata, MuseumInfo, WALTERSArtworkFactory
from ..config import settings
from ..download.progress_tracker import BaseProgressTracker
from ..utils import setup_logging

WALTERS_ART_URL = (
    "https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org"
    "/main/art.csv"
)
WALTERS_MEDIA_URL = (
    "https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org"
    "/main/media.csv"
)
WALTERS_CREATORS_URL = (
    "https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org"
    "/main/creators.csv"
)


@dataclass
class WALTERSProgressState:
    processed_ids: Set[str] = field(default_factory=set)
    success_ids: Set[str] = field(default_factory=set)
    failed_ids: Set[str] = field(default_factory=set)
    error_log: Dict[str, Dict[str, str]] = field(default_factory=dict)
    last_index: int = 0
    total_objects: int = 0


class WALTERSProgressTracker(BaseProgressTracker):
    def __init__(self, progress_file: Path, max_cache_size: int = 10000, save_batch_size: int = 100):
        self.state = WALTERSProgressState()
        super().__init__(progress_file, max_cache_size, save_batch_size)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "walters")

    def get_state_dict(self) -> Dict[str, Any]:
        return {
            "processed_ids": list(self.state.processed_ids),
            "success_ids": list(self.state.success_ids),
            "failed_ids": list(self.state.failed_ids),
            "error_log": self.state.error_log,
            "last_index": self.state.last_index,
            "total_objects": self.state.total_objects,
        }

    def restore_state(self, data: Dict[str, Any]) -> None:
        self.state.processed_ids = set(data.get("processed_ids", []))
        self.state.success_ids = set(data.get("success_ids", []))
        self.state.failed_ids = set(data.get("failed_ids", []))
        self.state.error_log = data.get("error_log", {})
        self.state.last_index = data.get("last_index", 0)
        self.state.total_objects = data.get("total_objects", 0)


class WALTERSClient(MuseumAPIClient):
    """The Walters Art Museum client — downloads+joins CSV data dumps rather
    than calling a live REST API (see module docstring)."""

    def __init__(
        self,
        museum_info: MuseumInfo,
        api_key: Optional[str] = None,
        cache_file: Optional[Path] = None,
        progress_tracker: Optional[WALTERSProgressTracker] = None,
        data_dump_path: Optional[Path] = None,
    ):
        super().__init__(museum_info=museum_info, api_key=api_key, cache_file=cache_file)
        self.progress_tracker = progress_tracker
        self.data_dump_path = data_dump_path
        self.artwork_factory = WALTERSArtworkFactory()
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "walters")

    def _get_auth_header(self) -> str:
        """No key, token, or OAuth credential exists — the v1 API that
        required one closed in 2023 (docs/walters.md §7)."""
        return ""

    def _download_csv(self, url: str, local_path: Path) -> None:
        """Download a CSV file to local_path if not already present."""
        if local_path.exists():
            self.logger.info(f"Using cached CSV: {local_path}")
            return
        self.logger.info(f"Downloading {url} -> {local_path}")
        response = self.session.get(url, timeout=120)
        response.raise_for_status()
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(response.content)

    def _load_data(self):
        """Download+parse art/media/creators CSVs and build join indexes.
        Cached on self after the first call (whole-catalog files, no paging)."""
        if hasattr(self, "_art_rows_cache"):
            return self._art_rows_cache, self._media_by_object_cache, self._creators_by_id_cache

        dump_dir = self.data_dump_path or (settings.data_dir / "walters" / "csvs")
        art_path = dump_dir / "art.csv"
        media_path = dump_dir / "media.csv"
        creators_path = dump_dir / "creators.csv"

        self._download_csv(WALTERS_ART_URL, art_path)
        self._download_csv(WALTERS_MEDIA_URL, media_path)
        self._download_csv(WALTERS_CREATORS_URL, creators_path)

        media_by_object: Dict[str, List[Dict[str, Any]]] = {}
        with open(media_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if (row.get("MediaType") or "").strip() != "Image":
                    continue
                obj_id = (row.get("ObjectID") or "").strip()
                if not obj_id:
                    continue
                media_by_object.setdefault(obj_id, []).append(row)

        creators_by_id: Dict[str, Dict[str, Any]] = {}
        with open(creators_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                creator_id = (row.get("id") or "").strip()
                if creator_id:
                    creators_by_id[creator_id] = row

        art_rows: List[Dict[str, Any]] = []
        with open(art_path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                # §3: only rows with a non-empty Images field have a photograph.
                if (row.get("Images") or "").strip():
                    art_rows.append(row)

        self._art_rows_cache = art_rows
        self._media_by_object_cache = media_by_object
        self._creators_by_id_cache = creators_by_id
        return art_rows, media_by_object, creators_by_id

    def get_collection_info(self) -> Dict[str, Any]:
        art_rows, _, _ = self._load_data()
        return {"total_objects": len(art_rows)}

    def _iter_collection_impl(self, **params) -> Iterator[ArtworkMetadata]:
        art_rows, media_by_object, creators_by_id = self._load_data()

        start = 0
        if self.progress_tracker and isinstance(self.progress_tracker, WALTERSProgressTracker):
            start = self.progress_tracker.state.last_index
            self.progress_tracker.state.total_objects = len(art_rows)

        self.logger.info(f"WALTERS: {len(art_rows)} candidate rows, starting at index {start}")

        for idx, row in enumerate(art_rows[start:], start=start):
            object_id = (row.get("ObjectID") or "").strip()
            if self.progress_tracker and self.progress_tracker.is_processed(object_id):
                continue

            media_rows = media_by_object.get(object_id, [])
            metadata = self.artwork_factory.create_metadata(row, media_rows, creators_by_id)
            if metadata:
                yield metadata

            if self.progress_tracker and isinstance(self.progress_tracker, WALTERSProgressTracker):
                self.progress_tracker.state.last_index = idx
                if idx % 500 == 0:
                    self.progress_tracker.force_save()

            time.sleep(self.museum_info.rate_limit)

    def _get_artwork_details_impl(self, artwork_id: str) -> Optional[ArtworkMetadata]:
        """Not supported: this is a static flat-file dump, not a queryable API
        — there's no id-based lookup endpoint (docs/walters.md §2). Use
        iter_collection for bulk retrieval."""
        self.logger.warning(
            f"get_artwork_details not supported for WALTERS (id '{artwork_id}'): "
            f"no id-based lookup endpoint exists (static CSV dump only). "
            f"Use iter_collection for bulk retrieval."
        )
        return None


class WALTERSImageProcessor(MuseumImageProcessor):
    """Walters image processor implementation.

    Uses the base class's generate_filename/process_image as-is: the default
    `WALTERS_` prefix (museum_info.code.upper()) already matches what's
    required.
    """

    def __init__(self, output_dir: Path, museum_info: MuseumInfo):
        super().__init__(output_dir, museum_info)
        self.logger = setup_logging(settings.logs_dir, settings.log_level, "walters")
