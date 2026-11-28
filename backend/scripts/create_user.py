"""Create or reset a local account.

Development convenience only: the signup endpoint enforces a 12-character
minimum, and this script deliberately does not. It exists so a developer can
get a known login without weakening that rule for real users, and it refuses
to run outside a development environment for exactly that reason.

Usage:
    python scripts/create_user.py admin@marketpulse.pk 12345678
    python scripts/create_user.py admin@marketpulse.pk 12345678 "Admin User"
"""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

# Settings read `.env` relative to the working directory; the file lives at the
# repository root, so running this from backend/ needs the explicit path.
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
load_dotenv(BACKEND_DIR.parent / ".env")

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402

WEAK_PASSWORD_LENGTH = 12


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2

    email, password = argv[0], argv[1]
    full_name = argv[2] if len(argv) > 2 else None

    settings = get_settings()
    if settings.environment == "production":
        print("refusing to run against a production environment", file=sys.stderr)
        return 1

    if len(password) < WEAK_PASSWORD_LENGTH:
        print(
            f"warning: {len(password)}-character password is below the "
            f"{WEAK_PASSWORD_LENGTH}-character minimum the signup endpoint enforces.",
            file=sys.stderr,
        )

    session_factory = get_session_factory()
    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, password_hash=hash_password(password), full_name=full_name)
            session.add(user)
            action = "created"
        else:
            user.password_hash = hash_password(password)
            if full_name:
                user.full_name = full_name
            action = "password reset for"
        session.commit()
        # The password itself is never printed or logged.
        print(f"{action} {email}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
