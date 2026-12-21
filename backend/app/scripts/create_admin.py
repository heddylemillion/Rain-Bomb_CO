"""Create or reset a local admin account from environment variables.

Use: docker compose exec backend python -m app.scripts.create_admin
Set ADMIN_EMAIL and ADMIN_PASSWORD in the environment; neither is logged.
"""

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import hash_password
from app.models import AdminUser


def main() -> int:
    settings = get_settings()
    email = getattr(settings, "admin_email", "")
    password = settings.admin_password.get_secret_value()
    if not email or not password:
        raise SystemExit("Set ADMIN_EMAIL and ADMIN_PASSWORD to create the admin account")
    if len(password) < 8:
        raise SystemExit("ADMIN_PASSWORD must be at least 8 characters")

    email = email.strip().lower()
    with get_sessionmaker()() as db:
        existing = db.query(AdminUser).filter_by(email=email).one_or_none()
        if existing is None:
            db.add(AdminUser(email=email, password_hash=hash_password(password), role="admin"))
        else:
            existing.password_hash = hash_password(password)
            existing.role = "admin"
        db.commit()
    print("Admin account created or updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
