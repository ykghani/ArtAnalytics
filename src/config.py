import os
from pathlib import Path
from pydantic import EmailStr, Field
from pydantic_settings import BaseSettings
from typing import Optional, Dict, Any
from enum import Enum

from .museums.museum_info import MuseumInfo
from .log_level import LogLevel
from artserve_shared.museums import MUSEUMS as SHARED_MUSEUMS


class MuseumQuerySettings(BaseSettings):
    """Museum-specific API query parameters"""

    # Met Museum parameters
    met_departments: str = Field(
        default="1|5|6|9|10|11|12|13|14|15|17|19|21",
        # 1: American Decorative Arts, 5: Africa/Oceania/Americas, 6: Asian Art,
        # 9: Drawings & Prints, 10: Egyptian Art, 11: European Paintings,
        # 12: European Sculpture/Decorative Arts, 13: Greek & Roman Art, 14: Islamic Art,
        # 15: Robert Lehman Collection, 17: Medieval Art, 19: Photographs, 21: Modern Art
        description="Pipe-separated department IDs for Met Museum",
    )

    # AIC parameters
    aic_departments: str = Field(
        default="Modern Art|Contemporary Art|Prints and Drawings|Photography",
        description="Pipe-separated department names for AIC",
    )
    aic_artwork_types: str = Field(
        default="Painting|Drawing|Print|Photograph",
        description="Pipe-separated artwork types for AIC",
    )

    # CMA parameters
    cma_departments: str = Field(
        default="|".join(
            [
                "African Art",
                "American Painting and Sculpture",
                "Art of the Americas",
                "Chinese Art",
                "Contemporary Art",
                "Decorative Art and Design",
                "Drawings",
                "Egyptian and Ancient Near Eastern Art",
                "European Painting and Sculpture",
                "Greek and Roman Art",
                "Indian and South East Asian Art",
                "Islamic Art",
                "Japanese Art",
                "Korean Art",
                "Medieval Art",
                "Modern European Painting and Sculpture",
                "Oceania",
                "Photography",
                "Prints",
                "Textiles",
            ]
        ),
        description="Pipe-separated department names for CMA, excludes depts that don't translate well to digital use cases (e.g., Performing Arts, Music & Film)",
    )
    cma_types: str = Field(
        default="Drawing|Painting|Photograph|Print",
        description="Pipe-separated artwork types for CMA",
    )

    def get_met_params(self) -> Dict[str, Any]:
        """Get Met Museum query parameters"""
        return {
            "departmentIds": self.met_departments,
            # Note: Omitting isHighlight parameter to get ALL artworks (highlights + non-highlights)
            "hasImages": True,
            "isPublicDomain": True,
        }

    def get_aic_params(self) -> Dict[str, Any]:
        """Get AIC query parameters"""
        return {
            "department_title": self.aic_departments,
            "artwork_type_title": self.aic_artwork_types,
            "is_public_domain": True,
            "has_multimedia_resources": True,
        }

    def get_cma_params(self) -> Dict[str, Any]:
        """Get CMA query parameters"""
        return {
            # 'department': self.cma_departments,
            # 'type': self.cma_types,
            "has_image": 1,
            "cc0": None,
        }

    def get_harvard_params(self) -> Dict[str, Any]:
        """Get Harvard Art Museums query parameters.

        `q=imagepermissionlevel:0` restricts to "ok to display images at any
        size" — the practical open-access filter (see docs/harvard.md §5).
        """
        return {
            "hasimage": 1,
            "q": "imagepermissionlevel:0",
        }


class MuseumConfig(BaseSettings):
    """Configurations for specific museums"""

    api_base_url: str = Field(...)
    api_version: str = Field(default="v1")
    rate_limit: float = Field(default=1.0)
    user_agent: str = Field(...)
    contact_email: EmailStr = Field(default="")
    api_key: Optional[str] = Field(default=None)
    code: str = Field(...)
    use_data_dump: bool = Field(default=False)
    data_dump_path: Optional[Path] = Field(default=None)

    def to_museum_info(self) -> MuseumInfo:
        """Convert config to MuseumInfo instance"""
        return MuseumInfo(
            name=self.name if hasattr(self, "name") else f"{self.code.upper()} Museum",
            base_url=self.api_base_url,
            code=self.code,
            user_agent=self.user_agent,
            api_version=self.api_version,
            rate_limit=self.rate_limit,
            requires_api_key=self.api_key is not None,
        )

    class Config:
        validate_assignment = True
        extra = "allow"


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    log_level: LogLevel = Field(
        default=LogLevel.PROGRESS,
        env="LOG_LEVEL",
        description="Logging level for the application",
    )

    # Common Settings
    default_contact_email: Optional[EmailStr] = Field(default=None, env="DEFAULT_CONTACT_EMAIL")

    # Museum-specific Settings
    aic_api_base_url: str = Field(
        default="https://api.artic.edu/api/v1/artworks", env="AIC_API_BASE_URL"
    )
    aic_user_agent: str = Field(default="AIC-ArtDownloadBot/1.0", env="AIC_USER_AGENT")
    aic_rate_limit: float = Field(default=1.0, env="AIC_RATE_LIMIT")
    aic_use_data_dump: bool = Field(default=False, env="AIC_USE_DATA_DUMP")
    aic_data_dump_path: str = Field(
        default="artic-api-data/AIC_json/artworks", env="AIC_DATA_DUMP_PATH"
    )

    met_api_base_url: str = Field(
        default="https://collectionapi.metmuseum.org/public/collection/v1",
        env="MET_API_BASE_URL",
    )
    met_user_agent: str = Field(
        default="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        env="MET_USER_AGENT"
    )
    met_rate_limit: float = Field(default=2.0, env="MET_RATE_LIMIT")

    cma_api_base_url: str = Field(
        default="https://openaccess-api.clevelandart.org/api",
        env="CLEVELAND_API_BASE_URL",
    )
    cma_user_agent: str = Field(
        default="Cleveland-ArtDownloadBot/1.0", env="CLEVELAND_USER_AGENT"
    )
    cma_rate_limit: float = Field(default=80.0, env="CLEVELAND_RATE_LIMIT")
    cma_use_data_dump: bool = Field(default=False, env="CMA_USE_DATA_DUMP")
    cma_data_dump_path: str = Field(default="CMA_data.json", env="CMA_DATA_DUMP_PATH")

    mia_repo_url: str = Field(
        default="https://github.com/artsmia/collection.git",
        env="MIA_REPO_URL"
    )
    mia_repo_path: str = Field(
        default="mia/collection",
        env="MIA_REPO_PATH"
    )
    mia_user_agent: str = Field(
        default="MIA-ArtDownloadBot/1.0",
        env="MIA_USER_AGENT"
    )

    smk_api_base_url: str = Field(
        default="https://api.smk.dk/api/v1",
        env="SMK_API_BASE_URL",
    )
    smk_user_agent: str = Field(default="SMK-ArtDownloadBot/1.0", env="SMK_USER_AGENT")
    smk_rate_limit: float = Field(default=1.0, env="SMK_RATE_LIMIT")

    nga_user_agent: str = Field(default="NGA-ArtDownloadBot/1.0", env="NGA_USER_AGENT")
    nga_rate_limit: float = Field(default=5.0, env="NGA_RATE_LIMIT")

    wellcome_user_agent: str = Field(default="Wellcome-ArtDownloadBot/1.0", env="WELLCOME_USER_AGENT")
    wellcome_rate_limit: float = Field(default=1.0, env="WELLCOME_RATE_LIMIT")

    loc_user_agent: str = Field(default="LOC-ArtDownloadBot/1.0", env="LOC_USER_AGENT")
    # LOC's robots.txt declares "Crawl-Delay: 5"; going faster than that gets
    # the client Cloudflare-challenged (429 on every request) rather than
    # rate-limited gracefully.
    loc_rate_limit: float = Field(default=5.0, env="LOC_RATE_LIMIT")

    rijks_api_key: Optional[str] = Field(default=None, env="RIJKS_API_KEY")
    rijks_user_agent: str = Field(default="Rijks-ArtDownloadBot/1.0", env="RIJKS_USER_AGENT")
    rijks_rate_limit: float = Field(default=1.0, env="RIJKS_RATE_LIMIT")

    tepapa_api_key: Optional[str] = Field(default=None, env="TEPAPA_API_KEY")
    tepapa_user_agent: str = Field(default="TePapa-ArtDownloadBot/1.0", env="TEPAPA_USER_AGENT")
    tepapa_rate_limit: float = Field(default=0.2, env="TEPAPA_RATE_LIMIT")

    belvedere_user_agent: str = Field(default="Belvedere-ArtDownloadBot/1.0", env="BELVEDERE_USER_AGENT")
    # robots.txt on sammlung.belvedere.at publishes Crawl-delay: 30 — respected here.
    belvedere_rate_limit: float = Field(default=30.0, env="BELVEDERE_RATE_LIMIT")

    lacma_api_base_url: str = Field(
        default="https://collections.lacma.org/api/search",
        env="LACMA_API_BASE_URL",
    )
    lacma_user_agent: str = Field(default="LACMA-ArtDownloadBot/1.0", env="LACMA_USER_AGENT")
    # No documented rate limit — self-throttled conservatively (see docs/lacma.md §9).
    lacma_rate_limit: float = Field(default=1.0, env="LACMA_RATE_LIMIT")

    philamuseum_user_agent: str = Field(
        default="PhilaMuseum-ArtDownloadBot/1.0", env="PHILAMUSEUM_USER_AGENT"
    )
    # No documented rate limit — self-throttled to a few req/s (docs/philamuseum.md §9).
    philamuseum_rate_limit: float = Field(default=0.3, env="PHILAMUSEUM_RATE_LIMIT")

    harvard_api_base_url: str = Field(
        default="https://api.harvardartmuseums.org",
        env="HARVARD_API_BASE_URL",
    )
    harvard_api_key: Optional[str] = Field(default=None, env="HARVARD_API_KEY")
    harvard_user_agent: str = Field(default="Harvard-ArtDownloadBot/1.0", env="HARVARD_USER_AGENT")
    # Courtesy guideline is ~2500 calls/day (86400s / 2500 ≈ 34.6s/call); see docs/harvard.md §9.
    harvard_rate_limit: float = Field(default=35.0, env="HARVARD_RATE_LIMIT")

    getty_api_base_url: str = Field(
        default="https://data.getty.edu/museum/collection",
        env="GETTY_API_BASE_URL",
    )
    getty_user_agent: str = Field(default="Getty-ArtDownloadBot/1.0", env="GETTY_USER_AGENT")
    # No documented rate limit — self-throttled conservatively (see docs/getty.md §9).
    getty_rate_limit: float = Field(default=1.0, env="GETTY_RATE_LIMIT")

    kunstmuseumbasel_user_agent: str = Field(
        default="KunstmuseumBasel-ArtDownloadBot/1.0", env="KUNSTMUSEUMBASEL_USER_AGENT"
    )
    # No documented rate limit or robots.txt Crawl-delay (docs/kunstmuseumbasel.md
    # §9). Every swept ID pays this delay, 404 gaps included, so a large value
    # makes the sweep take months and trips the loop's stall detector.
    kunstmuseumbasel_rate_limit: float = Field(default=1.5, env="KUNSTMUSEUMBASEL_RATE_LIMIT")
    # Upper bound for the sequential numeric-ID sweep (see docs/kunstmuseumbasel.md
    # §3) — not a real collection total, just a fixed, raiseable cap on how far a
    # discovery run walks. Comfortably above the highest observed real ID (85838).
    kunstmuseumbasel_max_sweep_id: int = Field(
        default=95000, env="KUNSTMUSEUMBASEL_MAX_SWEEP_ID"
    )

    walters_user_agent: str = Field(default="Walters-ArtDownloadBot/1.0", env="WALTERS_USER_AGENT")
    # No documented rate limit (see docs/walters.md §9) — self-throttled
    # conservatively at ~1 req/sec, same default as other museums with no
    # published limit.
    walters_rate_limit: float = Field(default=1.0, env="WALTERS_RATE_LIMIT")

    whitney_api_base_url: str = Field(
        default="https://whitney.org/api/artworks",
        env="WHITNEY_API_BASE_URL",
    )
    whitney_user_agent: str = Field(default="Whitney-ArtDownloadBot/1.0", env="WHITNEY_USER_AGENT")
    # No documented rate limit — self-throttled conservatively (see docs/whitney.md §9).
    whitney_rate_limit: float = Field(default=1.0, env="WHITNEY_RATE_LIMIT")

    museum_queries: MuseumQuerySettings = Field(
        default_factory=MuseumQuerySettings,
        description="Museum-specific query parameters",
    )

    def get_museum_info(self, museum_id: str) -> MuseumInfo:
        """Get MuseumInfo for a specific museum"""
        if museum_id not in self.museums:
            raise ValueError(f"Unknown museum ID: {museum_id}")

        config = self.museums[museum_id]
        return config.to_museum_info()

    @property
    def museums(self) -> Dict[str, MuseumConfig]:
        """Create museum configurations using the settings."""
        # Use shared museum metadata for names and base configuration
        return {
            "aic": MuseumConfig(
                api_base_url=self.aic_api_base_url,
                user_agent=self.aic_user_agent,
                rate_limit=self.aic_rate_limit,
                contact_email=self.default_contact_email,
                code="aic",
                name=SHARED_MUSEUMS["aic"].name,
                use_data_dump=self.aic_use_data_dump,
                data_dump_path=self.data_dir / self.aic_data_dump_path,
            ),
            "met": MuseumConfig(
                api_base_url=self.met_api_base_url,
                user_agent=self.met_user_agent,
                rate_limit=self.met_rate_limit,
                contact_email=self.default_contact_email,
                code="met",
                name=SHARED_MUSEUMS["met"].name,
            ),
            "cma": MuseumConfig(
                api_base_url=self.cma_api_base_url,
                user_agent=self.cma_user_agent,
                rate_limit=self.cma_rate_limit,
                contact_email=self.default_contact_email,
                code="cma",
                name=SHARED_MUSEUMS["cma"].name,
                use_data_dump=self.cma_use_data_dump,
                data_dump_path=self.data_dir / self.cma_data_dump_path,
            ),
            "mia": MuseumConfig(
                api_base_url="http://api.artsmia.org",  # For image URLs
                user_agent=self.mia_user_agent,
                rate_limit=0,  # No rate limit (local git repo)
                contact_email=self.default_contact_email,
                code="mia",
                name=SHARED_MUSEUMS["mia"].name,
                use_data_dump=True,  # Always use git repo
                data_dump_path=self.data_dir / self.mia_repo_path,
            ),
            "smk": MuseumConfig(
                api_base_url=self.smk_api_base_url,
                user_agent=self.smk_user_agent,
                rate_limit=self.smk_rate_limit,
                contact_email=self.default_contact_email,
                code="smk",
                name=SHARED_MUSEUMS["smk"].name,
            ),
            "nga": MuseumConfig(
                api_base_url="https://api.nga.gov/iiif",
                user_agent=self.nga_user_agent,
                rate_limit=self.nga_rate_limit,
                contact_email=self.default_contact_email,
                code="nga",
                name=SHARED_MUSEUMS["nga"].name,
                use_data_dump=True,
                data_dump_path=self.data_dir / "nga" / "csvs",
            ),
            "wellcome": MuseumConfig(
                api_base_url="https://api.wellcomecollection.org/catalogue/v2",
                user_agent=self.wellcome_user_agent,
                rate_limit=self.wellcome_rate_limit,
                contact_email=self.default_contact_email,
                code="wellcome",
                name=SHARED_MUSEUMS["wellcome"].name,
            ),
            "loc": MuseumConfig(
                api_base_url="https://www.loc.gov/pictures",
                user_agent=self.loc_user_agent,
                rate_limit=self.loc_rate_limit,
                contact_email=self.default_contact_email,
                code="loc",
                name=SHARED_MUSEUMS["loc"].name,
            ),
            "rijks": MuseumConfig(
                api_base_url="https://data.rijksmuseum.nl/oai",
                user_agent=self.rijks_user_agent,
                rate_limit=self.rijks_rate_limit,
                contact_email=self.default_contact_email,
                code="rijks",
                name=SHARED_MUSEUMS["rijks"].name,
                # api_key intentionally omitted — OAI-PMH requires no authentication
            ),
            "tepapa": MuseumConfig(
                api_base_url="https://data.tepapa.govt.nz/collection",
                user_agent=self.tepapa_user_agent,
                rate_limit=self.tepapa_rate_limit,
                contact_email=self.default_contact_email,
                code="tepapa",
                name=SHARED_MUSEUMS["tepapa"].name,
                api_key=self.tepapa_api_key,
            ),
            "belvedere": MuseumConfig(
                api_base_url="https://sammlung.belvedere.at",
                user_agent=self.belvedere_user_agent,
                rate_limit=self.belvedere_rate_limit,
                contact_email=self.default_contact_email,
                code="belvedere",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="Belvedere",
                # api_key intentionally omitted — no authentication required
            ),
            "lacma": MuseumConfig(
                api_base_url=self.lacma_api_base_url,
                user_agent=self.lacma_user_agent,
                rate_limit=self.lacma_rate_limit,
                contact_email=self.default_contact_email,
                code="lacma",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="Los Angeles County Museum of Art (LACMA)",
                # api_key intentionally omitted — no authentication required
            ),
            "philamuseum": MuseumConfig(
                api_base_url="https://www.philamuseum.org",
                user_agent=self.philamuseum_user_agent,
                rate_limit=self.philamuseum_rate_limit,
                contact_email=self.default_contact_email,
                code="philamuseum",
                name="Philadelphia Museum of Art",
                # api_key intentionally omitted — no authentication required
            ),
            "harvard": MuseumConfig(
                api_base_url=self.harvard_api_base_url,
                user_agent=self.harvard_user_agent,
                rate_limit=self.harvard_rate_limit,
                contact_email=self.default_contact_email,
                code="harvard",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="Harvard Art Museums",
                api_key=self.harvard_api_key,
            ),
            "getty": MuseumConfig(
                api_base_url=self.getty_api_base_url,
                user_agent=self.getty_user_agent,
                rate_limit=self.getty_rate_limit,
                contact_email=self.default_contact_email,
                code="getty",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="J. Paul Getty Museum",
                # api_key intentionally omitted — no authentication required
            ),
            "kunstmuseumbasel": MuseumConfig(
                api_base_url="https://sammlung.kunstmuseumbasel.ch",
                user_agent=self.kunstmuseumbasel_user_agent,
                rate_limit=self.kunstmuseumbasel_rate_limit,
                contact_email=self.default_contact_email,
                code="kunstmuseumbasel",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="Kunstmuseum Basel",
                # api_key intentionally omitted — no authentication required
            ),
            "walters": MuseumConfig(
                api_base_url=(
                    "https://raw.githubusercontent.com/WaltersArtMuseum/"
                    "api-thewalters-org/main"
                ),
                user_agent=self.walters_user_agent,
                rate_limit=self.walters_rate_limit,
                contact_email=self.default_contact_email,
                code="walters",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="The Walters Art Museum",
                use_data_dump=True,
                data_dump_path=self.data_dir / "walters" / "csvs",
                # api_key intentionally omitted — no authentication required (§7)
            ),
            "whitney": MuseumConfig(
                api_base_url=self.whitney_api_base_url,
                user_agent=self.whitney_user_agent,
                rate_limit=self.whitney_rate_limit,
                contact_email=self.default_contact_email,
                code="whitney",
                # Not in artserve_shared.museums (sibling package unresolved in this
                # checkout) — passed directly since MuseumConfig allows extra kwargs.
                name="Whitney Museum of American Art",
                # api_key intentionally omitted — no authentication required
            ),
        }

    # File System Configuration
    project_root: Optional[Path] = None
    data_dir: Optional[Path] = None
    cache_dir: Optional[Path] = None
    images_dir: Optional[Path] = None
    logs_dir: Optional[Path] = None
    cache_file: Optional[Path] = None
    database_path: Optional[Path] = None

    # Museum-specific directories
    museum_dirs: Dict[str, Path] = Field(default_factory=dict)

    # Jev display-suitability scoring (judges each new artwork from its metadata at ingest).
    # Scoring is skipped when typesafe_api_key is unset; failures never block ingest.
    typesafe_api_key: Optional[str] = Field(default=None, env="TYPESAFE_API_KEY")
    jev_scoring_enabled: bool = Field(default=True, env="JEV_SCORING_ENABLED")
    jev_model: str = Field(default="jev-latest", env="JEV_MODEL")
    jev_concurrency: int = Field(default=25, env="JEV_CONCURRENCY")

    # Download Configuration
    batch_size: int = Field(default=100, env="BATCH_SIZE")
    rate_limit_delay: float = Field(default=1.0, env="RATE_LIMIT_DELAY")
    error_retry_delay: float = Field(default=5.0, env="ERROR_RETRY_DELAY")
    max_retries: int = Field(default=5, env="MAX_RETRIES")
    max_downloads: Optional[int] = None
    max_storage_gb: Optional[float] = None
    download_images: bool = Field(
        default=False,
        env="DOWNLOAD_IMAGES",
        description="Whether to download images (False = metadata only)",
    )

    def initialize_paths(self, project_root: Path) -> None:
        """Initialize path configurations based on project root."""
        self.project_root = project_root
        self.data_dir = project_root / "data"

        # Setup shared directories
        self.cache_dir = self.data_dir / "cache"
        self.logs_dir = self.data_dir / "logs"

        # Setup database
        self.database_path = self.data_dir / "artwork.db"

        # Museum specific directories
        self.museum_dirs = {
            "aic": self.data_dir / "aic",
            "met": self.data_dir / "met",
            "cma": self.data_dir / "cma",
            "mia": self.data_dir / "mia",
            "smk": self.data_dir / "smk",
            "nga": self.data_dir / "nga",
            "wellcome": self.data_dir / "wellcome",
            "loc": self.data_dir / "loc",
            "rijks": self.data_dir / "rijks",
            "tepapa": self.data_dir / "tepapa",
            "belvedere": self.data_dir / "belvedere",
            "lacma": self.data_dir / "lacma",
            "philamuseum": self.data_dir / "philamuseum",
            "harvard": self.data_dir / "harvard",
            "getty": self.data_dir / "getty",
            "kunstmuseumbasel": self.data_dir / "kunstmuseumbasel",
            "walters": self.data_dir / "walters",
            "whitney": self.data_dir / "whitney",
        }

        for museum, base_dir in self.museum_dirs.items():
            (base_dir / "images").mkdir(parents=True, exist_ok=True)
            (base_dir / "cache").mkdir(parents=True, exist_ok=True)

        # Ensure all directories exist
        self._ensure_directories()

    def get_museum_paths(self, museum_id: str) -> Dict[str, Path]:
        """Get paths for a specific museum"""
        if museum_id not in self.museum_dirs:
            raise ValueError(f"Unknown museum ID: {museum_id}")

        base_dir = self.museum_dirs[museum_id]
        museum_cache = base_dir / "cache"

        return {
            "base": base_dir,
            "images": base_dir / "images",
            "cache": museum_cache,
            "processed_ids": museum_cache / "processed_ids.json",
        }

    def _ensure_directories(self) -> None:
        """Create necessary directories if they don't exist."""
        directories = [
            self.data_dir,
            self.cache_dir,
            self.logs_dir,
            *self.museum_dirs.values(),
        ]

        for directory in directories:
            if directory:  # Check if not None before creating
                directory.mkdir(parents=True, exist_ok=True)

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "allow"


# Create global settings instance
settings = Settings()
