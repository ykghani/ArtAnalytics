import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, List, Any, TYPE_CHECKING
from urllib.parse import urljoin

from ..config import settings
from .museum_info import MuseumInfo
from ..utils import setup_logging, fetch_remote_image_dimensions

if TYPE_CHECKING:
    from ..config import Settings


def get_settings():
    from ..config import settings

    return settings


@dataclass
class Dimensions:
    """Class for handling artwork dimensions consistently across all museums"""

    height_cm: Optional[float] = None
    width_cm: Optional[float] = None
    depth_cm: Optional[float] = None
    diameter_cm: Optional[float] = None

    @classmethod
    def from_meters(
        cls,
        height: Optional[float] = None,
        width: Optional[float] = None,
        depth: Optional[float] = None,
        diameter: Optional[float] = None,
    ) -> "Dimensions":
        """Convert dimensions from meters to centimeters"""
        return cls(
            height_cm=height * 100 if height is not None else None,
            width_cm=width * 100 if width is not None else None,
            depth_cm=depth * 100 if depth is not None else None,
            diameter_cm=diameter * 100 if diameter is not None else None,
        )

    @classmethod
    def from_cm(
        cls,
        height: Optional[float] = None,
        width: Optional[float] = None,
        depth: Optional[float] = None,
        diameter: Optional[float] = None,
    ) -> "Dimensions":
        """Create dimensions directly from centimeter measurements"""
        return cls(
            height_cm=height, width_cm=width, depth_cm=depth, diameter_cm=diameter
        )


@dataclass
class ArtworkMetadata:
    """Standardized metadata for artwork across different museums"""

    # Core Identifiers
    id: str
    accession_number: str

    # Basic Artwork Info
    title: str
    artist: str
    artist_display: Optional[str] = None
    artist_bio: Optional[str] = None
    artist_nationality: Optional[str] = None
    artist_birth_year: Optional[int] = None
    artist_death_year: Optional[int] = None

    # Dates
    date_display: Optional[str] = None
    date_start: Optional[str] = None
    date_end: Optional[str] = None

    # Physical Details
    medium: Optional[str] = None
    dimensions: Optional[str] = None
    height_cm: Optional[float] = None
    width_cm: Optional[float] = None
    depth_cm: Optional[float] = None
    diameter_cm: Optional[float] = None

    # Classification & Categories
    department: Optional[str] = None
    artwork_type: Optional[str] = None
    culture: Optional[List[str]] = field(default_factory=list)
    style: Optional[str] = None

    # Rights & Display
    is_public_domain: bool = False
    credit_line: Optional[str] = None
    is_on_view: Optional[bool] = None
    is_highlight: Optional[bool] = None
    is_boosted: Optional[bool] = None
    boost_rank: Optional[int] = None
    has_not_been_viewed_much: Optional[bool] = None

    # Rich Content
    description: Optional[str] = None
    short_description: Optional[str] = None
    provenance: Optional[str] = None
    inscriptions: Optional[List[str]] = field(default_factory=list)
    fun_fact: Optional[str] = None
    style_titles: Optional[List[str]] = field(default_factory=list)
    keywords: Optional[List[str]] = field(default_factory=list)

    # Images
    primary_image_url: Optional[str] = None
    image_urls: Optional[Dict[str, str]] = field(default_factory=dict)

    # Analytics Support
    colorfulness: Optional[float] = None
    color_h: Optional[int] = None
    color_s: Optional[int] = None
    color_l: Optional[int] = None

    # Image Quality & Dimensions (captured during download)
    image_pixel_width: Optional[int] = None
    image_pixel_height: Optional[int] = None
    quality_scores: Optional[Dict[str, int]] = None  # Display-specific quality scores
    quality_score: Optional[int] = None  # Backward compatibility: average of all display scores

    # Jev display-suitability judgments (attached just before persisting; None = unjudged)
    jev_flat_display_p: Optional[float] = None
    jev_fragment_p: Optional[float] = None
    jev_attribution: Optional[str] = None
    jev_appeal: Optional[float] = None
    jev_model: Optional[str] = None
    jev_scored_at: Optional[datetime] = None


class ArtworkMetadataFactory(ABC):
    """Abstract base factory for creating ArtworkMetadata objects"""

    def __init__(self, museum_code: str):
        settings = get_settings()
        self.logger = setup_logging(settings.logs_dir, settings.log_level, museum_code)

    @abstractmethod
    def create_metadata(self, data: Dict[str, Any]) -> ArtworkMetadata:
        pass


class AICArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Art Institute of Chicago artwork metadata"""

    def __init__(self):
        super().__init__("aic")

    def create_metadata(self, data: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        # Validate required fields
        if not data or "id" not in data:
            return None

        try:
            # Extract dimensions data safely
            dimensions_detail = data.get("dimensions_detail", [{}])
            dims = dimensions_detail[0] if dimensions_detail else {}
            height = dims.get("height_cm")
            width = dims.get("width_cm")
            depth = dims.get("depth_cm")
            diameter = dims.get("diameter_cm")

            # Extract color data safely
            color_data = data.get("color", {})

            # Process artist display info
            artist_display = data.get("artist_display", "")
            artist_info = (
                artist_display.split("\n")[0] if artist_display else "Unknown Artist"
            )

            # Extract dates
            date_start = data.get("date_start")
            date_end = data.get("date_end")

            # Construct image URLs using IIIF pattern
            image_id = data.get("image_id")
            if image_id is None:
                self.logger.debug(f"Artwork {data.get('id')} has no image data")
                return None

            # Use shared IIIF URL builder (replaces hardcoded URLs)
            from artserve_shared.iiif import build_aic_iiif_urls_legacy

            image_urls = {}
            if image_id:
                image_urls = build_aic_iiif_urls_legacy(image_id)

            return ArtworkMetadata(
                id=str(data["id"]),
                accession_number=data.get("main_reference_number", ""),
                title=data.get("title", "Untitled"),
                artist=data.get("artist_title", artist_info),
                artist_display=artist_display,
                artist_bio=None,  # AIC doesn't provide this
                artist_nationality=None,  # AIC doesn't provide this directly
                artist_birth_year=None,  # Would need to parse from artist_display
                artist_death_year=None,  # Would need to parse from artist_display
                date_display=data.get("date_display", ""),
                date_start=str(date_start) if date_start is not None else None,
                date_end=str(date_end) if date_end is not None else None,
                medium=data.get("medium_display", ""),
                dimensions=data.get("dimensions", ""),
                height_cm=height,
                width_cm=width,
                depth_cm=depth,
                diameter_cm=diameter,
                department=data.get("department_title", ""),
                artwork_type=data.get("artwork_type_title", ""),
                culture=(
                    [data.get("place_of_origin")] if data.get("place_of_origin") else []
                ),
                style=None,
                is_public_domain=bool(data.get("is_public_domain", False)),
                credit_line=data.get("credit_line", ""),
                is_on_view=bool(data.get("is_on_view", False)),
                is_highlight=False,
                is_boosted=bool(data.get("is_boosted", False)),
                boost_rank=data.get("boost_rank"),
                has_not_been_viewed_much=bool(
                    data.get("has_not_been_viewed_much", False)
                ),
                description=data.get("description"),
                short_description=data.get("short_description"),
                provenance=data.get("provenance_text", ""),
                inscriptions=[insc for insc in [data.get("inscriptions")] if insc],
                fun_fact=None,
                style_titles=data.get("style_titles", []),
                keywords=data.get("term_titles", []),
                primary_image_url=image_urls.get("web") if image_urls else None,
                image_urls=image_urls,
                colorfulness=data.get("colorfulness"),
                color_h=color_data.get("h"),
                color_s=color_data.get("s"),
                color_l=color_data.get("l"),
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for artwork {data.get('id', 'unknown')}: {str(e)}"
            )
            return None


class MetArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Metropolitan Museum artwork metadata"""

    def __init__(self):
        super().__init__("met")

    def create_metadata(self, data: Dict[str, Any]) -> ArtworkMetadata:

        if not data:
            self.logger.debug(f"Received empty data")
            return None

        try:
            # Extract measurements
            measurements = data.get("measurements", []) or []
            height = width = depth = diameter = None
            for measure in measurements:
                if "Height" in measure.get("elementMeasurements", {}):
                    height = measure["elementMeasurements"].get("Height")
                if "Width" in measure.get("elementMeasurements", {}):
                    width = measure["elementMeasurements"].get("Width")
                if "Depth" in measure.get("elementMeasurements", {}):
                    depth = measure["elementMeasurements"].get("Depth")
                if "Diameter" in measure.get("elementMeasurements", {}):
                    diameter = measure["elementMeasurements"].get("Diameter")

            artwork = ArtworkMetadata(
                id=str(data["objectID"]),
                accession_number=data.get("accessionNumber", ""),
                title=data.get("title", "Untitled"),
                artist=data.get("artistDisplayName", "Unknown"),
                artist_display=data.get("artistDisplayBio"),
                artist_bio=None,  # Met provides this in artistDisplayBio
                artist_nationality=data.get("artistNationality"),
                artist_birth_year=(
                    int(data["artistBeginDate"])
                    if data.get("artistBeginDate", "").isdigit()
                    else None
                ),
                artist_death_year=(
                    int(data["artistEndDate"])
                    if data.get("artistEndDate", "").isdigit()
                    else None
                ),
                date_display=data.get("objectDate"),
                date_start=(
                    str(data.get("objectBeginDate"))
                    if data.get("objectBeginDate")
                    else None
                ),
                date_end=(
                    str(data.get("objectEndDate"))
                    if data.get("objectEndDate")
                    else None
                ),
                medium=data.get("medium"),
                dimensions=data.get("dimensions"),
                height_cm=height,
                width_cm=width,
                depth_cm=depth,
                diameter_cm=diameter,
                department=data.get("department"),
                artwork_type=data.get("objectName"),
                culture=[data.get("culture")] if data.get("culture") else [],
                style=None,  # Met doesn't provide this directly
                is_public_domain=data.get("isPublicDomain", False),
                credit_line=data.get("creditLine"),
                is_on_view=bool(data.get("GalleryNumber")),
                is_highlight=data.get("isHighlight", False),
                is_boosted=None,  # Met doesn't have this concept
                boost_rank=None,  # Met doesn't have this concept
                has_not_been_viewed_much=None,  # Met doesn't have this concept
                description=None,  # Met doesn't provide this
                short_description=None,  # Met doesn't provide this
                provenance=None,  # Met provides this but not in API
                inscriptions=(
                    [data.get("inscriptions")] if data.get("inscriptions") else []
                ),
                fun_fact=None,  # Met doesn't have this
                style_titles=[],  # Met doesn't provide this
                keywords=[tag.get("term") for tag in data.get("tags", []) or []],
                primary_image_url=data.get("primaryImage"),
                image_urls=(
                    {
                        "primary": data.get("primaryImage"),
                        "small": data.get("primaryImageSmall"),
                    }
                    if data.get("primaryImage")
                    else {}
                ),
                colorfulness=None,  # Met doesn't provide this
                color_h=None,  # Met doesn't provide this
                color_s=None,  # Met doesn't provide this
                color_l=None,  # Met doesn't provide this
            )

            self.logger.artwork(f"Created metadata for artwork {data.get('objectID')}")
            return artwork

        except Exception as e:
            self.logger.error(f"Error creating metadata: {e}")
            return None


class CMAArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Cleveland Museum of Art artwork metadata"""

    def __init__(self):
        super().__init__("cma")

    def create_metadata(self, data: Dict[str, Any]) -> ArtworkMetadata:

        if not data:
            self.logger.debug(f"Received empty data")
            return None

        artwork_id = data.get("id")
        if artwork_id is None:
            return None

        # Handle dimensions
        dimensions_data = data.get("dimensions", {}).get("framed", {})
        height = dimensions_data.get("height")
        width = dimensions_data.get("width")
        depth = dimensions_data.get("depth")

        # Extract creator info
        creators = data.get("creators", [])
        creator = creators[0] if creators else {}

        # Handle images
        images = data.get("images", {})
        image_urls = {}
        for img_type in ["web", "print", "full"]:
            if img_type in images and "url" in images[img_type]:
                image_urls[img_type] = images[img_type]["url"]

        return ArtworkMetadata(
            id=artwork_id,
            accession_number=data.get("accession_number", ""),
            title=data.get("title", "Untitled"),
            artist=creator.get("description", "Unknown"),
            artist_display=creator.get("description"),
            artist_bio=creator.get("biography"),
            artist_nationality=None,  # CMA provides this in biography
            artist_birth_year=(
                int(creator["birth_year"])
                if creator.get("birth_year", "").isdigit()
                else None
            ),
            artist_death_year=(
                int(creator["death_year"])
                if creator.get("death_year", "").isdigit()
                else None
            ),
            date_display=data.get("creation_date"),
            date_start=(
                str(data.get("creation_date_earliest"))
                if data.get("creation_date_earliest")
                else None
            ),
            date_end=(
                str(data.get("creation_date_latest"))
                if data.get("creation_date_latest")
                else None
            ),
            medium=data.get("technique"),
            dimensions=data.get("measurements"),
            height_cm=height,
            width_cm=width,
            depth_cm=depth,
            diameter_cm=None,  # CMA doesn't typically provide this
            department=data.get("department"),
            artwork_type=data.get("type"),
            culture=data.get("culture", []),
            style=None,  # CMA doesn't provide this directly
            is_public_domain=data.get("share_license_status") == "CC0",
            credit_line=data.get("creditline"),
            is_on_view=bool(data.get("current_location")),
            is_highlight=data.get("is_highlight", False),
            is_boosted=None,  # CMA doesn't have this concept
            boost_rank=None,  # CMA doesn't have this concept
            has_not_been_viewed_much=None,  # CMA doesn't have this concept
            description=data.get("description"),
            short_description=data.get("tombstone"),
            provenance="\n".join(
                p.get("description", "") for p in data.get("provenance", [])
            ),
            inscriptions=[i.get("inscription") for i in data.get("inscriptions", [])],
            fun_fact=data.get("did_you_know"),
            style_titles=[],  # CMA doesn't provide this
            keywords=(
                [tag.get("term") for tag in data.get("tags", [])]
                if data.get("tags")
                else []
            ),
            primary_image_url=image_urls.get("web"),
            image_urls=image_urls,
            colorfulness=None,  # CMA doesn't provide this
            color_h=None,  # CMA doesn't provide this
            color_s=None,  # CMA doesn't provide this
            color_l=None,  # CMA doesn't provide this
        )


def _lacma_extract_year(value: Any) -> Optional[int]:
    """Best-effort 4-digit year extraction from a LACMA constituent begin/end date."""
    if value is None:
        return None
    import re

    match = re.search(r"\d{4}", str(value))
    return int(match.group()) if match else None


class LACMAArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating LACMA (Los Angeles County Museum of Art) artwork metadata.

    Built from a single `results[]` entry of the `/api/search` response:
    `{ id, data: { object: {...} } }`. Public-domain status is not echoed on
    the object itself — it is only true because callers only ever fetch with
    the `publicDomain: true` request filter (see docs/lacma.md §5), so it is
    set unconditionally here.
    """

    def __init__(self):
        super().__init__("lacma")

    def create_metadata(self, entry: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        if not entry:
            return None

        artwork_id = entry.get("id")
        obj = (entry.get("data") or {}).get("object") or {}
        if artwork_id is None or not obj:
            return None

        try:
            titles = obj.get("titles") or []
            title = (titles[0].get("title") if titles else None) or "Untitled"

            constituents = obj.get("constituents") or []
            primary_constituent = constituents[0] if constituents else {}
            artist = primary_constituent.get("displayName") or "Unknown"

            images = obj.get("images") or []
            image_urls: Dict[str, str] = {}
            primary_image_url = None
            if images:
                renditions = images[0].get("renditions") or {}
                image_urls = {k: v for k, v in renditions.items() if v}
                # Prefer desktop (jpg, ~900KB) over primary (webp); avoid the
                # multi-hundred-MB archival `access` TIFF unless nothing else exists.
                primary_image_url = (
                    renditions.get("desktop")
                    or renditions.get("primary")
                    or renditions.get("access")
                )

            if not primary_image_url:
                # No usable image — not useful for a downloader.
                return None

            # LACMA's API returns no pixel dimensions (see docs/lacma.md §6), and
            # metadata-only mode never downloads the image itself — so quality
            # scoring needs a lightweight header-only read of the `desktop`
            # rendition (~900KB) rather than the archival TIFF. Best-effort: a
            # failed fetch just leaves dimensions unset rather than failing the
            # whole artwork.
            image_pixel_width: Optional[int] = None
            image_pixel_height: Optional[int] = None
            dims = fetch_remote_image_dimensions(primary_image_url)
            if dims:
                image_pixel_width, image_pixel_height = dims

            raw_culture = obj.get("culture")
            place_made = obj.get("placeMade") or []
            if raw_culture:
                culture = [raw_culture]
            elif place_made:
                culture = list(place_made)
            else:
                culture = []

            return ArtworkMetadata(
                id=str(artwork_id),
                accession_number=obj.get("accessionNumber", ""),
                title=title,
                artist=artist,
                artist_display=primary_constituent.get("displayBio"),
                artist_bio=None,  # LACMA provides this in displayBio
                artist_nationality=primary_constituent.get("nationality"),
                artist_birth_year=_lacma_extract_year(primary_constituent.get("beginDate")),
                artist_death_year=_lacma_extract_year(primary_constituent.get("endDate")),
                date_display=obj.get("dated"),
                medium=obj.get("medium"),
                dimensions=obj.get("dimensions"),
                department=obj.get("department"),
                artwork_type=obj.get("classification"),
                culture=culture,
                is_public_domain=True,
                credit_line=obj.get("creditLine"),
                primary_image_url=primary_image_url,
                image_urls=image_urls,
                image_pixel_width=image_pixel_width,
                image_pixel_height=image_pixel_height,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for LACMA artwork {artwork_id}: {e}"
            )
            return None


def _harvard_extract_years(displaydate: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """Best-effort birth/death year extraction from a Harvard person's `displaydate`
    string (e.g. "born 1830, died 1900" or "1730-1809"). Returns (birth, death)."""
    if not displaydate:
        return None, None
    import re

    years = re.findall(r"\d{4}", displaydate)
    birth = int(years[0]) if len(years) >= 1 else None
    death = int(years[1]) if len(years) >= 2 else None
    return birth, death


class HARVARDArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Harvard Art Museums artwork metadata.

    Built from a single `records[]` entry of the `/object` response (see
    docs/harvard.md §4). There is no single public-domain boolean on the
    record — `imagepermissionlevel == 0` ("ok to display images at any
    size") combined with a resolvable image URL is the strongest available
    open-access signal (docs/harvard.md §5), so `is_public_domain` is
    derived from that rather than trusted from a dedicated field.
    """

    def __init__(self):
        super().__init__("harvard")

    def create_metadata(self, data: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        if not data or data.get("objectid") is None:
            return None

        try:
            people = data.get("people") or []
            primary_person = people[0] if people else {}
            artist = primary_person.get("name") or "Unknown"
            artist_birth_year, artist_death_year = _harvard_extract_years(
                primary_person.get("displaydate")
            )

            images = data.get("images") or []
            primary_image_url = data.get("primaryimageurl")
            image_urls: Dict[str, str] = {}
            if primary_image_url:
                image_urls["primary"] = primary_image_url
            for img in images:
                base = img.get("baseimageurl")
                if base and "full" not in image_urls:
                    image_urls["full"] = f"{base}/full/full/0/default.jpg"
            if not primary_image_url:
                primary_image_url = image_urls.get("full")

            if not primary_image_url:
                # No usable image — not useful for a downloader.
                return None

            image_permission_level = data.get("imagepermissionlevel")
            is_public_domain = image_permission_level == 0 and bool(primary_image_url)

            culture = [data.get("culture")] if data.get("culture") else []

            return ArtworkMetadata(
                id=str(data["objectid"]),
                accession_number=data.get("objectnumber", ""),
                title=data.get("title") or "Untitled",
                artist=artist,
                artist_display=primary_person.get("displaydate"),
                artist_nationality=primary_person.get("culture"),
                artist_birth_year=artist_birth_year,
                artist_death_year=artist_death_year,
                date_display=data.get("dated"),
                date_start=(
                    str(data["datebegin"]) if data.get("datebegin") is not None else None
                ),
                date_end=(
                    str(data["dateend"]) if data.get("dateend") is not None else None
                ),
                medium=data.get("medium"),
                dimensions=data.get("dimensions"),
                department=data.get("department"),
                artwork_type=data.get("classification") or data.get("worktype"),
                culture=culture,
                style=data.get("style"),
                is_public_domain=is_public_domain,
                credit_line=data.get("creditline"),
                description=data.get("description") or data.get("commentary"),
                provenance=data.get("provenance"),
                primary_image_url=primary_image_url,
                image_urls=image_urls,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for Harvard artwork {data.get('objectid', 'unknown')}: {e}"
            )
            return None


# ---------------------------------------------------------------------------
# Getty (J. Paul Getty Museum) — Linked.Art JSON-LD helpers
#
# Object records are `HumanMadeObject` JSON-LD documents (docs/getty.md §4).
# Image availability/rights live on a *separate* `media/image` resource
# referenced from `shows[]` (§6), fetched independently by the client and
# passed in here alongside the object record.
# ---------------------------------------------------------------------------

GETTY_TITLE_PRIMARY = "https://data.getty.edu/local/thesaurus/object-title-primary"
GETTY_TITLE_DISPLAY = "https://data.getty.edu/local/thesaurus/object-title-display"
GETTY_AAT_DIGITAL_IMAGE = "http://vocab.getty.edu/aat/300215302"
GETTY_CC0_URIS = {
    "http://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
}


def _getty_classified_as_ids(node: Dict[str, Any]) -> List[str]:
    return [c.get("id") for c in (node.get("classified_as") or []) if c.get("id")]


def _getty_is_cc0(rights_node: Dict[str, Any]) -> bool:
    return any(cid in GETTY_CC0_URIS for cid in _getty_classified_as_ids(rights_node))


def _getty_metadata_is_cc0(object_data: Dict[str, Any]) -> bool:
    """§5: metadata rights live on the object's own `subject_to[]`."""
    for entry in object_data.get("subject_to") or []:
        if entry.get("_label") == "License for Collection Metadata":
            return _getty_is_cc0(entry)
    return False


def _getty_image_is_cc0(image_data: Optional[Dict[str, Any]]) -> bool:
    """§5: image rights (the actual Open Content flag) live on the separate
    media/image resource's `subject_to[0]`."""
    if not image_data:
        return False
    subject_to = image_data.get("subject_to") or []
    if not subject_to:
        return False
    return _getty_is_cc0(subject_to[0])


def _getty_extract_title(object_data: Dict[str, Any]) -> Optional[str]:
    entries = object_data.get("identified_by") or []
    for target in (GETTY_TITLE_PRIMARY, GETTY_TITLE_DISPLAY):
        for entry in entries:
            if entry.get("type") != "Name":
                continue
            if target in _getty_classified_as_ids(entry) and entry.get("content"):
                return entry["content"]
    for entry in entries:
        if entry.get("type") == "Name" and entry.get("content"):
            return entry["content"]
    return None


def _getty_find_identified_by(object_data: Dict[str, Any], label: str) -> Optional[Dict[str, Any]]:
    for entry in object_data.get("identified_by") or []:
        if entry.get("_label") == label:
            return entry
    return None


def _getty_dimensions(
    dimension_list: Optional[List[Dict[str, Any]]],
) -> tuple[Optional[str], Optional[float], Optional[float], Optional[float]]:
    """Best-effort (display string, height_cm, width_cm, depth_cm) from a
    Linked.Art `dimension[]` list — matched on `_label`/classified_as text
    since docs/getty.md §4 only confirms value/unit fields exist, not exact
    classification terms."""
    height_cm = width_cm = depth_cm = None
    parts = []
    for entry in dimension_list or []:
        value = entry.get("value")
        if value is None:
            continue
        unit = entry.get("unit")
        unit_label = unit.get("_label") if isinstance(unit, dict) else unit
        parts.append(f"{entry.get('_label', '')}: {value} {unit_label or ''}".strip())

        label = (entry.get("_label") or "").lower()
        classified_labels = " ".join(
            (c.get("_label") or "") for c in (entry.get("classified_as") or [])
        ).lower()
        combined = f"{label} {classified_labels}"

        if unit_label and "cm" in str(unit_label).lower():
            try:
                fvalue = float(value)
            except (TypeError, ValueError):
                fvalue = None
            if fvalue is not None:
                if "height" in combined:
                    height_cm = fvalue
                elif "width" in combined:
                    width_cm = fvalue
                elif "depth" in combined:
                    depth_cm = fvalue

    dimensions_str = "; ".join(parts) if parts else None
    return dimensions_str, height_cm, width_cm, depth_cm


def getty_find_image_ref(object_data: Dict[str, Any]) -> Optional[str]:
    """Return the `media/image` resource URL for an object's primary digital
    image (from `shows[]`, §4/§6), or None if it has no image reference.

    Public (no leading underscore) — the client needs this to know what
    second URL to fetch before metadata can be built.
    """
    shows = object_data.get("shows") or []
    for item in shows:
        if item.get("type") == "VisualItem" and GETTY_AAT_DIGITAL_IMAGE in _getty_classified_as_ids(item):
            if item.get("id"):
                return item["id"]
    for item in shows:
        if item.get("type") == "VisualItem" and item.get("id"):
            return item["id"]
    return None


def _getty_access_point_kind(ap: Dict[str, Any]) -> Optional[str]:
    label = (ap.get("_label") or "").lower()
    ids = " ".join(_getty_classified_as_ids(ap)).lower()
    class_labels = " ".join(
        (c.get("_label") or "") for c in (ap.get("classified_as") or [])
    ).lower()
    combined = f"{label} {ids} {class_labels}"
    if "iiif-image" in combined or "iiif image" in combined:
        return "iiif_base"
    if "thumbnail" in combined:
        return "thumbnail"
    if "full-resolution" in combined or "full resolution" in combined:
        return "full_resolution"
    return None


def _getty_extract_access_points(image_data: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """§6: `digitally_shown_by[].access_point[]`, classified as one of
    iiif-image (base IIIF service), thumbnail, full-resolution."""
    access_points: Dict[str, str] = {}
    if not image_data:
        return access_points
    for shown_by in image_data.get("digitally_shown_by") or []:
        for ap in shown_by.get("access_point") or []:
            ap_id = ap.get("id")
            if not ap_id:
                continue
            kind = _getty_access_point_kind(ap)
            if kind and kind not in access_points:
                access_points[kind] = ap_id
    return access_points


def _getty_build_image_urls(access_points: Dict[str, str]) -> tuple[Optional[str], Dict[str, str]]:
    image_urls: Dict[str, str] = {}
    iiif_base = access_points.get("iiif_base")
    if iiif_base:
        base = iiif_base.rstrip("/")
        image_urls["full"] = f"{base}/full/max/0/default.jpg"
        image_urls["thumbnail"] = f"{base}/full/!600,600/0/default.jpg"
    if access_points.get("full_resolution"):
        image_urls["full_resolution"] = access_points["full_resolution"]
    if access_points.get("thumbnail") and "thumbnail" not in image_urls:
        image_urls["thumbnail"] = access_points["thumbnail"]

    primary = (
        image_urls.get("full")
        or access_points.get("full_resolution")
        or image_urls.get("thumbnail")
    )
    return primary, image_urls


class GETTYArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating J. Paul Getty Museum artwork metadata.

    Built from a Linked.Art `HumanMadeObject` JSON-LD record (docs/getty.md
    §4) plus, when available, its linked `media/image` resource (§6).
    `is_public_domain` requires CC0 on *both* the metadata rights block and
    the image rights block (§5) — they are independent, and Getty's own docs
    treat the image block as the actual Open Content Program signal.
    """

    def __init__(self):
        super().__init__("getty")

    def create_metadata(
        self, object_data: Dict[str, Any], image_data: Optional[Dict[str, Any]] = None
    ) -> Optional[ArtworkMetadata]:
        if not object_data or not object_data.get("id"):
            return None

        artwork_id = object_data["id"].rstrip("/").split("/")[-1]

        try:
            title = _getty_extract_title(object_data) or "Untitled"

            acc_entry = _getty_find_identified_by(object_data, "Accession Number")
            accession_number = (acc_entry or {}).get("content") or ""

            produced_by = object_data.get("produced_by") or {}
            artist = None
            artist_display = None
            for entry in produced_by.get("referred_to_by") or []:
                label = entry.get("_label")
                if label == "Artist/Maker (Producer) Name" and entry.get("content"):
                    artist = entry["content"]
                elif label == "Artist/Maker (Producer) Description" and entry.get("content"):
                    artist_display = entry["content"]

            dimensions_str, height_cm, width_cm, depth_cm = _getty_dimensions(
                object_data.get("dimension")
            )

            access_points = _getty_extract_access_points(image_data)
            primary_image_url, image_urls = _getty_build_image_urls(access_points)

            if not primary_image_url:
                # No usable image — not useful for a downloader.
                self.logger.debug(f"Getty object {artwork_id} has no usable image")
                return None

            metadata_cc0 = _getty_metadata_is_cc0(object_data)
            image_cc0 = _getty_image_is_cc0(image_data)

            return ArtworkMetadata(
                id=artwork_id,
                accession_number=accession_number,
                title=title,
                artist=artist or "Unknown",
                artist_display=artist_display,
                dimensions=dimensions_str,
                height_cm=height_cm,
                width_cm=width_cm,
                depth_cm=depth_cm,
                is_public_domain=metadata_cc0 and image_cc0,
                credit_line="Courtesy of the J. Paul Getty Museum, Los Angeles",
                primary_image_url=primary_image_url,
                image_urls=image_urls,
            )
        except Exception as e:
            self.logger.error(f"Error creating metadata for Getty object {artwork_id}: {e}")
            return None


# ---------------------------------------------------------------------------
# Kunstmuseum Basel — Next.js SSR `__NEXT_DATA__` item records
#
# The client (src/museums/kunstmuseumbasel.py) fetches an item page and hands
# this factory the already-extracted `item` dict from
# `props.pageProps.data.item` (docs/kunstmuseumbasel.md §4). Field values are
# MuseumPlus i18n label objects (`{"LabelTxt_en": ..., "LabelTxt": ...}`),
# hence the `_kmb_label` helper.
# ---------------------------------------------------------------------------

KUNSTMUSEUMBASEL_BASE_URL = "https://sammlung.kunstmuseumbasel.ch"


def _kmb_label(value: Any) -> Optional[str]:
    """Extract display text from a MuseumPlus i18n label object — falls back
    to the German `LabelTxt` when no English translation exists (several
    records only have `LabelTxt`, per §4) — or returns a plain string as-is."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    if isinstance(value, dict):
        return value.get("LabelTxt_en") or value.get("LabelTxt") or None
    return None


def _kmb_extract_image_paths(item: Dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    """Return (thumb_path, full_path) relative multimedia paths from
    `ObjDetailMultimediaRef.Items[0].Multimedia[0]` (§4/§6), or (None, None)."""
    ref = item.get("ObjDetailMultimediaRef") or {}
    items_list = ref.get("Items") or []
    if not items_list:
        return None, None
    multimedia_list = items_list[0].get("Multimedia") or []
    if not multimedia_list:
        return None, None
    mm = multimedia_list[0] or {}
    return mm.get("thumb"), mm.get("full")


def _kmb_is_public_domain(rights_text: Optional[str]) -> bool:
    """§5: `ObjDetailRightsTxt` is the per-record rights field. An empty/
    absent field is treated as public domain; a populated one names a real
    rights holder (e.g. a ProLitteris credit) and is treated as not public
    domain — unless it explicitly says otherwise (e.g. "gemeinfrei" /
    "public domain"), so a benign PD annotation isn't misread as a rights
    claim."""
    if not rights_text or not rights_text.strip():
        return True
    lowered = rights_text.strip().lower()
    return "gemeinfrei" in lowered or "public domain" in lowered


class KunstmuseumBaselArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Kunstmuseum Basel artwork metadata from a single
    item record (see module docstring above and docs/kunstmuseumbasel.md)."""

    def __init__(self):
        super().__init__("kunstmuseumbasel")

    def create_metadata(self, item: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        if not item or item.get("Id") is None:
            return None

        artwork_id = str(item["Id"])
        try:
            title = _kmb_label(item.get("ObjDetailTitleTxt")) or "Untitled"

            artist = (
                _kmb_label(item.get("ObjListArtistTxt"))
                or _kmb_label(item.get("ObjDetailArtistTxt"))
                or "Unknown Artist"
            )

            date_display = None
            sort_date = item.get("ObjSortDateFromNum")
            if sort_date is not None:
                date_display = str(sort_date)
            if not date_display:
                date_display = _kmb_label(item.get("ObjDetailDateTxt"))

            accession_number = (
                _kmb_label(item.get("ObjDetailNumberTxt")) or f"KUNSTMUSEUMBASEL-{artwork_id}"
            )
            dimensions = _kmb_label(item.get("ObjDetailDimensionTxt"))
            medium = _kmb_label(item.get("ObjDetailMaterialTechniqueTxt"))
            description = _kmb_label(item.get("ObjDetailDescriptionTxt"))
            rights_text = _kmb_label(item.get("ObjDetailRightsTxt"))
            if not _kmb_is_public_domain(rights_text):
                return None

            thumb_path, full_path = _kmb_extract_image_paths(item)
            if not full_path:
                # No usable image — not useful for a downloader.
                self.logger.debug(f"Kunstmuseum Basel item {artwork_id} has no usable image")
                return None

            base = f"{KUNSTMUSEUMBASEL_BASE_URL}/"
            primary_image_url = urljoin(base, full_path)
            image_urls = {"large": primary_image_url}
            if thumb_path:
                image_urls["small"] = urljoin(base, thumb_path)

            # No pixel dimensions in the item JSON (§10) — read them from the
            # `large` rendition's header. Hotlink protection (§6) requires a
            # same-origin Referer even for this partial read.
            image_pixel_width: Optional[int] = None
            image_pixel_height: Optional[int] = None
            dims = fetch_remote_image_dimensions(
                primary_image_url, headers={"Referer": base}
            )
            if dims:
                image_pixel_width, image_pixel_height = dims

            return ArtworkMetadata(
                id=artwork_id,
                accession_number=accession_number,
                title=title,
                artist=artist,
                date_display=date_display,
                medium=medium,
                dimensions=dimensions,
                description=description,
                is_public_domain=True,
                credit_line=rights_text,
                primary_image_url=primary_image_url,
                image_urls=image_urls,
                image_pixel_width=image_pixel_width,
                image_pixel_height=image_pixel_height,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for Kunstmuseum Basel item {artwork_id}: {e}"
            )
            return None


# ---------------------------------------------------------------------------
# The Walters Art Museum — static CSV data dump
#
# The client (src/museums/walters.py) downloads and joins three CSVs from
# https://github.com/WaltersArtMuseum/api-thewalters-org (docs/walters.md
# §2): `art.csv` (one row per object), `media.csv` (one row per image,
# joined on ObjectID), and `creators.csv` (artist records, joined via
# art.csv's pipe-delimited `Creators` column).
# ---------------------------------------------------------------------------


def _walters_pick_primary_media(media_rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Pick the best media.csv row for an object: `IsPrimary == "1"` first,
    then lowest `Rank`, matching the columns confirmed live in docs/walters.md
    §6 (`ObjectID, MediaXrefID, ImageURL, Filename, MediaType, MediaView,
    Rank, IsPrimary`)."""
    if not media_rows:
        return None

    def sort_key(row: Dict[str, Any]) -> tuple:
        is_primary = (row.get("IsPrimary") or "").strip()
        primary_flag = 0 if is_primary == "1" else 1
        try:
            rank = int((row.get("Rank") or "").strip())
        except ValueError:
            rank = 999999
        return (primary_flag, rank)

    return sorted(media_rows, key=sort_key)[0]


def _walters_creator_names(
    creators_field: Optional[str], creators_by_id: Optional[Dict[str, Dict[str, Any]]]
) -> tuple[str, Optional[str]]:
    """Resolve art.csv's pipe-delimited `Creators` ID list against
    creators.csv (`id, sort_name, name, CreatorURL, gender, biography, date,
    CreatorArt` — confirmed live). Returns (semicolon-joined display names,
    first creator's biography/date text, e.g. "(Persian, ca. 1565-1635)")."""
    if not creators_field or not creators_by_id:
        return "Unknown Artist", None

    names: List[str] = []
    bio: Optional[str] = None
    for creator_id in (c.strip() for c in creators_field.split("|")):
        if not creator_id:
            continue
        creator = creators_by_id.get(creator_id)
        if not creator:
            continue
        name = (creator.get("name") or "").strip()
        if not name:
            continue
        names.append(name)
        if bio is None:
            bio = (creator.get("biography") or "").strip() or (creator.get("date") or "").strip() or None

    if not names:
        return "Unknown Artist", None
    return "; ".join(names), bio


class WALTERSArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating The Walters Art Museum artwork metadata.

    Built from one `art.csv` row plus its joined `media.csv` rows (for the
    image URL, §6) and a `creators.csv` id->row lookup (for artist
    names/bio) — see the client's module docstring and docs/walters.md §4.

    `is_public_domain` is set True unconditionally: there is no per-record
    rights field anywhere in the dump (docs/walters.md §5) — the museum's
    CC0 claim is only a blanket, prose publisher-level policy statement with
    explicit-but-unflagged exceptions for loaned works and works not yet
    public domain by age. This is a server-side-trust-only signal, weaker
    even than LACMA's case (LACMA.md §5): there isn't a boolean to request,
    only a policy claim to trust wholesale.
    """

    def __init__(self):
        super().__init__("walters")

    def create_metadata(
        self,
        art_row: Dict[str, Any],
        media_rows: Optional[List[Dict[str, Any]]] = None,
        creators_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Optional[ArtworkMetadata]:
        if not art_row:
            return None

        object_id = (art_row.get("ObjectID") or "").strip()
        if not object_id:
            return None

        try:
            primary_media = _walters_pick_primary_media(media_rows or [])
            primary_image_url = ((primary_media or {}).get("ImageURL") or "").strip()
            if not primary_image_url:
                # No resolvable image — not useful for a downloader.
                return None
            image_urls = {"raw": primary_image_url}

            artist, artist_display = _walters_creator_names(
                art_row.get("Creators"), creators_by_id
            )

            culture_raw = (art_row.get("Culture") or "").strip()
            culture = [culture_raw] if culture_raw else []

            inscriptions_raw = (art_row.get("Inscriptions") or "").strip()

            # No width/height column in either CSV (§10) — read them off the
            # same `/images/raw/` rendition used as primary_image_url, the
            # display-appropriate size the research doc recommends (§6).
            image_pixel_width: Optional[int] = None
            image_pixel_height: Optional[int] = None
            dims = fetch_remote_image_dimensions(primary_image_url)
            if dims:
                image_pixel_width, image_pixel_height = dims

            return ArtworkMetadata(
                id=object_id,
                accession_number=(art_row.get("ObjectNumber") or "").strip(),
                title=(art_row.get("Title") or "").strip() or "Untitled",
                artist=artist,
                artist_display=artist_display,
                date_display=(art_row.get("DateText") or "").strip() or None,
                date_start=(art_row.get("DateBeginYear") or "").strip() or None,
                date_end=(art_row.get("DateEndYear") or "").strip() or None,
                medium=(art_row.get("Medium") or "").strip() or None,
                dimensions=(art_row.get("Dimensions") or "").strip() or None,
                artwork_type=(art_row.get("ObjectName") or "").strip() or None,
                culture=culture,
                style=(art_row.get("Style") or "").strip() or None,
                is_public_domain=True,
                credit_line=(art_row.get("CreditLine") or "").strip() or None,
                description=(art_row.get("Description") or "").strip() or None,
                provenance=(art_row.get("Provenance") or "").strip() or None,
                inscriptions=[inscriptions_raw] if inscriptions_raw else [],
                primary_image_url=primary_image_url,
                image_urls=image_urls,
                image_pixel_width=image_pixel_width,
                image_pixel_height=image_pixel_height,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for Walters object {object_id}: {e}"
            )
            return None


# ---------------------------------------------------------------------------
# Whitney Museum of American Art — GET /api/artworks JSON entries
#
# The client (src/museums/whitney.py) fetches paginated
# `{"data": [...], "meta": {"total": N}}` responses and hands this factory
# one `data[]` entry (docs/whitney.md §4).
# ---------------------------------------------------------------------------

_WHITNEY_COPYRIGHT_RE = re.compile(r"©|&copy;", re.IGNORECASE)


def _whitney_small_image_url(base_url: str) -> Optional[str]:
    """Best-effort `small_` rendition URL derived from the base rendition
    (docs/whitney.md §6) — insert the `small_` prefix onto the filename
    segment only, e.g. `.../artwork/2462/74_112_cropped.jpg` ->
    `.../artwork/2462/small_74_112_cropped.jpg`."""
    if not base_url:
        return None
    idx = base_url.rfind("/")
    if idx == -1:
        return None
    return base_url[: idx + 1] + "small_" + base_url[idx + 1 :]


class WHITNEYArtworkFactory(ArtworkMetadataFactory):
    """Factory for creating Whitney Museum of American Art artwork metadata.

    Built from a single `data[]` entry of `GET /api/artworks`
    (`{"id", "attributes": {...}}`, docs/whitney.md §4).

    Rights (docs/whitney.md §5): Whitney has **no per-record rights field
    and no query-side rights filter at all** — unlike LACMA's trusted
    `publicDomain` request parameter (see `LACMAArtworkFactory` above),
    there is nothing server-side to lean on here. The only available signal
    is the unstructured `description` HTML field, which carries an inline
    `©` credit when a work is still under copyright. A printed `©` causes
    the record to be skipped entirely (`create_metadata` returns `None`);
    absence of `©` is used as a best-effort proxy for "no rights holder
    printed in this caption" and yielded as `is_public_domain=True` — it is
    **not** a verified public-domain/CC0 declaration by the museum (a blank
    caption does not prove the work is out of copyright), and the Whitney's
    own API terms license this data for noncommercial/fair-use only
    regardless of any individual record's copyright status. Downstream
    consumers must not treat `is_public_domain=True` here as equivalent to
    a verified rights flag.
    """

    def __init__(self):
        super().__init__("whitney")

    def create_metadata(self, entry: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        if not entry:
            return None

        attributes = entry.get("attributes") or {}
        artwork_id = entry.get("id") or attributes.get("tms_id") or attributes.get("id")
        if artwork_id is None:
            return None

        try:
            images = attributes.get("images") or []
            primary_image_url = images[0].get("url") if images else None
            if not primary_image_url:
                # No usable image — not useful for a downloader.
                return None

            image_urls = {"base": primary_image_url}
            small_url = _whitney_small_image_url(primary_image_url)
            if small_url:
                image_urls["small"] = small_url

            description = attributes.get("description")
            is_public_domain = not bool(
                description and _WHITNEY_COPYRIGHT_RE.search(description)
            )
            if not is_public_domain:
                # A printed © credit names a live rights holder — skip
                # rather than yield a non-PD record (see class docstring).
                return None

            # No pixel dimensions anywhere in the API response (§10) — the
            # base rendition is already the largest/only non-thumbnail asset
            # Whitney serves (~570KB), so a partial header read of it is the
            # cheapest correct source of truth.
            image_pixel_width: Optional[int] = None
            image_pixel_height: Optional[int] = None
            dims = fetch_remote_image_dimensions(primary_image_url)
            if dims:
                image_pixel_width, image_pixel_height = dims

            return ArtworkMetadata(
                id=str(artwork_id),
                accession_number=attributes.get("accession_number", ""),
                title=attributes.get("title") or "Untitled",
                artist=attributes.get("display_artist_text") or "Unknown",
                date_display=attributes.get("display_date"),
                medium=attributes.get("medium"),
                dimensions=attributes.get("dimensions"),
                department=attributes.get("department"),
                artwork_type=attributes.get("classification"),
                is_public_domain=is_public_domain,
                credit_line=attributes.get("credit_line"),
                is_on_view=attributes.get("on_view"),
                description=description,
                primary_image_url=primary_image_url,
                image_urls=image_urls,
                image_pixel_width=image_pixel_width,
                image_pixel_height=image_pixel_height,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for Whitney artwork {artwork_id}: {e}"
            )
            return None


def _philamuseum_extract_years(display_date: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """Birth/death years from a PMA constituent `DisplayDate` like "German, 1812 - 1889"."""
    if not display_date:
        return None, None
    years = re.findall(r"\b(\d{4})\b", display_date)
    if len(years) >= 2:
        return int(years[0]), int(years[1])
    if len(years) == 1 and re.search(r"\bborn\b|\bb\.", display_date, re.I):
        return int(years[0]), None
    return None, None


class PHILAMUSEUMArtworkFactory(ArtworkMetadataFactory):
    """Factory for Philadelphia Museum of Art artwork metadata.

    Built from a dict of fields lifted out of an object page's Next.js RSC
    payload (`ObjectID`, `Titles`, `Constituents`, `Views`, ... — docs/philamuseum.md
    §4) plus an optional `iiif_info` ({"width", "height"}) taken from the IIIF
    `info.json` sidecar (§10).

    Rights (docs/philamuseum.md §5): unlike LACMA's trusted request filter, PMA
    exposes a per-record `Views.RightsType` on the object page, so
    `is_public_domain` is derived from that field (`RightsTypeID == 4` /
    "Public Domain") and records with any other rights type are skipped.
    This is still only the museum's own PD assertion, not a CC0 grant and not
    independently verified; PMA disclaims accuracy of its rights information.
    """

    IMAGE_TEMPLATE = "https://iiif.micr.io/{short_id}/full/!2560,2560/0/default.jpg"
    PUBLIC_DOMAIN_RIGHTS_TYPE_ID = 4

    def __init__(self):
        super().__init__("philamuseum")

    @classmethod
    def is_public_domain_record(cls, entry: Dict[str, Any]) -> bool:
        views = entry.get("Views") or {}
        return (
            views.get("RightsTypeID") == cls.PUBLIC_DOMAIN_RIGHTS_TYPE_ID
            and views.get("RightsType") == "Public Domain"
        )

    def create_metadata(self, entry: Dict[str, Any]) -> Optional[ArtworkMetadata]:
        if not entry:
            return None

        artwork_id = entry.get("ObjectID")
        if artwork_id is None:
            return None

        try:
            if not self.is_public_domain_record(entry):
                return None

            views = entry.get("Views") or {}
            micrio = (views.get("PrimaryView") or {}).get("micrio") or {}
            short_id = micrio.get("shortId")
            if not short_id or micrio.get("hasError"):
                # No usable image — not useful for a downloader.
                return None

            primary_image_url = self.IMAGE_TEMPLATE.format(short_id=short_id)
            image_urls = {
                "thumbnail": f"https://iiif.micr.io/{short_id}/full/512,/0/default.jpg",
                "display": primary_image_url,
            }

            # Real native pixel size comes from info.json; the display rendition
            # is fit within 2560x2560 and never upscaled, so scale to match.
            image_pixel_width: Optional[int] = None
            image_pixel_height: Optional[int] = None
            info = entry.get("iiif_info") or {}
            native_w, native_h = info.get("width"), info.get("height")
            if isinstance(native_w, int) and isinstance(native_h, int) and native_w > 0 and native_h > 0:
                scale = min(1.0, 2560 / max(native_w, native_h))
                image_pixel_width = max(1, round(native_w * scale))
                image_pixel_height = max(1, round(native_h * scale))

            titles = entry.get("Titles") or []
            title = (titles[0].get("Title") if titles else None) or "Untitled"

            constituents = entry.get("Constituents") or []
            primary = constituents[0] if constituents else {}
            artist = primary.get("DisplayName") or "Unknown"
            birth, death = _philamuseum_extract_years(primary.get("DisplayDate"))

            culture = []
            for geo in entry.get("Geography") or []:
                place = ", ".join(p for p in (geo.get("City"), geo.get("Country")) if p)
                if place and place not in culture:
                    culture.append(place)

            on_view = entry.get("OnView")

            return ArtworkMetadata(
                id=str(artwork_id),
                accession_number=entry.get("ObjectNumber") or views.get("AccessionNumber") or "",
                title=title,
                artist=artist,
                artist_display=primary.get("DisplayDate"),
                artist_nationality=primary.get("Nationality"),
                artist_birth_year=birth,
                artist_death_year=death,
                date_display=entry.get("Dated"),
                date_start=str(entry["DateBegin"]) if entry.get("DateBegin") is not None else None,
                date_end=str(entry["DateEnd"]) if entry.get("DateEnd") is not None else None,
                medium=entry.get("Medium"),
                dimensions=entry.get("Dimensions"),
                department=entry.get("Department"),
                artwork_type=entry.get("Classification"),
                culture=culture,
                is_public_domain=True,
                credit_line=entry.get("CreditLine"),
                is_on_view=bool(on_view) if on_view is not None else None,
                primary_image_url=primary_image_url,
                image_urls=image_urls,
                image_pixel_width=image_pixel_width,
                image_pixel_height=image_pixel_height,
            )
        except Exception as e:
            self.logger.error(
                f"Error creating metadata for Philadelphia Museum of Art artwork {artwork_id}: {e}"
            )
            return None
