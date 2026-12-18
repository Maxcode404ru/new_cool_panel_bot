from app.models import User
from app.services.user_service import apply_telegram_profile_fields


def test_applies_changed_fields_and_reports_changed():
    user = User(telegram_id=1, username="old", first_name="Old", last_name="Name")
    changed = apply_telegram_profile_fields(user, username="new", first_name="New", last_name="Name2")
    assert changed is True
    assert (user.username, user.first_name, user.last_name) == ("new", "New", "Name2")


def test_no_op_when_nothing_actually_changed():
    user = User(telegram_id=1, username="same", first_name="Same", last_name="Same")
    changed = apply_telegram_profile_fields(user, username="same", first_name="Same", last_name="Same")
    assert changed is False


def test_never_clears_a_field_to_none():
    user = User(telegram_id=1, username="u", first_name="F", last_name="L")
    changed = apply_telegram_profile_fields(user, username=None, first_name=None, last_name=None)
    assert changed is False
    assert (user.username, user.first_name, user.last_name) == ("u", "F", "L")


def test_photo_url_updates_when_provided_by_the_flow():
    user = User(telegram_id=1)
    changed = apply_telegram_profile_fields(
        user, username=None, first_name=None, last_name=None, photo_url="https://t.me/i/userpic/a.jpg"
    )
    assert changed is True
    assert user.photo_url == "https://t.me/i/userpic/a.jpg"


def test_photo_url_clears_when_flow_reports_no_photo():
    user = User(telegram_id=1, photo_url="https://t.me/i/userpic/a.jpg")
    changed = apply_telegram_profile_fields(
        user, username=None, first_name=None, last_name=None, photo_url=None
    )
    assert changed is True
    assert user.photo_url is None


def test_photo_url_stays_untouched_when_flow_has_no_photo_data():
    user = User(telegram_id=1, photo_url="https://t.me/i/userpic/a.jpg")
    changed = apply_telegram_profile_fields(user, username="u2", first_name="F", last_name="L")
    assert changed is True
    assert user.photo_url == "https://t.me/i/userpic/a.jpg"


def test_oversize_or_non_string_photo_url_is_stored_as_null():
    user = User(telegram_id=1, photo_url="https://t.me/i/userpic/a.jpg")
    oversize = apply_telegram_profile_fields(
        user, username=None, first_name=None, last_name=None, photo_url="https://t.me/i/userpic/" + "a" * 512
    )
    assert oversize is True
    assert user.photo_url is None


async def test_existing_linked_user_gets_fresh_name_on_repeat_oidc_login(db, make_user, monkeypatch):
    from app.api.v1.auth import _handle_telegram_login
    from app.services import user_service

    user = await make_user(telegram_id=910000020, username="oldname", first_name="Old", last_name="Name")
    await user_service.link_external_login(db, user, "telegram", "oidc-subject-1")

    claims = {
        "sub": "oidc-subject-1",
        "id": 910000020,
        "preferred_username": "newname",
        "given_name": "New",
        "family_name": "Name",
    }
    session = await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)

    assert session.username == "newname"
    assert session.first_name == "New"


async def test_oidc_login_updates_picture_claim_and_clears_removed_photo(db, make_user):
    from app.api.v1.auth import _handle_telegram_login
    from app.services import user_service

    user = await make_user(telegram_id=910000021)
    await user_service.link_external_login(db, user, "telegram", "oidc-subject-photo")

    claims = {
        "sub": "oidc-subject-photo",
        "id": 910000021,
        "given_name": "Photo",
        "picture": "https://t.me/i/userpic/first.jpg",
    }
    await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)
    assert user.photo_url == "https://t.me/i/userpic/first.jpg"

    claims.pop("picture")
    await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)
    assert user.photo_url is None


async def test_oidc_login_creates_account_with_picture_claim(db):
    from app.api.v1.auth import _handle_telegram_login

    claims = {
        "sub": "oidc-subject-new-photo",
        "id": 910000022,
        "given_name": "New",
        "picture": "https://t.me/i/userpic/new.jpg",
    }
    session = await _handle_telegram_login(db, claims, trust_device=False, terms_accepted=True)

    user = await db.get(User, session.user_id)
    assert user is not None
    assert user.photo_url == "https://t.me/i/userpic/new.jpg"


async def test_mini_app_auth_updates_photo_url_and_me_response(
    db, client, make_user, cabinet_auth, monkeypatch
):
    user = await make_user(telegram_id=910000023, photo_url="https://t.me/i/userpic/old.jpg")

    monkeypatch.setattr(
        "app.services.telegram_webapp.validate_init_data",
        lambda value: {"id": 910000023, "photo_url": "https://t.me/i/userpic/mini.jpg"},
    )
    response = await client.post(
        "/api/auth/telegram/webapp", json={"init_data": "signed", "terms_accepted": True}
    )
    assert response.status_code == 200
    assert user.photo_url == "https://t.me/i/userpic/mini.jpg"

    profile = await client.get("/api/me", headers=cabinet_auth(user))
    assert profile.status_code == 200
    assert profile.json()["photo_url"] == "https://t.me/i/userpic/mini.jpg"

    monkeypatch.setattr(
        "app.services.telegram_webapp.validate_init_data",
        lambda value: {"id": 910000023},
    )
    response = await client.post(
        "/api/auth/telegram/webapp", json={"init_data": "signed", "terms_accepted": True}
    )
    assert response.status_code == 200
    assert user.photo_url is None

    profile = await client.get("/api/me", headers=cabinet_auth(user))
    assert profile.status_code == 200
    assert profile.json()["photo_url"] is None


async def test_flows_without_photo_data_keep_stored_photo(db, make_user):
    from app.schemas.user import UserCreate
    from app.services import user_service

    user = await make_user(telegram_id=910000024, photo_url="https://t.me/i/userpic/keep.jpg")

    same, created = await user_service.get_or_create_user(db, UserCreate(telegram_id=910000024))
    assert created is False
    assert same.id == user.id
    assert same.photo_url == "https://t.me/i/userpic/keep.jpg"
