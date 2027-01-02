import pytest

from app.models import User
from app.reset_password import reset

from .conftest import login


def test_reset_owner_password(client, db):
    u = db.query(User).filter(User.username == "admin").first()
    u.failed_login_attempts, u.is_active = 9, False
    db.commit()
    reset(db, None, "New-Owner-pw9")
    assert login(client, "admin", "New-Owner-pw9")
    with pytest.raises(ValueError):
        reset(db, None, "weak")
    with pytest.raises(LookupError):
        reset(db, "nobody", "Good-pass-123")
