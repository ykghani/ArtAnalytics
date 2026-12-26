from src.config import settings
from src.database.migrate_to_postgres import ALL_MUSEUMS


def test_every_configured_museum_is_seeded():
    """A museum missing here has all its artworks skipped by the migration."""
    codes = [m["code"] for m in ALL_MUSEUMS]
    assert len(codes) == len(set(codes))
    assert set(settings.museums) <= set(codes)
