from unittest.mock import MagicMock, patch

from src.museums.loc import LOCArtworkFactory, LOCClient
from src.museums.museum_info import MuseumInfo


def _make_museum_info():
    return MuseumInfo(
        name="Library of Congress",
        base_url="https://www.loc.gov/pictures/",
        code="loc",
    )


SAMPLE_LISTING = {
    "pk": "2002699540",
    "title": "The Grand Canyon of the Yellowstone [Wyoming]",
    "creator": "Thomas Moran",
    "created_published_date": "1876",
    "image": {"full": "https://tile.loc.gov/storage-services/service/pnp/pga/03700/03793v.jpg"},
    "links": {"item": "https://www.loc.gov/pictures/item/2002699540/"},
}

SAMPLE_DETAIL = {
    "unrestricted": True,
    "resources": [
        {
            "larger": "https://cdn.loc.gov/master/pnp/pga/03700/03793u.tif",
            "large": "https://cdn.loc.gov/service/pnp/pga/03700/03793v.jpg",
            "medium": "https://cdn.loc.gov/service/pnp/pga/03700/03793_150px.jpg",
        }
    ],
    "item": {
        "control_number": "2002699540",
        "title": "The Grand Canyon of the Yellowstone [Wyoming]",
        "creators": ["Thomas Moran"],
        "date": "1876",
        "summary": "Chromolithograph",
        "subjects": [{"title": "Yellowstone National Park"}, {"title": "Landscapes"}],
    },
}


def test_factory_creates_metadata():
    factory = LOCArtworkFactory()
    metadata = factory.create_metadata(SAMPLE_DETAIL, listing=SAMPLE_LISTING)

    assert metadata is not None
    assert metadata.id == "2002699540"
    assert metadata.title == "The Grand Canyon of the Yellowstone [Wyoming]"
    assert metadata.artist == "Thomas Moran"
    assert metadata.date_display == "1876"
    assert metadata.is_public_domain is True
    # "larger" is a raw .tif master; the JPEG-ish "large" derivative is preferred.
    assert metadata.primary_image_url == SAMPLE_DETAIL["resources"][0]["large"]


def test_factory_falls_back_to_tif_when_no_other_derivative_available():
    factory = LOCArtworkFactory()
    tif_only = {
        **SAMPLE_DETAIL,
        "resources": [{"larger": SAMPLE_DETAIL["resources"][0]["larger"]}],
    }
    metadata = factory.create_metadata(tif_only, listing=SAMPLE_LISTING)
    assert metadata is not None
    assert metadata.primary_image_url == SAMPLE_DETAIL["resources"][0]["larger"]


def test_factory_skips_restricted_items():
    factory = LOCArtworkFactory()
    restricted = {**SAMPLE_DETAIL, "unrestricted": False}
    assert factory.create_metadata(restricted, listing=SAMPLE_LISTING) is None


def test_factory_skips_missing_image():
    factory = LOCArtworkFactory()
    no_image = {**SAMPLE_DETAIL, "resources": []}
    listing_no_image = {**SAMPLE_LISTING, "image": {}}
    assert factory.create_metadata(no_image, listing=listing_no_image) is None


def test_factory_falls_back_to_listing_image_when_resources_empty():
    factory = LOCArtworkFactory()
    no_resources = {**SAMPLE_DETAIL, "resources": []}
    metadata = factory.create_metadata(no_resources, listing=SAMPLE_LISTING)
    assert metadata is not None
    assert metadata.primary_image_url == SAMPLE_LISTING["image"]["full"]


# ---------- LOCClient format_filter tests ----------

class TestLOCClientFormatFilter:
    def test_default_format_filter_is_none(self):
        client = LOCClient(museum_info=_make_museum_info())
        assert client.format_filter is None

    def test_format_filter_stored(self):
        client = LOCClient(museum_info=_make_museum_info(), format_filter="poster")
        assert client.format_filter == "poster"

    def test_get_collection_info_reads_search_hits(self):
        client = LOCClient(museum_info=_make_museum_info())
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"search": {"hits": 42}}
        with patch.object(client.session, "get", return_value=mock_resp) as mock_get:
            info = client.get_collection_info()
            assert info["total_objects"] == 42
            call_params = mock_get.call_args_list[0][1]["params"]
            assert call_params.get("fa") == "displayed:anywhere"

    def test_get_collection_info_includes_q_param_when_filter_set(self):
        client = LOCClient(museum_info=_make_museum_info(), format_filter="poster")
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"search": {"hits": 0}}
        with patch.object(client.session, "get", return_value=mock_resp) as mock_get:
            client.get_collection_info()
            call_params = mock_get.call_args_list[0][1]["params"]
            assert call_params.get("q") == "poster"

    def test_get_collection_info_omits_q_param_when_no_filter(self):
        client = LOCClient(museum_info=_make_museum_info())
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"search": {"hits": 0}}
        with patch.object(client.session, "get", return_value=mock_resp) as mock_get:
            client.get_collection_info()
            call_params = mock_get.call_args_list[0][1]["params"]
            assert "q" not in call_params

    def test_iter_collection_stops_on_empty_results(self):
        client = LOCClient(museum_info=_make_museum_info())
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"results": [], "search": {"hits": 0}}
        with patch.object(client.session, "get", return_value=mock_resp) as mock_get:
            results = list(client._iter_collection_impl())
            assert results == []
            call_params = mock_get.call_args_list[0][1]["params"]
            assert call_params.get("fa") == "displayed:anywhere"

    def test_iter_collection_fetches_detail_per_item(self):
        client = LOCClient(museum_info=_make_museum_info())
        listing_resp = MagicMock()
        listing_resp.json.return_value = {
            "results": [SAMPLE_LISTING],
            "search": {"hits": 1},
        }
        next_page_resp = MagicMock()
        next_page_resp.json.return_value = {"results": [], "search": {"hits": 1}}
        detail_resp = MagicMock()
        detail_resp.json.return_value = SAMPLE_DETAIL

        with patch.object(
            client.session, "get", side_effect=[listing_resp, detail_resp, next_page_resp]
        ):
            with patch("time.sleep"):
                results = list(client._iter_collection_impl())

        assert len(results) == 1
        assert results[0].id == "2002699540"
