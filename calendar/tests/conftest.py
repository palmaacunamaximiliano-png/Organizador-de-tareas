import os

from cryptography.fernet import Fernet

os.environ.update(
    SESSION_SECRET="test-session-secret",
    TOKEN_KEY=Fernet.generate_key().decode(),
    INVITE_CODE="let-me-in",
    BASE_URL="http://testserver",
    DEMO_MODE="0",
    GOOGLE_CLIENT_ID="google-id",
    GOOGLE_CLIENT_SECRET="google-secret",
    MICROSOFT_CLIENT_ID="microsoft-id",
    MICROSOFT_CLIENT_SECRET="microsoft-secret",
    DEFAULT_TIMEZONE="UTC",
    GROUP_B_API_KEY="",
    # Set TEST_DATABASE_URL to run the same tests on an empty Postgres database.
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", ""),
)
