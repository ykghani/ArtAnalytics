import json
from unittest.mock import MagicMock

import pytest

from src.museums.museum_info import MuseumInfo
from src.museums.philamuseum import (
    PHILAMUSEUMClient,
    PHILAMUSEUMImageProcessor,
    parse_object_page,
)
from src.museums.schemas import PHILAMUSEUMArtworkFactory


def _info():
    return MuseumInfo(
        name="PMA", base_url="https://www.philamuseum.org", code="philamuseum", rate_limit=0.0
    )


def _record(rights_type="Public Domain", rights_id=4, short_id="kMXOM"):
    return {
        "ObjectID": 1,
        "ObjectNumber": "1985-52-14886",
        "Department": "Prints, Drawings, and Photographs",
        "Classification": "Prints",
        "Dated": "Mid- 19th century",
        "DateBegin": 1834,
        "DateEnd": 1866,
        "Medium": "Etching",
        "Dimensions": "Plate: 9 x 9.8 cm",
        "CreditLine": "The Muriel and Philip Berman Gift",
        "OnView": 0,
        "Titles": [{"Title": "A Resting Sheep Bothered by Flies", "DisplayOrder": 1}],
        "Constituents": [
            {"DisplayName": "Wilhelm von Abbema", "DisplayDate": "German, 1812 - 1889", "Nationality": "German"}
        ],
        "Geography": [{"City": "Düsseldorf", "Country": "Germany"}],
        "Views": {
            "RightsType": rights_type,
            "RightsTypeID": rights_id,
            "PrimaryView": {"micrio": {"shortId": short_id, "hasError": False}},
        },
        "iiif_info": {"width": 5662, "height": 4692},
    }


def _page(record):
    body = json.dumps(
        {k: v for k, v in record.items() if k != "iiif_info"}, separators=(",", ":")
    )
    # Split across two RSC chunks, as the real site does.
    mid = len(body) // 2
    chunks = [body[:mid], body[mid:]]
    scripts = "".join(
        f"<script>self.__next_f.push([1,{json.dumps(c)}])</script>" for c in chunks
    )
    return f"<html>{scripts}</html>"


def test_factory_public_domain_maps_fields_and_scales_dimensions():
    md = PHILAMUSEUMArtworkFactory().create_metadata(_record())
    assert md.id == "1"
    assert md.accession_number == "1985-52-14886"
    assert md.title == "A Resting Sheep Bothered by Flies"
    assert md.artist == "Wilhelm von Abbema"
    assert (md.artist_birth_year, md.artist_death_year) == (1812, 1889)
    assert md.is_public_domain is True
    assert md.primary_image_url == "https://iiif.micr.io/kMXOM/full/!2560,2560/0/default.jpg"
    # 5662x4692 fits within 2560x2560 -> 2560x2121
    assert (md.image_pixel_width, md.image_pixel_height) == (2560, 2121)
    assert md.culture == ["Düsseldorf, Germany"]


def test_factory_small_image_not_upscaled():
    rec = _record()
    rec["iiif_info"] = {"width": 1500, "height": 1259}
    md = PHILAMUSEUMArtworkFactory().create_metadata(rec)
    assert (md.image_pixel_width, md.image_pixel_height) == (1500, 1259)


def test_factory_missing_info_leaves_dimensions_none():
    rec = _record()
    rec["iiif_info"] = None
    md = PHILAMUSEUMArtworkFactory().create_metadata(rec)
    assert md.image_pixel_width is None and md.image_pixel_height is None


@pytest.mark.parametrize(
    "rights_type,rights_id",
    [("No Known Claimant", 6), ("AAMD", 8), ("Licensed with Restrictions", 12), ("Public Domain", 6)],
)
def test_factory_skips_non_public_domain(rights_type, rights_id):
    assert PHILAMUSEUMArtworkFactory().create_metadata(_record(rights_type, rights_id)) is None


def test_factory_skips_record_without_image():
    assert PHILAMUSEUMArtworkFactory().create_metadata(_record(short_id=None)) is None


def test_parse_object_page_round_trip():
    parsed = parse_object_page(_page(_record()))
    assert parsed["ObjectID"] == 1
    assert parsed["Views"]["RightsType"] == "Public Domain"
    assert parsed["Titles"][0]["Title"] == "A Resting Sheep Bothered by Flies"


def test_client_get_artwork_details_fetches_page_and_info(monkeypatch):
    client = PHILAMUSEUMClient(_info())
    page = MagicMock(status_code=200, text=_page(_record()))
    page.raise_for_status = MagicMock()
    info = MagicMock(status_code=200)
    info.raise_for_status = MagicMock()
    info.json.return_value = {"width": 1500, "height": 1259}
    client.session = MagicMock()
    client.session.get.side_effect = lambda url, **kw: info if url.endswith("info.json") else page

    md = client.get_artwork_details("1")
    assert md.is_public_domain is True
    assert (md.image_pixel_width, md.image_pixel_height) == (1500, 1259)


def test_client_iter_collection_skips_non_pd(monkeypatch):
    client = PHILAMUSEUMClient(_info())
    monkeypatch.setattr(client, "_fetch_sitemap_ids", lambda i: ["1", "2"] if i == 1 else [])
    records = {"1": _record(), "2": _record("AAMD", 8)}
    records["2"]["ObjectID"] = 2
    monkeypatch.setattr(client, "_fetch_object", lambda oid: records[oid])
    assert [m.id for m in client.iter_collection()] == ["1"]


def test_image_processor_default_prefix(tmp_path):
    proc = PHILAMUSEUMImageProcessor(tmp_path, _info())
    md = PHILAMUSEUMArtworkFactory().create_metadata(_record())
    assert proc.generate_filename(md).startswith("PHILAMUSEUM_1")


def test_client_does_not_cache_pages_to_disk(tmp_path):
    cache_file = tmp_path / "philamuseum_cache.sqlite"
    client = PHILAMUSEUMClient(_info(), cache_file=cache_file)
    assert not hasattr(client.session, "cache")
    assert not cache_file.exists()
