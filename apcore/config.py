import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = (p.strip() for p in line.split("=", 1))
            os.environ.setdefault(key, value)


@lru_cache
def get_config() -> dict:
    _load_dotenv()
    path = Path(os.getenv("AP_CONFIG", ROOT / "config.yaml"))
    cfg = yaml.safe_load(path.read_text())
    if os.getenv("AP_DB_URL"):
        cfg["store"]["url"] = os.environ["AP_DB_URL"]
    rules_blob = json.dumps(cfg["rules"], sort_keys=True).encode()
    cfg["config_version"] = f"rules v{cfg['rules_version']} · {hashlib.sha256(rules_blob).hexdigest()[:8]}"
    return cfg


def path_from_root(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else ROOT / path
