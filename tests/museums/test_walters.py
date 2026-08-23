from unittest.mock import patch

import pytest

from src.museums.walters import WALTERSClient, WALTERSProgressTracker
from src.museums.schemas import WALTERSArtworkFactory
from src.museums.museum_info import MuseumInfo


@pytest.fixture(autouse=True)
def _mock_image_dimensions():
    """WALTERSArtworkFactory does a live header-read to get pixel dimensions
    (neither CSV supplies them). Mock it everywhere in this file so tests stay
    fast/deterministic and don't depend on art.thewalters.org being up."""
    with patch(
        "src.museums.schemas.fetch_remote_image_dimensions", return_value=(1337, 1799)
    ):
        yield


def _make_museum_info(rate_limit: float = 0.0):
    return MuseumInfo(
        name="The Walters Art Museum",
        base_url="https://raw.githubusercontent.com/WaltersArtMuseum/api-thewalters-org/main",
        code="walters",
        rate_limit=rate_limit,
    )


ART_ROW = {
    "ObjectID": "7",
    "ObjectNumber": "54.975",
    "ObjectName": "statuettes (statues)",
    "DateBeginYear": "-425",
    "DateEndYear": "-400",
    "DateText": "late 5th century BCE (Classical)",
    "Title": "Zeus",
    "Dimensions": "H: 13 7/8 in. (35.3 cm)",
    "Medium": "bronze",
    "Style": "",
    "Culture": "Etruscan or Italic",
    "Inscriptions": "",
    "Classification": "Metal",
    "Description": "<p>The god is nude...</p>",
    "CreditLine": " Walters Art Museum, 1931, by bequest.",
    "Provenance": "Henry Walters, Baltimore, 1930, by purchase.",
    "Images": "PS1_54.975_Back_DD_T08.jpg|PS1_54.975_Fnt_DD_T08.jpg",
    "CollectionID": "ROM",
    "Creators": "6741|4237",
}

MEDIA_ROWS = [
    {
        "ObjectID": "7",
        "MediaXrefID": "1",
        "ImageURL": "https://art.thewalters.org/images/raw/PS1_54.975_Back_DD_T08.jpg",
        "Filename": "PS1_54.975_Back_DD_T08.jpg",
        "MediaType": "Image",
        "MediaView": "Back",
        "Rank": "2",
        "IsPrimary": "0",
    },
    {
        "ObjectID": "7",
        "MediaXrefID": "2",
        "ImageURL": "https://art.thewalters.org/images/raw/PS1_54.975_Fnt_DD_T08.jpg",
        "Filename": "PS1_54.975_Fnt_DD_T08.jpg",
        "MediaType": "Image",
        "MediaView": "Front",
        "Rank": "1",
        "IsPrimary": "1",
    },
]

CREATORS_BY_ID = {
    "6741": {
        "id": "6741",
        "sort_name": "'Abbasi, Riza",
        "name": "Riza 'Abbasi",
        "biography": "",
        "date": " (Persian, ca. 1565-1635)",
    },
    "4237": {
        "id": "4237",
        "sort_name": "'Abbasi, Shaykh",
        "name": "Shaykh 'Abbasi",
        "biography": "",
        "date": " (Persian, active 1650-1684)",
    },
}


# ---------- factory ----------


def test_factory_creates_metadata():
    factory = WALTERSArtworkFactory()
    metadata = factory.create_metadata(ART_ROW, MEDIA_ROWS, CREATORS_BY_ID)

    assert metadata is not None
    assert metadata.id == "7"
    assert metadata.accession_number == "54.975"
    assert metadata.title == "Zeus"
    assert metadata.artist == "Riza 'Abbasi; Shaykh 'Abbasi"
    assert metadata.artist_display == "(Persian, ca. 1565-1635)"
    assert metadata.medium == "bronze"
    assert metadata.culture == ["Etruscan or Italic"]
    assert metadata.is_public_domain is True
    # IsPrimary row wins over the higher-rank non-primary row.
    assert metadata.primary_image_url == (
        "https://art.thewalters.org/images/raw/PS1_54.975_Fnt_DD_T08.jpg"
    )
    assert metadata.image_pixel_width == 1337
    assert metadata.image_pixel_height == 1799


def test_factory_picks_lowest_rank_when_no_primary_flagged():
    media_rows = [
        {**MEDIA_ROWS[0], "IsPrimary": "0", "Rank": "2"},
        {**MEDIA_ROWS[1], "IsPrimary": "0", "Rank": "1"},
    ]
    metadata = WALTERSArtworkFactory().create_metadata(ART_ROW, media_rows, CREATORS_BY_ID)
    assert metadata.primary_image_url.endswith("Fnt_DD_T08.jpg")


def test_factory_skips_missing_image():
    metadata = WALTERSArtworkFactory().create_metadata(ART_ROW, [], CREATORS_BY_ID)
    assert metadata is None


def test_factory_returns_none_on_empty():
    assert WALTERSArtworkFactory().create_metadata({}) is None


def test_factory_defaults_artist_when_no_creators():
    row = {**ART_ROW, "Creators": ""}
    metadata = WALTERSArtworkFactory().create_metadata(row, MEDIA_ROWS, CREATORS_BY_ID)
    assert metadata.artist == "Unknown Artist"
    assert metadata.artist_display is None


def test_factory_defaults_title_when_missing():
    row = {**ART_ROW, "Title": ""}
    metadata = WALTERSArtworkFactory().create_metadata(row, MEDIA_ROWS, CREATORS_BY_ID)
    assert metadata.title == "Untitled"


# ---------- client CSV loading / iteration ----------


class TestWALTERSClient:
    def test_iter_collection_filters_and_joins(self, tmp_path):
        art_csv = tmp_path / "art.csv"
        media_csv = tmp_path / "media.csv"
        creators_csv = tmp_path / "creators.csv"

        art_csv.write_text(
            "ObjectID,ObjectNumber,Title,Images,Creators,Culture,Medium,ObjectName,"
            "DateBeginYear,DateEndYear,DateText,Dimensions,Style,Inscriptions,"
            "Description,CreditLine,Provenance,CollectionID\n"
            "7,54.975,Zeus,PS1_54.975_Fnt_DD_T08.jpg,6741,Etruscan,bronze,statuettes,"
            "-425,-400,late 5th c.,H: 13 in.,,,,,,\n"
            "8,99.1,No Image Object,,,,,,,,,,,,,,,\n",
            encoding="utf-8",
        )
        media_csv.write_text(
            "ObjectID,MediaXrefID,ImageURL,Filename,MediaType,MediaView,Rank,IsPrimary\n"
            "7,1,https://art.thewalters.org/images/raw/PS1_54.975_Fnt_DD_T08.jpg,"
            "PS1_54.975_Fnt_DD_T08.jpg,Image,Front,1,1\n",
            encoding="utf-8",
        )
        creators_csv.write_text(
            "id,sort_name,name,CreatorURL,gender,biography,date,CreatorArt\n"
            "6741,test,Test Artist,,,,,\n",
            encoding="utf-8",
        )

        client = WALTERSClient(museum_info=_make_museum_info(), data_dump_path=tmp_path)
        with patch.object(client, "_download_csv"):
            results = list(client._iter_collection_impl())

        # Object 8 has no Images value and is filtered out client-side (§3).
        assert [m.id for m in results] == ["7"]
        assert results[0].artist == "Test Artist"

    def test_iter_collection_skips_already_processed_ids(self, tmp_path):
        art_csv = tmp_path / "art.csv"
        media_csv = tmp_path / "media.csv"
        creators_csv = tmp_path / "creators.csv"

        art_csv.write_text(
            "ObjectID,ObjectNumber,Title,Images,Creators\n"
            "7,54.975,Zeus,PS1_54.975_Fnt_DD_T08.jpg,\n",
            encoding="utf-8",
        )
        media_csv.write_text(
            "ObjectID,MediaXrefID,ImageURL,Filename,MediaType,MediaView,Rank,IsPrimary\n"
            "7,1,https://art.thewalters.org/images/raw/PS1_54.975_Fnt_DD_T08.jpg,"
            "PS1_54.975_Fnt_DD_T08.jpg,Image,Front,1,1\n",
            encoding="utf-8",
        )
        creators_csv.write_text("id,sort_name,name,CreatorURL,gender,biography,date,CreatorArt\n", encoding="utf-8")

        tracker = WALTERSProgressTracker(progress_file=tmp_path / "progress.json")
        tracker.state.processed_ids.add("7")
        client = WALTERSClient(
            museum_info=_make_museum_info(), progress_tracker=tracker, data_dump_path=tmp_path
        )
        with patch.object(client, "_download_csv"):
            results = list(client._iter_collection_impl())

        assert results == []

    def test_get_artwork_details_not_supported(self):
        client = WALTERSClient(museum_info=_make_museum_info())
        assert client._get_artwork_details_impl("7") is None

    def test_get_auth_header_empty(self):
        client = WALTERSClient(museum_info=_make_museum_info())
        assert client._get_auth_header() == ""
