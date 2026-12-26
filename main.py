import sys
import logging
import argparse
from pathlib import Path
from typing import Dict, Any, List, Optional
import concurrent.futures

from src.config import settings
from src.download import ArtworkDownloader, BaseProgressTracker, ImageProcessor
from src.museums.aic import AICClient, AICImageProcessor, AICProgressTracker
from src.museums.met import MetClient, MetImageProcessor, MetProgressTracker
from src.museums.cma import CMAClient, CMAImageProcessor, CMAProgressTracker
from src.museums.mia import MIAClient, MIAImageProcessor, MIAProgressTracker
from src.museums.smk import SMKClient, SMKImageProcessor, SMKProgressTracker
from src.museums.nga import NGAClient, NGAImageProcessor, NGAProgressTracker
from src.museums.wellcome import WellcomeClient, WellcomeImageProcessor, WellcomeProgressTracker
from src.museums.loc import LOCClient, LOCImageProcessor, LOCProgressTracker
from src.museums.rijks import RijksClient, RijksImageProcessor, RijksProgressTracker
from src.museums.tepapa import TePapaClient, TePapaImageProcessor, TePapaProgressTracker
from src.museums.belvedere import BelvedereClient, BelvedereImageProcessor, BelvedereProgressTracker
from src.museums.lacma import LACMAClient, LACMAImageProcessor, LACMAProgressTracker
from src.museums.philamuseum import PHILAMUSEUMClient, PHILAMUSEUMImageProcessor, PHILAMUSEUMProgressTracker
from src.museums.harvard import HARVARDClient, HARVARDImageProcessor, HARVARDProgressTracker
from src.museums.getty import GETTYClient, GETTYImageProcessor, GETTYProgressTracker
from src.museums.kunstmuseumbasel import (
    KunstmuseumBaselClient,
    KunstmuseumBaselImageProcessor,
    KunstmuseumBaselProgressTracker,
)
from src.museums.walters import WALTERSClient, WALTERSImageProcessor, WALTERSProgressTracker
from src.museums.whitney import WHITNEYClient, WHITNEYImageProcessor, WHITNEYProgressTracker
from src.museums.schemas import MuseumInfo, ArtworkMetadata
from src.utils import setup_logging


def download_museum_collection_wrapper(args: tuple) -> None:
    """Wrapper function to unpack arguments for concurrent execution"""
    museum_id, settings, limit = args
    try:
        download_museum_collection(museum_id=museum_id, limit=limit)
    except Exception as e:
        logger = setup_logging(settings.logs_dir, settings.log_level, museum_id)
        logger.error(f"Error downloading from {museum_id}: {e}")
        raise


def run_parallel_downloads(museum_ids: List[str], max_workers: int = 3, limit: Optional[int] = None) -> List[str]:
    """Run multiple museum downloaders in parallel.

    Returns a list of museum IDs that failed (empty = all succeeded).
    """

    # Create args for each download task
    download_args = [(museum_id, settings, limit) for museum_id in museum_ids]
    failed: List[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_museum = {
            executor.submit(download_museum_collection_wrapper, args): args[0]
            for args in download_args
        }

        for future in concurrent.futures.as_completed(future_to_museum):
            museum_id = future_to_museum[future]
            try:
                future.result()
                logger = setup_logging(settings.logs_dir, settings.log_level, museum_id)
                logger.info(f"Successfully completed download for {museum_id}")
            except Exception as e:
                logger = setup_logging(settings.logs_dir, settings.log_level, museum_id)
                logger.error(f"Download failed for {museum_id}: {e}")
                failed.append(museum_id)

    return failed


def create_museum_info(museum_id: str, config: Dict[str, Any]) -> MuseumInfo:
    """Create MuseumInfo instance based on museum configuration"""
    museum_names = {
        "aic": "Art Institute of Chicago",
        "met": "Metropolitan Museum of Art",
        "cma": "Cleveland Museum of Art",
        "mia": "Minneapolis Institute of Art",
        "smk": "Statens Museum for Kunst",
        "nga": "National Gallery of Art",
        "wellcome": "Wellcome Collection",
        "loc": "Library of Congress",
        "rijks": "Rijksmuseum",
        "tepapa": "Te Papa Tongarewa",
        "belvedere": "Belvedere, Vienna",
        "lacma": "Los Angeles County Museum of Art (LACMA)",
        "philamuseum": "Philadelphia Museum of Art",
        "harvard": "Harvard Art Museums",
        "getty": "J. Paul Getty Museum",
        "kunstmuseumbasel": "Kunstmuseum Basel",
        "walters": "The Walters Art Museum",
        "whitney": "Whitney Museum of American Art",
    }

    return MuseumInfo(
        name=museum_names.get(museum_id, "Unknown Museum"),
        base_url=config.api_base_url,
        code=museum_id,
        user_agent=config.user_agent,
        rate_limit=config.rate_limit,
        api_version=config.api_version,
        requires_api_key=False,  # No museums require API key
    )


def get_museum_config(museum_id: str) -> Dict[str, Any]:
    """Get museum specific configuration and params"""
    if museum_id not in settings.museums:
        raise ValueError(f"Unknown museum ID: {museum_id}")

    museum_config = settings.museums[museum_id]
    museum_info = create_museum_info(museum_id, museum_config)
    museum_paths = settings.get_museum_paths(museum_id)

    # Basic config common to all museums
    cache_file = museum_paths["cache"] / f"{museum_id}_cache.sqlite"
    query_params = {
        "aic": settings.museum_queries.get_aic_params(),
        "met": settings.museum_queries.get_met_params(),
        "cma": settings.museum_queries.get_cma_params(),
        "mia": {},  # MIA doesn't use query params (git repo)
        "smk": {},  # Filters are hardcoded in the search URL
        "nga": {},
        "wellcome": {},
        "loc": {},
        "rijks": {},
        "tepapa": {},
        "belvedere": {},
        "lacma": {},
        "philamuseum": {},
        "harvard": settings.museum_queries.get_harvard_params(),
        "getty": {},
        "kunstmuseumbasel": {},
        "walters": {},
        "whitney": {},
    }.get(museum_id, {})

    # Handle data dump configuration
    data_dump_path = None
    if museum_config.use_data_dump:
        # Set museum-specific data dump paths
        if museum_id == "aic":
            data_dump_path = (
                settings.data_dir / "artic-api-data" / "AIC_json" / "artworks"
            )
        elif museum_id == "nga":
            data_dump_path = settings.data_dir / "nga" / "csvs"
        else:
            data_dump_path = museum_config.data_dump_path

        # Log data dump configuration
        logging.debug(f"{museum_id.upper()} data dump config:")
        logging.debug(f"  - use_data_dump: {museum_config.use_data_dump}")
        logging.debug(f"  - data_dump_path: {data_dump_path}")

        # Verify data dump exists
        if data_dump_path and not data_dump_path.exists():
            logging.warning(
                f"Data dump not found at {data_dump_path}, falling back to API"
            )
            data_dump_path = None

    # Base configuration common to all museums
    base_config = {
        "museum_info": museum_info,
        "params": query_params,
        "cache_file": cache_file,
    }

    # Museum-specific configurations
    configs = {
        "aic": {
            **base_config,
            "client_class": AICClient,
            "processor_class": AICImageProcessor,
            "tracker_class": AICProgressTracker,
            "data_dump_path": data_dump_path,
        },
        "met": {
            **base_config,
            "client_class": MetClient,
            "processor_class": MetImageProcessor,
            "tracker_class": MetProgressTracker,
        },
        "cma": {
            **base_config,
            "client_class": CMAClient,
            "processor_class": CMAImageProcessor,
            "tracker_class": CMAProgressTracker,
            "data_dump_path": data_dump_path,
        },
        "mia": {
            **base_config,
            "client_class": MIAClient,
            "processor_class": MIAImageProcessor,
            "tracker_class": MIAProgressTracker,
            "repo_path": data_dump_path,  # Git repo path
            "repo_url": settings.mia_repo_url,
        },
        "smk": {
            **base_config,
            "client_class": SMKClient,
            "processor_class": SMKImageProcessor,
            "tracker_class": SMKProgressTracker,
        },
        "nga": {
            **base_config,
            "client_class": NGAClient,
            "processor_class": NGAImageProcessor,
            "tracker_class": NGAProgressTracker,
            "data_dump_path": data_dump_path,
        },
        "wellcome": {
            **base_config,
            "client_class": WellcomeClient,
            "processor_class": WellcomeImageProcessor,
            "tracker_class": WellcomeProgressTracker,
        },
        "loc": {
            **base_config,
            "client_class": LOCClient,
            "processor_class": LOCImageProcessor,
            "tracker_class": LOCProgressTracker,
            # LOC dropped the original-format:poster facet (see src/museums/loc.py
            # module docstring) — no format filter, crawls all digitized P&P items.
        },
        "rijks": {
            **base_config,
            "client_class": RijksClient,
            "processor_class": RijksImageProcessor,
            "tracker_class": RijksProgressTracker,
        },
        "tepapa": {
            **base_config,
            "client_class": TePapaClient,
            "processor_class": TePapaImageProcessor,
            "tracker_class": TePapaProgressTracker,
        },
        "belvedere": {
            **base_config,
            "client_class": BelvedereClient,
            "processor_class": BelvedereImageProcessor,
            "tracker_class": BelvedereProgressTracker,
        },
        "lacma": {
            **base_config,
            "client_class": LACMAClient,
            "processor_class": LACMAImageProcessor,
            "tracker_class": LACMAProgressTracker,
        },
        "philamuseum": {
            **base_config,
            "client_class": PHILAMUSEUMClient,
            "processor_class": PHILAMUSEUMImageProcessor,
            "tracker_class": PHILAMUSEUMProgressTracker,
        },
        "harvard": {
            **base_config,
            "client_class": HARVARDClient,
            "processor_class": HARVARDImageProcessor,
            "tracker_class": HARVARDProgressTracker,
        },
        "getty": {
            **base_config,
            "client_class": GETTYClient,
            "processor_class": GETTYImageProcessor,
            "tracker_class": GETTYProgressTracker,
        },
        "kunstmuseumbasel": {
            **base_config,
            "client_class": KunstmuseumBaselClient,
            "processor_class": KunstmuseumBaselImageProcessor,
            "tracker_class": KunstmuseumBaselProgressTracker,
        },
        "walters": {
            **base_config,
            "client_class": WALTERSClient,
            "processor_class": WALTERSImageProcessor,
            "tracker_class": WALTERSProgressTracker,
            "data_dump_path": data_dump_path,
        },
        "whitney": {
            **base_config,
            "client_class": WHITNEYClient,
            "processor_class": WHITNEYImageProcessor,
            "tracker_class": WHITNEYProgressTracker,
        },
    }

    if museum_id not in configs:
        raise ValueError(f"No configuration available for museum: {museum_id}")

    return configs[museum_id]


def download_museum_collection(museum_id: str, limit: Optional[int] = None) -> None:
    """Downloads art collection from a specific museum

    Args:
        museum_id: The museum identifier (e.g., 'aic', 'met', 'cma')
        limit: Optional limit on number of artworks to download
    """
    logger = setup_logging(settings.logs_dir, settings.log_level, museum_id)
    downloader = None

    try:
        museum_config = get_museum_config(museum_id)
        museum_paths = settings.get_museum_paths(museum_id)

        # Setup cache and progress tracking paths
        cache_dir = museum_paths["cache"]
        cache_file = cache_dir / f"{museum_id}_cache.sqlite"
        progress_file = cache_dir / "processed_ids.json"
        cache_dir.mkdir(parents=True, exist_ok=True)

        # Initialize progress tracker
        progress_tracker = museum_config["tracker_class"](progress_file=progress_file)

        # Initialize components with museum-specific settings
        # Build client init parameters
        client_params = {
            "museum_info": museum_config["museum_info"],
            "api_key": settings.museums[museum_id].api_key,
            "cache_file": cache_file,
            "progress_tracker": progress_tracker,
        }

        # Only add data_dump_path if the museum config has it
        # (Met doesn't use data dumps, but AIC and CMA do)
        if "data_dump_path" in museum_config and museum_config["data_dump_path"]:
            client_params["data_dump_path"] = museum_config["data_dump_path"]

        # MIA-specific parameters (git repo)
        if museum_id == "mia":
            client_params["repo_path"] = museum_config["repo_path"]
            client_params["repo_url"] = museum_config["repo_url"]

        if "format_filter" in museum_config:
            client_params["format_filter"] = museum_config["format_filter"]

        client = museum_config["client_class"](**client_params)

        image_processor = museum_config["processor_class"](
            output_dir=museum_paths["images"], museum_info=museum_config["museum_info"]
        )

        downloader = ArtworkDownloader(
            client=client,
            image_processor=image_processor,
            progress_tracker=progress_tracker,
            settings=settings,
        )

        logger = setup_logging(settings.logs_dir, settings.log_level, museum_id)
        logger.info(f"Starting download for {museum_id} museum")
        logger.info(f"Museum params: {museum_config['params']}")
        if limit:
            logger.info(f"Download limit: {limit} artworks")
        downloader.download_collection(museum_config["params"], limit=limit)

    except KeyboardInterrupt:
        logger.info(f"Download interrupted by user")
        if downloader:
            downloader._generate_summary_report()
            downloader._log_summary(downloader._generate_summary_report())

    except Exception as e:
        logger.error(f"Error during download: {e}")
        raise


def main():
    # Initialize settings
    project_root = Path(__file__).parent
    settings.initialize_paths(project_root)

    # Setup argument parser
    parser = argparse.ArgumentParser(
        description="Download artwork collections from museums"
    )
    parser.add_argument(
        "museums",
        nargs="*",
        choices=["aic", "met", "cma", "mia", "smk", "nga", "wellcome", "loc", "rijks", "tepapa", "belvedere", "lacma", "philamuseum", "harvard", "getty", "kunstmuseumbasel", "walters", "whitney"],
        help="Museum IDs to download. If not provided, downloads from all museums",
    )
    parser.add_argument(
        "--museum",
        "-m",
        dest="museum_flag",
        choices=["aic", "met", "cma", "mia", "smk", "nga", "wellcome", "loc", "rijks", "tepapa", "belvedere", "lacma", "philamuseum", "harvard", "getty", "kunstmuseumbasel", "walters", "whitney"],
        help="Single museum to download (alternative to positional argument)",
    )
    parser.add_argument(
        "--limit",
        "-l",
        type=int,
        help="Limit number of artworks to download per museum",
    )
    args = parser.parse_args()

    # Setup logging with configured level
    logger = setup_logging(settings.logs_dir, settings.log_level, None)

    # Determine which museums to process
    if args.museum_flag:
        museum_ids = [args.museum_flag]
    elif args.museums:
        museum_ids = args.museums
    else:
        museum_ids = list(settings.museums.keys())

    try:
        failed = run_parallel_downloads(museum_ids, limit=args.limit)
    except KeyboardInterrupt:
        logger.progress("Download process interrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error in download process: {e}")
        sys.exit(1)

    if failed:
        logger.error(f"Museums with errors: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
