import io
import socket

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import auth as auth_api
from app.config import settings
from app.models import ProjectBranding
from app.services import branding as branding_service, plan_icons, telegram_auth


def _image(format_name: str = "PNG", size: tuple[int, int] = (3, 2), color: str = "red") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, color).save(output, format=format_name)
    return output.getvalue()


def _woff2(payload: bytes = b"compressed-font-data") -> bytes:
    return b"wOF2" + payload


def _appearance_defaults() -> dict:
    return {
        "theme": "auto",
        "background": "off",
        "accent_color": "#7f1d1d",
        "accent_mid_color": "#670000",
        "accent_bright_color": "#dc2626",
        "font": "geist-sans",
    }


def _admin(monkeypatch, cabinet_auth, user):
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == user.telegram_id)
    return cabinet_auth(user)


async def test_branding_defaults_are_public_and_admin_safe(client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=950000001)
    headers = _admin(monkeypatch, cabinet_auth, admin)

    admin_response = await client.get("/api/admin/settings/branding", headers=headers)
    public_response = await client.get("/api/branding")

    assert admin_response.status_code == public_response.status_code == 200
    assert admin_response.json() == {
        "name": "Prisma VPN",
        "logo_source_url": None,
        "logo_revision": None,
        **_appearance_defaults(),
        "custom_font_revision": None,
        "custom_font_name": None,
        "support_url": None,
        "news_channel_url": None,
        "updated_at": None,
    }
    assert public_response.json() == {
        "name": "Prisma VPN",
        "logo_url": None,
        "logo_revision": None,
        "public_origin": settings.get_public_https_origin(),
        **_appearance_defaults(),
        "custom_font_url": None,
        "custom_font_revision": None,
        "support_url": None,
        "news_channel_url": None,
    }


def test_public_https_origin_selects_first_valid_https_origin(monkeypatch):
    monkeypatch.setattr(
        settings,
        "allowed_origins",
        ",".join(
            (
                "http://dev.example.com",
                "https://bad.example.com/path",
                "https://user:password@bad.example.com",
                "https://cabinet.example.com:8443/",
                "https://later.example.com",
            )
        ),
    )

    assert settings.get_public_https_origin() == "https://cabinet.example.com:8443"


@pytest.mark.parametrize(
    "origins",
    [
        "http://dev.example.com",
        "https://cabinet.example.com/path",
        "https://cabinet.example.com?next=/login",
        "https://cabinet.example.com/#login",
        "https://user:password@cabinet.example.com",
        "https://cabinet.example.com:bad",
        "https://cabinet.example.com:0",
    ],
)
def test_public_https_origin_is_null_without_a_valid_https_origin(monkeypatch, origins):
    monkeypatch.setattr(settings, "allowed_origins", origins)

    assert settings.get_public_https_origin() is None


async def test_public_branding_includes_the_configured_https_origin(client, monkeypatch):
    monkeypatch.setattr(
        settings,
        "allowed_origins",
        "http://dev.example.com,https://cabinet.example.com:8443/",
    )

    response = await client.get("/api/branding")

    assert response.status_code == 200
    assert response.json() == {
        "name": "Prisma VPN",
        "logo_url": None,
        "logo_revision": None,
        "public_origin": "https://cabinet.example.com:8443",
        **_appearance_defaults(),
        "custom_font_url": None,
        "custom_font_revision": None,
        "support_url": None,
        "news_channel_url": None,
    }


async def test_branding_url_upload_clear_and_revision_lifecycle(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=950000002)
    headers = _admin(monkeypatch, cabinet_auth, admin)
    url_image = _image(color="blue")
    url_calls = []

    async def _download(url):
        url_calls.append(url)
        return plan_icons.PlanIcon(url_image)

    monkeypatch.setattr("app.api.v1.admin_settings.plan_icons.download_brand_logo", _download)
    saved = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={"name": "  Studio & VPN  ", "logo_source_url": "https://images.example/brand.png"},
    )

    assert saved.status_code == 200, saved.text
    first_revision = saved.json()["logo_revision"]
    assert saved.json()["name"] == "Studio & VPN"
    assert saved.json()["logo_source_url"] == "https://images.example/brand.png"
    assert first_revision > 0
    stored = await db.get(ProjectBranding, 1)
    assert stored.updated_by_user_id == admin.id

    session_factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with session_factory() as independent_session:
        persisted = await branding_service.get_public_branding(independent_session)
    assert persisted["name"] == "Studio & VPN"
    assert persisted["logo_revision"] == first_revision

    public = await client.get("/api/branding")
    assert public.json() == {
        "name": "Studio & VPN",
        "logo_url": f"/api/branding/logo?revision={first_revision}",
        "logo_revision": first_revision,
        "public_origin": settings.get_public_https_origin(),
        **_appearance_defaults(),
        "custom_font_url": None,
        "custom_font_revision": None,
        "support_url": None,
        "news_channel_url": None,
    }
    fetched = await client.get("/api/branding/logo", params={"revision": first_revision})
    assert fetched.status_code == 200
    assert fetched.content == url_image
    assert fetched.headers["content-type"] == "image/png"
    assert fetched.headers["cache-control"] == "no-store"
    assert fetched.headers["x-content-type-options"] == "nosniff"
    assert url_calls == ["https://images.example/brand.png"]

    renamed = await client.patch("/api/admin/settings/branding", headers=headers, json={"name": "New Name"})
    assert renamed.status_code == 200
    assert renamed.json()["logo_revision"] == first_revision

    uploaded = await client.post(
        "/api/admin/settings/branding/logo",
        headers=headers,
        files={"file": ("brand.jpg", _image("JPEG", color="green"), "image/jpeg")},
    )
    assert uploaded.status_code == 200, uploaded.text
    upload_revision = uploaded.json()["logo_revision"]
    assert upload_revision > first_revision
    assert uploaded.json()["logo_source_url"] is None
    assert (await client.get("/api/branding/logo", params={"revision": first_revision})).status_code == 404
    image_response = await client.get("/api/branding/logo", params={"revision": upload_revision})
    assert image_response.status_code == 200 and image_response.content.startswith(b"\x89PNG\r\n\x1a\n")

    cleared = await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"logo_source_url": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["logo_revision"] is None
    assert (await client.get("/api/branding")).json()["logo_url"] is None
    assert (await client.get("/api/branding/logo", params={"revision": upload_revision})).status_code == 404

    reuploaded = await client.post(
        "/api/admin/settings/branding/logo",
        headers=headers,
        files={"file": ("brand.webp", _image("WEBP", color="purple"), "image/webp")},
    )
    assert reuploaded.status_code == 200
    assert reuploaded.json()["logo_revision"] > upload_revision


async def test_branding_validation_and_failed_source_are_atomic(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=950000003)
    headers = _admin(monkeypatch, cabinet_auth, admin)

    for name in ("", "   ", "x" * 81, "line\nbreak", "\u200b", "line\u2028break"):
        response = await client.patch(
            "/api/admin/settings/branding", headers=headers, json={"name": name}
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "invalid_brand_name"

    invalid_url = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={"name": "Must Not Save", "logo_source_url": "http://images.example/brand.png"},
    )
    assert invalid_url.status_code == 422
    assert invalid_url.json()["detail"] == "invalid_logo_url"

    async def _unavailable(url):
        raise plan_icons.InvalidPlanIcon("Icon source is unavailable")

    monkeypatch.setattr("app.api.v1.admin_settings.plan_icons.download_brand_logo", _unavailable)
    unavailable = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={"name": "Must Not Save", "logo_source_url": "https://images.example/brand.png"},
    )
    assert unavailable.status_code == 422
    assert unavailable.json()["detail"] == "logo_source_unavailable"
    saved = await client.get("/api/admin/settings/branding", headers=headers)
    assert saved.json()["name"] == "Prisma VPN"
    assert saved.json()["logo_source_url"] is None

    async def _unsupported(url):
        raise plan_icons.InvalidPlanIcon("Icon source is not a supported image")

    monkeypatch.setattr("app.api.v1.admin_settings.plan_icons.download_brand_logo", _unsupported)
    unsupported = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={"logo_source_url": "https://images.example/vector.svg"},
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"] == "unsupported_logo_image"


async def test_branding_appearance_persists_normalizes_and_validates(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=950000007)
    headers = _admin(monkeypatch, cabinet_auth, admin)

    saved = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={
            "theme": "dark",
            "background": "constellation",
            "accent_color": "#ABCDEF",
            "accent_mid_color": "#123456",
            "accent_bright_color": "#FEDCBA",
            "font": "geist-mono",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["theme"] == "dark"
    assert saved.json()["background"] == "constellation"
    assert saved.json()["accent_color"] == "#abcdef"
    assert saved.json()["accent_mid_color"] == "#123456"
    assert saved.json()["accent_bright_color"] == "#fedcba"
    assert saved.json()["font"] == "geist-mono"

    public = await client.get("/api/branding")
    assert public.status_code == 200
    assert public.json()["theme"] == "dark"
    assert public.json()["background"] == "constellation"
    assert public.json()["accent_color"] == "#abcdef"
    assert public.json()["accent_mid_color"] == "#123456"
    assert public.json()["accent_bright_color"] == "#fedcba"
    assert public.json()["font"] == "geist-mono"
    assert public.json()["custom_font_url"] is None

    for payload, detail in (
        ({"theme": "neon"}, "invalid_brand_theme"),
        ({"theme": None}, "invalid_brand_theme"),
        ({"background": "video"}, "invalid_brand_background"),
        ({"accent_color": "#12345"}, "invalid_brand_accent"),
        ({"accent_mid_color": "red"}, "invalid_brand_accent"),
        ({"accent_bright_color": None}, "invalid_brand_accent"),
        ({"font": "comic-sans"}, "invalid_brand_font"),
        ({"font": "custom"}, "custom_font_missing"),
    ):
        response = await client.patch(
            "/api/admin/settings/branding", headers=headers, json=payload
        )
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["detail"] == detail

        current = await client.get("/api/admin/settings/branding", headers=headers)
        assert current.json()["theme"] == "dark"
        assert current.json()["background"] == "constellation"
        assert current.json()["accent_color"] == "#abcdef"
        assert current.json()["font"] == "geist-mono"


async def test_branding_support_and_news_links_validate_clear_and_stay_public(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=950000009)
    headers = _admin(monkeypatch, cabinet_auth, admin)

    saved = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={
            "support_url": "  https://t.me/ttxvpn_support  ",
            "news_channel_url": "https://telegram.me/ttxvpn_news",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["support_url"] == "https://t.me/ttxvpn_support"
    assert saved.json()["news_channel_url"] == "https://telegram.me/ttxvpn_news"

    public = await client.get("/api/branding")
    assert public.json()["support_url"] == "https://t.me/ttxvpn_support"
    assert public.json()["news_channel_url"] == "https://telegram.me/ttxvpn_news"

    for payload, detail in (
        ({"support_url": "http://t.me/ttxvpn_support"}, "invalid_brand_support_url"),
        ({"support_url": "https://user:pass@t.me/ttxvpn_support"}, "invalid_brand_support_url"),
        ({"support_url": "https://t.me/ttxvpn_support#faq"}, "invalid_brand_support_url"),
        ({"support_url": "https://example.com/ttxvpn_support"}, "invalid_brand_support_url"),
        ({"support_url": "https://t.me/"}, "invalid_brand_support_url"),
        ({"support_url": ""}, "invalid_brand_support_url"),
        ({"news_channel_url": "ftp://telegram.me/ttxvpn_news"}, "invalid_brand_news_url"),
        ({"news_channel_url": "https://t.me:8443/ttxvpn_news"}, "invalid_brand_news_url"),
    ):
        response = await client.patch(
            "/api/admin/settings/branding", headers=headers, json=payload
        )
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["detail"] == detail

        current = await client.get("/api/admin/settings/branding", headers=headers)
        assert current.json()["support_url"] == "https://t.me/ttxvpn_support"
        assert current.json()["news_channel_url"] == "https://telegram.me/ttxvpn_news"

    cleared = await client.patch(
        "/api/admin/settings/branding",
        headers=headers,
        json={"support_url": None, "news_channel_url": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["support_url"] is None
    assert cleared.json()["news_channel_url"] is None
    public = await client.get("/api/branding")
    assert public.json()["support_url"] is None
    assert public.json()["news_channel_url"] is None


async def test_branding_custom_font_upload_serves_exact_bytes_and_revisions(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=950000008)
    headers = _admin(monkeypatch, cabinet_auth, admin)
    first_font = _woff2(b"first-font")
    second_font = _woff2(b"second-font")

    uploaded = await client.post(
        "/api/admin/settings/branding/font",
        headers=headers,
        files={"file": ("../../Studio Font.woff2", first_font, "font/woff2")},
    )
    assert uploaded.status_code == 200, uploaded.text
    first_revision = uploaded.json()["custom_font_revision"]
    assert uploaded.json()["font"] == "custom"
    assert first_revision > 0
    assert uploaded.json()["custom_font_name"] == "Studio Font.woff2"

    public = (await client.get("/api/branding")).json()
    assert public["font"] == "custom"
    assert public["custom_font_revision"] == first_revision
    assert public["custom_font_url"] == f"/api/branding/font?revision={first_revision}"

    fetched = await client.get("/api/branding/font", params={"revision": first_revision})
    assert fetched.status_code == 200
    assert fetched.content == first_font
    assert fetched.headers["content-type"] == "font/woff2"
    assert fetched.headers["cache-control"] == "no-store"
    assert fetched.headers["x-content-type-options"] == "nosniff"
    assert (await client.get("/api/branding/font", params={"revision": first_revision + 1000})).status_code == 404

    replaced = await client.post(
        "/api/admin/settings/branding/font",
        headers=headers,
        files={"file": ("second.woff2", second_font, "font/woff2")},
    )
    assert replaced.status_code == 200
    second_revision = replaced.json()["custom_font_revision"]
    assert second_revision > first_revision
    assert replaced.json()["custom_font_name"] == "second.woff2"
    assert (await client.get("/api/branding/font", params={"revision": first_revision})).status_code == 404
    assert (
        await client.get("/api/branding/font", params={"revision": second_revision})
    ).content == second_font

    geist = await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"font": "geist-serif"}
    )
    assert geist.status_code == 200
    public = (await client.get("/api/branding")).json()
    assert public["font"] == "geist-serif"
    assert public["custom_font_url"] is None
    assert public["custom_font_revision"] == second_revision

    custom_again = await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"font": "custom"}
    )
    assert custom_again.status_code == 200
    assert (
        await client.get("/api/branding")
    ).json()["custom_font_url"] == f"/api/branding/font?revision={second_revision}"

    unsupported = await client.post(
        "/api/admin/settings/branding/font",
        headers=headers,
        files={"file": ("font.woff", b"wOFF-not-woff2", "font/woff")},
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"] == "unsupported_font_format"
    current = await client.get("/api/admin/settings/branding", headers=headers)
    assert current.json()["custom_font_revision"] == second_revision

    oversized = await client.post(
        "/api/admin/settings/branding/font",
        headers=headers,
        files={
            "file": (
                "large.woff2",
                b"wOF2" + b"x" * (2 * 1024 * 1024),
                "font/woff2",
            )
        },
    )
    assert oversized.status_code == 413
    assert oversized.json()["detail"] == "font_file_too_large"
    current = await client.get("/api/admin/settings/branding", headers=headers)
    assert current.json()["custom_font_revision"] == second_revision


def test_custom_font_name_is_bounded_and_path_free():
    assert branding_service.normalize_custom_font_name(
        " C:\\Fonts\\My\nFont.woff2 "
    ) == "MyFont.woff2"
    assert branding_service.normalize_custom_font_name(None) == "custom-font.woff2"
    assert len(branding_service.normalize_custom_font_name("x" * 200)) == 120


async def test_branding_upload_limits_and_image_formats(client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=950000004)
    headers = _admin(monkeypatch, cabinet_auth, admin)

    for image_format, mime_type in (("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")):
        response = await client.post(
            "/api/admin/settings/branding/logo",
            headers=headers,
            files={"file": (f"logo.{image_format.lower()}", _image(image_format), mime_type)},
        )
        assert response.status_code == 200, response.text
        assert response.json()["logo_revision"] is not None
    latest_revision = response.json()["logo_revision"]

    oversized = await client.post(
        "/api/admin/settings/branding/logo",
        headers=headers,
        files={"file": ("large.png", b"x" * (plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES + 1), "image/png")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["detail"] == "logo_file_too_large"
    current = await client.get("/api/admin/settings/branding", headers=headers)
    assert current.json()["logo_revision"] == latest_revision

    svg = await client.post(
        "/api/admin/settings/branding/logo",
        headers=headers,
        files={"file": ("logo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml")},
    )
    assert svg.status_code == 422
    assert svg.json()["detail"] == "unsupported_logo_image"
    current = await client.get("/api/admin/settings/branding", headers=headers)
    assert current.json()["logo_revision"] == latest_revision

    too_wide = await client.post(
        "/api/admin/settings/branding/logo",
        headers=headers,
        files={"file": ("large.png", _image(size=(4097, 1)), "image/png")},
    )
    assert too_wide.status_code == 422
    assert too_wide.json()["detail"] == "unsupported_logo_image"
    current = await client.get("/api/admin/settings/branding", headers=headers)
    assert current.json()["logo_revision"] == latest_revision


async def test_branding_writes_require_admin(client, make_user, cabinet_auth, monkeypatch):
    regular_user = await make_user(telegram_id=950000005)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: False)
    patch_body = {"name": "Unauthorized"}

    assert (await client.patch("/api/admin/settings/branding", json=patch_body)).status_code == 401
    assert (await client.get("/api/admin/settings/branding")).status_code == 401
    assert (
        await client.patch(
            "/api/admin/settings/branding", headers=cabinet_auth(regular_user), json=patch_body
        )
    ).status_code == 403
    assert (await client.get("/api/admin/settings/branding", headers=cabinet_auth(regular_user))).status_code == 403
    assert (
        await client.post(
            "/api/admin/settings/branding/logo",
            headers=cabinet_auth(regular_user),
            files={"file": ("logo.png", _image(), "image/png")},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/admin/settings/branding/font",
            headers=cabinet_auth(regular_user),
            files={"file": ("font.woff2", _woff2(), "font/woff2")},
        )
    ).status_code == 403


async def test_first_link_notification_uses_escaped_configured_brand(db, make_user, monkeypatch):
    user = await make_user(telegram_id=950000006)
    db.add(ProjectBranding(id=1, name="Studio & VPN", logo_revision_counter=0))
    await db.commit()
    sent_messages = []

    async def _send(telegram_id, message):
        sent_messages.append((telegram_id, message))

    monkeypatch.setattr(auth_api, "send_to_user", _send)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: False)
    response = await auth_api._handle_telegram_login(
        db, {"sub": "branding-login-subject", "id": user.telegram_id}, trust_device=False,
        terms_accepted=True,
    )

    assert response.user_id == user.id
    assert len(sent_messages) == 1
    assert sent_messages[0][0] == user.telegram_id
    assert "веб-кабинет Studio &amp; VPN" in sent_messages[0][1]


def test_brand_image_source_pins_public_addresses_and_blocks_redirects(monkeypatch):
    for url in (
        "http://images.example/logo.png",
        "https://user:pass@images.example/logo.png",
        "https://images.example/" + "x" * 2048,
    ):
        with pytest.raises(plan_icons.InvalidPlanIcon):
            plan_icons.validate_brand_logo_source_url(url)

    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
    ])
    with pytest.raises(plan_icons.InvalidPlanIcon, match="non-public"):
        plan_icons._download_brand_logo("https://images.example/logo.png")


def test_brand_image_redirect_and_media_type_checks(monkeypatch):
    fetch_one = plan_icons._fetch_one
    monkeypatch.setattr(
        plan_icons,
        "_fetch_one",
        lambda url, deadline, **kwargs: (302, "http://127.0.0.1/logo.png", None),
    )
    with pytest.raises(plan_icons.InvalidPlanIcon, match="HTTPS"):
        plan_icons._download_brand_logo("https://images.example/logo.png")

    monkeypatch.setattr(plan_icons, "_fetch_one", fetch_one)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
    ])

    class Response:
        status = 200

        def getheader(self, name, default=None):
            return {"Content-Type": "image/svg+xml"}.get(name, default)

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(plan_icons, "_PinnedHTTPSConnection", Connection)
    with pytest.raises(plan_icons.InvalidPlanIcon, match="supported image"):
        plan_icons._fetch_one(
            "https://images.example/logo.svg",
            float("inf"),
            max_source_bytes=plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES,
            accepted_content_types={"image/png", "image/jpeg", "image/webp"},
        )

def test_brand_image_size_and_pixels_are_bounded():
    accepted = plan_icons.normalize_brand_logo(_image(size=(4096, 4096)))
    assert accepted.data.startswith(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(plan_icons.InvalidPlanIcon, match="Unsupported"):
        plan_icons.normalize_brand_logo(_image(size=(4097, 1)))


def test_brand_url_download_limit_is_five_mib(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
    ])

    class Response:
        status = 200

        def getheader(self, name, default=None):
            return {
                "Content-Type": "image/png",
                "Content-Length": str(plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES + 1),
            }.get(name, default)

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(plan_icons, "_PinnedHTTPSConnection", Connection)
    with pytest.raises(plan_icons.InvalidPlanIcon, match="too large"):
        plan_icons._fetch_one(
            "https://images.example/logo.png",
            float("inf"),
            max_source_bytes=plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES,
            accepted_content_types={"image/png", "image/jpeg", "image/webp"},
        )
