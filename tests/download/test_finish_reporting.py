"""A run may only report "end of collection" when it got there and saved it all."""
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.config import settings
from src.download import artwork_downloader as downloader_module
from src.download.artwork_downloader import ArtworkDownloader
from src.download.progress_tracker import BaseProgressTracker, ProgressState
from src.museums.base import MuseumAPIClient
from src.museums.getty import GETTYClient
from src.museums.philamuseum import PHILAMUSEUMClient
from src.museums.schemas import ArtworkMetadata, MuseumInfo
from src.museums.wellcome import WellcomeClient, WellcomeProgressTracker
from src.museums.whitney import WHITNEYClient


def _info(code="wellcome"):
    return MuseumInfo(
        name=code, base_url="https://example.org", code=code, user_agent="t", rate_limit=0
    )


def _art(n):
    return ArtworkMetadata(
        id=str(n), accession_number=str(n), title=f"T{n}", artist="A",
        is_public_domain=True, primary_image_url=f"https://example.org/{n}.jpg",
    )


class OffsetTracker(BaseProgressTracker):
    def __init__(self, progress_file):
        self.state = ProgressState()
        self.state.offset = 0
        super().__init__(progress_file, save_batch_size=1)

    def get_state_dict(self):
        return {**super().get_state_dict(), "offset": self.state.offset}

    def restore_state(self, data):
        super().restore_state(data)
        self.state.offset = data.get("offset", 0)


class ListClient(MuseumAPIClient):
    """Yields `items` from the saved offset; an Exception in the list is raised."""

    def __init__(self, items, tracker):
        super().__init__(museum_info=_info())
        self.items, self.tracker = items, tracker

    def _get_auth_header(self):
        return ""

    def get_collection_info(self):
        return {}

    def _get_artwork_details_impl(self, artwork_id):
        return None

    def _iter_collection_impl(self, **params):
        for i in range(self.tracker.state.offset, len(self.items)):
            if isinstance(self.items[i], Exception):
                raise self.items[i]
            self.tracker.state.offset = i + 1
            if not self.tracker.is_processed(self.items[i].id):
                yield self.items[i]


@pytest.fixture
def make_run(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader_module, "score_batch", lambda *a, **k: 0)
    db_path = tmp_path / "artwork.db"

    def make(items, batch_size=2):
        tracker = OffsetTracker(tmp_path / "progress.json")
        cfg = SimpleNamespace(
            logs_dir=tmp_path, log_level=settings.log_level, rate_limit_delay=1, max_retries=1,
            error_retry_delay=0, batch_size=batch_size, max_downloads=None,
            max_storage_gb=None, database_path=db_path, download_images=False,
        )
        downloader = ArtworkDownloader(
            ListClient(items, tracker),
            SimpleNamespace(output_dir=tmp_path / "wellcome" / "images"),
            tracker,
            cfg,
        )
        # Same database with a short lock wait, so lock tests stay fast.
        downloader.db.engine = create_engine(
            f"sqlite:///{db_path}", connect_args={"timeout": 0.1}
        )
        downloader.db._SessionFactory = sessionmaker(bind=downloader.db.engine)
        return downloader

    make.db_path = db_path
    make.summary = lambda: json.loads((tmp_path / "wellcome" / "run_summary.json").read_text())
    make.progress = lambda: json.loads((tmp_path / "progress.json").read_text())
    make.saved = lambda: {
        r[0] for r in sqlite3.connect(db_path).execute("select original_id from artworks")
    }
    return make


def test_complete_run_reports_end(make_run):
    make_run([_art(i) for i in range(5)]).download_collection({})

    assert make_run.summary()["reached_end_of_collection"] is True
    assert make_run.saved() == set(make_run.progress()["success_ids"]) == set("01234")


def test_listing_error_is_not_the_end_and_keeps_what_was_fetched(make_run):
    items = [_art(0), _art(1), _art(2), ConnectionError("HTTP 403"), _art(4)]
    with pytest.raises(Exception, match="403"):
        make_run(items).download_collection({})

    assert make_run.summary()["reached_end_of_collection"] is False
    assert "403" in make_run.summary()["stop_reason"]
    assert make_run.saved() == set("012")


def test_locked_database_stops_the_run_and_a_resume_loses_nothing(make_run):
    """Philadelphia, 2026-12-26: one locked commit, then 112,160 'successes'
    that were never saved, reported as a finished collection."""
    downloader = make_run([_art(i) for i in range(8)])
    reader = sqlite3.connect(make_run.db_path, isolation_level=None)
    original = downloader._process_batch
    calls = []

    def lock_before_second_batch(*args):
        calls.append(1)
        if len(calls) == 2:
            reader.execute("begin")
            reader.execute("select * from museums").fetchone()
        return original(*args)

    downloader._process_batch = lock_before_second_batch
    with pytest.raises(Exception, match="database is locked"):
        downloader.download_collection({})
    reader.execute("rollback")

    assert make_run.summary()["reached_end_of_collection"] is False
    assert make_run.saved() == set(make_run.progress()["success_ids"]) == set("01")
    assert make_run.progress()["offset"] == 2

    make_run([_art(i) for i in range(8)]).download_collection({})
    assert make_run.summary()["reached_end_of_collection"] is True
    assert make_run.saved() == set("01234567")


def test_one_bad_record_fails_alone(make_run):
    bad = _art(1)
    bad.title = {"not": "text"}
    make_run([_art(0), bad, _art(2)], batch_size=3).download_collection({})

    assert make_run.saved() == set("02")
    assert make_run.progress()["failed_ids"] == ["1"]
    assert set(make_run.progress()["success_ids"]) == set("02")


def test_every_record_failing_stops_the_run(make_run):
    downloader = make_run([_art(i) for i in range(4)])
    downloader.client.museum_info.code = "unseeded"
    with pytest.raises(Exception, match="unseeded"):
        downloader.download_collection({})
    assert make_run.progress()["processed_ids"] == []


def _raise(*args, **kwargs):
    raise ConnectionError("boom")


@pytest.mark.parametrize(
    "client_class, method",
    [
        (GETTYClient, "_sparql_query"),
        (WHITNEYClient, "_list_page"),
        (PHILAMUSEUMClient, "_fetch_sitemap_ids"),
        (WellcomeClient, "_fetch_page"),
    ],
)
def test_clients_raise_listing_errors(monkeypatch, client_class, method):
    client = client_class(_info())
    monkeypatch.setattr(client, method, _raise, raising=False)
    client.session = MagicMock()
    client.session.get.side_effect = _raise
    with pytest.raises(ConnectionError, match="boom"):
        list(client.iter_collection())


def _wellcome_page(n, last):
    url = f"https://api.wellcomecollection.org/catalogue/v2/images?page={n + 1}&pageSize=100"
    return {
        "totalResults": last,
        "results": [{
            "id": f"img{n}",
            "locations": [{"url": f"https://iiif.wellcomecollection.org/image/L{n}/info.json",
                           "license": {"id": "pdm"}}],
        }],
        **({"nextPage": url} if n < last else {}),
    }


def test_wellcome_follows_numbered_pages_and_resumes(tmp_path):
    tracker = WellcomeProgressTracker(tmp_path / "p.json")
    client = WellcomeClient(_info(), progress_tracker=tracker)
    client.session = MagicMock()
    client.session.get.side_effect = lambda url, params: MagicMock(
        json=lambda: _wellcome_page(params["page"], 3)
    )
    assert [a.id for a in client.iter_collection()] == ["img1", "img2", "img3"]

    tracker.state.next_cursor = "3"
    assert [a.id for a in client.iter_collection()] == ["img3"]


def test_wellcome_unknown_next_link_is_an_error():
    with pytest.raises(ValueError, match="nextPage"):
        WellcomeClient._next_page_number("https://example.org/images?after=abc")
