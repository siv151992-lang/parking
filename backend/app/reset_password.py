"""Set a new password for an account from the server itself (e.g. a forgotten admin password).

    python -m app.reset_password            (the owner / first Super Admin)
    python -m app.reset_password <username>

Asks for the new password twice. The account is unlocked and switched on, and every device
signed in to it is signed out. Only someone with access to the server can run this.
"""
import argparse
import getpass
import sys

from sqlalchemy import func

from .database import SessionLocal
from .models import Role, User
from .security import hash_password, validate_password_strength
from .services.audit import audit
from .services.timeutil import utcnow


def reset(db, username: str | None, password: str) -> User:
    validate_password_strength(password)
    if username:
        user = db.query(User).filter(func.lower(User.username) == username.strip().lower()).first()
    else:
        user = db.query(User).filter(User.role == Role.SUPER_ADMIN).order_by(User.id).first()
    if user is None:
        raise LookupError(f"No account '{username}'" if username else "No Super Admin account")
    user.hashed_password = hash_password(password)
    user.failed_login_attempts, user.locked_until = 0, None
    user.is_active, user.must_change_password = True, False
    user.tokens_valid_after = utcnow()
    audit(db, None, "RESET_PASSWORD_ON_SERVER", "user", user.id, {"username": user.username})
    db.commit()
    return user


def main():
    ap = argparse.ArgumentParser(description="Set a new password for an account")
    ap.add_argument("username", nargs="?", help="default: the owner (first Super Admin)")
    args = ap.parse_args()
    pw = getpass.getpass("New password: ")
    if pw != getpass.getpass("Type it again: "):
        sys.exit("The two passwords are different. Nothing changed.")
    with SessionLocal() as db:
        try:
            user = reset(db, args.username, pw)
        except (ValueError, LookupError) as e:
            sys.exit(f"{e}. Nothing changed.")
    print(f"Done: the password of '{user.username}' is changed. Log in with it now.")


if __name__ == "__main__":
    main()
