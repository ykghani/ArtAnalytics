from unittest.mock import MagicMock, patch

import pytest

from src.museums.whitney import (
    WHITNEY_PER_PAGE,
    WHITNEYClient,
    WHITNEYProgressTracker,
)
from src.museums.schemas import WHITNEYArtworkFactory
from src.museums.museum_info import MuseumInfo


@pytest.fixture(autouse=True)
def _mock_image_dimensions():
    """WHITNEYArtworkFactory does a live header-read to get pixel dimensions
    (Whitney's API doesn't supply them). Mock it everywhere in this file so
    tests stay fast/deterministic and don't depend on whitneymedia.org being up."""
    with patch(
        "src.museums.schemas.fetch_remote_image_dimensions", return_value=(1600, 1058)
    ):
        yield


def _make_museum_info(rate_limit: float = 0.0):
    return MuseumInfo(
        name="Whitney Museum of American Art",
        base_url="https://whitney.org/api/artworks",
        code="whitney",
        rate_limit=rate_limit,
    )


def _mock_response(json_data=None, status_code: int = 200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data if json_data is not None else {}
    resp.raise_for_status = MagicMock()
    return resp


SAMPLE_ENTRY = {
    "id": "2462",
    "type": "artwork",
    "attributes": {
        "id": 2462,
        "tms_id": 2462,
        "title": "The Black Rainbow",
        "display_artist_text": "Jim Dine",
        "display_date": "1959–1960",
        "accession_number": "74.112",
        "dimensions": "Overall: 39 5/8 × 59 3/4 in. (100.7 × 151.8 cm)",
        "medium": "Oil on canvas",
        "classification": "Paintings",
        "department": "collection",
        "credit_line": "Gift of Andy Warhol",
        "description": "A plain caption with no rights holder mentioned.",
        "on_view": False,
        "images": [
            {"id": 1, "url": "https://whitneymedia.org/assets/artwork/2462/74_112_cropped.jpg"}
        ],
    },
    "relationships": {"artists": {"data": [{"id": "123", "type": "artist"}]}},
}


def _list_page(entries, total):
    return {"data": entries, "meta": {"total": total}, "links": {}}


# ---------- factory ----------

def test_factory_creates_metadata():
    factory = WHITNEYArtworkFactory()
    metadata = factory.create_metadata(SAMPLE_ENTRY)

    assert metadata is not None
    assert metadata.id == "2462"
    assert metadata.accession_number == "74.112"
    assert metadata.title == "The Black Rainbow"
    assert metadata.artist == "Jim Dine"
    assert metadata.date_display == "1959–1960"
    assert metadata.medium == "Oil on canvas"
    assert metadata.artwork_type == "Paintings"
    assert metadata.credit_line == "Gift of Andy Warhol"
    assert metadata.primary_image_url == (
        "https://whitneymedia.org/assets/artwork/2462/74_112_cropped.jpg"
    )
    assert metadata.image_urls["small"] == (
        "https://whitneymedia.org/assets/artwork/2462/small_74_112_cropped.jpg"
    )
    assert metadata.image_pixel_width == 1600
    assert metadata.image_pixel_height == 1058
    # No printed "©" credit -> treated as public domain (best-effort proxy).
    assert metadata.is_public_domain is True


def test_factory_skips_copyrighted_items():
    """A printed "©" credit names a live rights holder -> skip the record
    entirely, rather than yield it flagged is_public_domain=False (matches
    the public-domain-only convention used by the other museum clients)."""
    entry = {
        **SAMPLE_ENTRY,
        "attributes": {
            **SAMPLE_ENTRY["attributes"],
            "description": "This work... © Jim Dine/Artists Rights Society (ARS), New York",
        },
    }
    assert WHITNEYArtworkFactory().create_metadata(entry) is None


def test_factory_treats_missing_copyright_as_public_domain_proxy():
    entry = {
        **SAMPLE_ENTRY,
        "attributes": {**SAMPLE_ENTRY["attributes"], "description": "A plain caption with no rights holder."},
    }
    metadata = WHITNEYArtworkFactory().create_metadata(entry)
    assert metadata.is_public_domain is True


def test_factory_treats_blank_description_as_public_domain_proxy():
    entry = {
        **SAMPLE_ENTRY,
        "attributes": {**SAMPLE_ENTRY["attributes"], "description": None},
    }
    metadata = WHITNEYArtworkFactory().create_metadata(entry)
    assert metadata.is_public_domain is True


def test_factory_skips_missing_image():
    entry = {
        **SAMPLE_ENTRY,
        "attributes": {**SAMPLE_ENTRY["attributes"], "images": []},
    }
    assert WHITNEYArtworkFactory().create_metadata(entry) is None


def test_factory_returns_none_on_empty():
    assert WHITNEYArtworkFactory().create_metadata({}) is None


def test_factory_defaults_title_and_artist_when_missing():
    entry = {
        "id": "1",
        "attributes": {
            "images": SAMPLE_ENTRY["attributes"]["images"],
        },
    }
    metadata = WHITNEYArtworkFactory().create_metadata(entry)
    assert metadata.title == "Untitled"
    assert metadata.artist == "Unknown"


# ---------- client pagination / resume ----------

class TestWHITNEYClientPagination:
    def test_iter_collection_paginates_until_short_page(self):
        client = WHITNEYClient(museum_info=_make_museum_info())
        page1 = _list_page([SAMPLE_ENTRY] * WHITNEY_PER_PAGE, total=WHITNEY_PER_PAGE + 1)
        page2 = _list_page([SAMPLE_ENTRY], total=WHITNEY_PER_PAGE + 1)
        with patch.object(client.session, "get", side_effect=[
            _mock_response(page1), _mock_response(page2),
        ]) as mock_get:
            results = list(client._iter_collection_impl())

        assert len(results) == WHITNEY_PER_PAGE + 1
        assert mock_get.call_count == 2
        first_params = mock_get.call_args_list[0][1]["params"]
        assert first_params["page"] == 1
        assert first_params["per_page"] == WHITNEY_PER_PAGE
        second_params = mock_get.call_args_list[1][1]["params"]
        assert second_params["page"] == 2

    def test_iter_collection_stops_on_empty_data(self):
        client = WHITNEYClient(museum_info=_make_museum_info())
        empty = _list_page([], total=0)
        with patch.object(client.session, "get", return_value=_mock_response(empty)) as mock_get:
            results = list(client._iter_collection_impl())

        assert results == []
        assert mock_get.call_count == 1

    def test_iter_collection_skips_already_processed_ids(self, tmp_path):
        tracker = WHITNEYProgressTracker(progress_file=tmp_path / "progress.json")
        tracker.state.processed_ids.add("2462")
        client = WHITNEYClient(museum_info=_make_museum_info(), progress_tracker=tracker)

        page = _list_page([SAMPLE_ENTRY], total=1)
        with patch.object(client.session, "get", return_value=_mock_response(page)):
            results = list(client._iter_collection_impl())

        assert results == []

    def test_iter_collection_resumes_from_saved_page(self, tmp_path):
        tracker = WHITNEYProgressTracker(progress_file=tmp_path / "progress.json")
        tracker.state.last_page = 5
        client = WHITNEYClient(museum_info=_make_museum_info(), progress_tracker=tracker)

        empty = _list_page([], total=0)
        with patch.object(client.session, "get", return_value=_mock_response(empty)) as mock_get:
            list(client._iter_collection_impl())

        first_params = mock_get.call_args_list[0][1]["params"]
        assert first_params["page"] == 5

    def test_get_collection_info(self):
        client = WHITNEYClient(museum_info=_make_museum_info())
        page = _list_page([], total=27427)
        with patch.object(client.session, "get", return_value=_mock_response(page)):
            info = client.get_collection_info()

        assert info["total_objects"] == 27427

    def test_get_artwork_details(self):
        client = WHITNEYClient(museum_info=_make_museum_info())
        with patch.object(
            client.session, "get", return_value=_mock_response({"data": SAMPLE_ENTRY})
        ):
            metadata = client._get_artwork_details_impl("2462")

        assert metadata is not None
        assert metadata.id == "2462"

    def test_get_artwork_details_missing_returns_none(self):
        client = WHITNEYClient(museum_info=_make_museum_info())
        with patch.object(
            client.session, "get", return_value=_mock_response({"data": None})
        ):
            assert client._get_artwork_details_impl("nope") is None
