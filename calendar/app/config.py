"""All settings come from environment variables or the .env file."""

import os
from pathlib import Path


def load_env_file(path: str = ".env") -> None:
    file = Path(path)
    if not file.exists():
        return
    for line in file.read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise RuntimeError(f"{name} is missing. Run `python -m app.setup` first.")
    return value


def find_base_url() -> str:
    if os.environ.get("BASE_URL"):
        return os.environ["BASE_URL"].rstrip("/")
    if os.environ.get("RENDER_EXTERNAL_URL"):
        return os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    if os.environ.get("CODESPACE_NAME"):
        domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
        return f"https://{os.environ['CODESPACE_NAME']}-8000.{domain}"
    return "http://localhost:8000"


load_env_file()
SESSION_SECRET = required("SESSION_SECRET")
# Render generates keys with + and /. The encryption library expects - and _ instead.
TOKEN_KEY = required("TOKEN_KEY").replace("+", "-").replace("/", "_")
INVITE_CODE = required("INVITE_CODE")
BASE_URL = find_base_url()
DEMO_MODE = os.environ.get("DEMO_MODE") == "1"
DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE") or "UTC"
# Secret that lets Group B read /availability from their server. Empty means off.
GROUP_B_API_KEY = os.environ.get("GROUP_B_API_KEY", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")  # Postgres. Empty means SQLite.
DATABASE = os.environ.get("DATABASE") or "calendar.db"
