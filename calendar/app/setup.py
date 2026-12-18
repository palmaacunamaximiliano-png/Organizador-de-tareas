"""Create a .env file with fresh random secrets: python -m app.setup"""

import secrets
from pathlib import Path

from cryptography.fernet import Fernet


def main() -> None:
    env = Path(".env")
    if env.exists():
        raise SystemExit(".env already exists. Nothing was changed.")
    text = Path(".env.example").read_text()
    text = text.replace("SESSION_SECRET=", f"SESSION_SECRET={secrets.token_urlsafe(48)}")
    text = text.replace("TOKEN_KEY=", f"TOKEN_KEY={Fernet.generate_key().decode()}")
    text = text.replace("INVITE_CODE=", f"INVITE_CODE={secrets.token_urlsafe(16)}")
    env.write_text(text)
    env.chmod(0o600)
    print("Created .env. Open it to see your invite code.")


if __name__ == "__main__":
    main()
