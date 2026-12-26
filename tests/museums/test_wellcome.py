from src.museums.wellcome import WellcomeArtworkFactory

SAMPLE_IMAGE = {
    "id": "abc123img",
    "locations": [
        {
            "url": "https://iiif.wellcomecollection.org/image/L0012345/info.json",
            "license": {
                "id": "pdm",
                "label": "Public Domain Mark",
            },
        }
    ],
    "source": {
        "id": "work789",
        "title": "The nervous system of the frog",
        "contributors": [
            {"agent": {"label": "Thomas Henry Huxley"}}
        ],
        "dates": [{"label": "1871"}],
        "description": "An illustration showing nerve anatomy.",
        "subjects": [{"label": "Anatomy"}, {"label": "Frogs"}],
    },
}

CC_BY_IMAGE = {
    **SAMPLE_IMAGE,
    "locations": [
        {
            "url": "https://iiif.wellcomecollection.org/image/L0099999/info.json",
            "license": {"id": "cc-by", "label": "Attribution 4.0 International (CC BY 4.0)"},
        }
    ],
}


def test_factory_creates_metadata():
    factory = WellcomeArtworkFactory()
    metadata = factory.create_metadata(SAMPLE_IMAGE)

    assert metadata is not None
    assert metadata.id == "abc123img"
    assert metadata.title == "The nervous system of the frog"
    assert metadata.artist == "Thomas Henry Huxley"
    assert metadata.date_display == "1871"
    assert metadata.description == "An illustration showing nerve anatomy."
    assert metadata.keywords == ["Anatomy", "Frogs"]
    assert metadata.is_public_domain is True
    # The IIIF identifier comes from the location's url (L0012345), not the
    # catalogue image's own opaque "id" (abc123img) — using the latter 404s.
    assert metadata.primary_image_url == (
        "https://iiif.wellcomecollection.org/image/L0012345/full/max/0/default.jpg"
    )


def test_factory_skips_non_public_domain():
    """CC-BY (and other non-pdm/cc0 licenses) are filtered out, matching the
    public-domain-only convention used by the other museum clients."""
    factory = WellcomeArtworkFactory()
    assert factory.create_metadata(CC_BY_IMAGE) is None


def test_factory_handles_no_contributors():
    factory = WellcomeArtworkFactory()
    data = {**SAMPLE_IMAGE, "source": {**SAMPLE_IMAGE["source"], "contributors": []}}
    metadata = factory.create_metadata(data)
    assert metadata.artist == "Unknown Artist"


def test_factory_returns_none_on_empty():
    factory = WellcomeArtworkFactory()
    assert factory.create_metadata({}) is None


def test_factory_returns_none_without_iiif_location():
    factory = WellcomeArtworkFactory()
    data = {**SAMPLE_IMAGE, "locations": [{"license": {"id": "pdm"}}]}
    assert factory.create_metadata(data) is None
