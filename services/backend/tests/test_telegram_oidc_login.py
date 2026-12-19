import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.auth import _handle_telegram_login
from app.config import settings
from app.models import ExternalLogin
from app.services import user_service


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.v1.auth.send_to_user", _noop)


@pytest.mark.parametrize("id_claim", ["absent", "not-a-number", None])
async def test_login_without_numeric_id_never_matches_by_username(db, make_user, monkeypatch, id_claim):
    monkeypatch.setattr(settings, "owner_id", "910000777")
    await make_user(telegram_id=910000777, username="legacyname", first_name="Ivan", last_name="Petrov")
    claims = {"sub": "unlinked-subject", "preferred_username": "legacyname", "name": "Ivan Petrov"}
    if id_claim != "absent":
        claims["id"] = id_claim

    with pytest.raises(HTTPException) as exc:
        await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)

    assert exc.value.status_code == 403
    assert exc.value.detail.startswith("unknown_user:")
    assert await db.scalar(select(ExternalLogin).where(ExternalLogin.provider_subject == "unlinked-subject")) is None


async def test_linked_subject_still_signs_in_without_numeric_id(db, make_user):
    user = await make_user(telegram_id=910000778, username="linked", first_name="Anna")
    await user_service.link_external_login(db, user, "telegram", "linked-subject")

    session = await _handle_telegram_login(
        db, {"sub": "linked-subject", "name": "Anna"}, trust_device=False, terms_accepted=True
    )

    assert session.user_id == user.id


async def test_numeric_id_signs_in_its_own_account_not_the_username_owner(db, make_user):
    other = await make_user(telegram_id=910000779, username="taken", first_name="Ivan")
    claims = {"sub": "new-subject", "id": 910000999, "preferred_username": "taken", "name": "Ivan"}

    session = await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)

    assert session.user_id != other.id
    assert session.telegram_id == 910000999
