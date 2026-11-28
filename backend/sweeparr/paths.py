import os
from pathlib import Path

DEFAULT_CONFIG_DIR = "./config"


def config_dir() -> Path:
    """Return the config directory from SWEEPARR_CONFIG_DIR, creating it if missing."""
    path = Path(os.environ.get("SWEEPARR_CONFIG_DIR", DEFAULT_CONFIG_DIR))
    path.mkdir(parents=True, exist_ok=True)
    return path
