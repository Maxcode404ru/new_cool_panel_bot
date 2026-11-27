import io
import socket

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from app.models import Plan
from app.services import plan_icons, telegram_auth
from app.tasks import plan_icon_sync


def _png(color: str) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (2, 2), color).save(output, format="PNG")
    return output.getvalue()


@pytest.mark.asyncio
async def test_plan_icon_api_lifecycle(client, db, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=920700001)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    sources = {
        "https://images.example/a.png": plan_icons.PlanIcon(_png("red")),
        "https://images.example/b.png": plan_icons.PlanIcon(_png("blue")),
    }

    async def fake_download(url):
        if url not in sources:
            raise plan_icons.InvalidPlanIcon("Icon source is unavailable")
        return sources[url]

    monkeypatch.setattr("app.api.v1.admin_plans.download_plan_icon", fake_download)
    rejected = await client.post(
        "/api/admin/plans", headers=headers,
        json={"plan_type": "periodic", "name_ru": "Bad", "name_en": "Bad",
              "icon_source_url": "https://images.example/outage.png"},
    )
    assert rejected.status_code == 422
    assert (await client.get("/api/admin/plans", headers=headers)).json() == []
    created = await client.post(
        "/api/admin/plans", headers=headers,
        json={"plan_type": "periodic", "name_ru": "Тариф", "name_en": "Plan",
              "icon_source_url": "https://images.example/a.png"},
    )
    assert created.status_code == 201, created.text
    plan_id = created.json()["id"]
    revision = created.json()["icon_revision"]
    assert revision > 0
    assert created.json()["icon_source_url"] == "https://images.example/a.png"
    assert (await client.get("/api/admin/plans", headers=headers)).json()[0]["icon_revision"] == revision
    assert (await client.get(f"/api/admin/plans/{plan_id}", headers=headers)).json()["icon_source_url"] == "https://images.example/a.png"
    assert (await client.get("/api/plans", headers=headers)).json()[0]["icon_revision"] == revision
    assert (await client.get("/api/me/subscription", headers=headers)).json()["current_plan_icon_revision"] is None
    admin.current_plan_name = "Plan"
    await db.commit()
    assert (await client.get("/api/me/subscription", headers=headers)).json()["current_plan_icon_revision"] == revision
    image = await client.get(f"/api/plans/{plan_id}/icon", headers=headers)
    assert image.status_code == 200 and image.content == sources["https://images.example/a.png"].data
    assert image.headers["content-type"] == "image/png"
    assert (await client.get(f"/api/plans/{plan_id}/icon")).status_code == 401

    failed = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers,
        json={"name_ru": "Changed", "icon_source_url": "https://images.example/outage.png"},
    )
    assert failed.status_code == 422
    unchanged = (await client.get(f"/api/admin/plans/{plan_id}", headers=headers)).json()
    assert unchanged["name_ru"] == "Тариф" and unchanged["icon_revision"] == revision

    changed = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers,
        json={"icon_source_url": "https://images.example/b.png", "is_archived": True},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["icon_revision"] > revision
    assert (await client.get(f"/api/plans/{plan_id}/icon", headers=headers)).content == sources["https://images.example/b.png"].data

    cleared = await client.patch(f"/api/admin/plans/{plan_id}", headers=headers, json={"icon_source_url": None})
    assert cleared.status_code == 200
    assert cleared.json()["icon_source_url"] is None and cleared.json()["icon_revision"] is None
    assert (await client.get(f"/api/plans/{plan_id}/icon", headers=headers)).status_code == 404


def test_icon_validation_blocks_private_dns_and_bad_images(monkeypatch):
    assert plan_icons._parse_https_url("https://images.example:8443/a.png").port == 8443
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
    ])
    with pytest.raises(plan_icons.InvalidPlanIcon, match="non-public"):
        plan_icons._fetch_one("https://images.example/a.png", float("inf"))
    for url in ("http://images.example/a.png", "https://127.0.0.1/a.png", "https://images.example:0/a.png"):
        with pytest.raises(plan_icons.InvalidPlanIcon):
            plan_icons._download_icon(url)
    with pytest.raises(plan_icons.InvalidPlanIcon, match="Invalid icon image"):
        plan_icons._normalize_image(b"<svg onload='alert(1)'></svg>")


def test_icon_connection_falls_back_to_next_public_address(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2a02:6b8::1", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2a02:6b8::1", 443, 0, 0)),
    ])
    ips = plan_icons._resolve_public_ips("images.example", 443)
    assert ips == ["2a02:6b8::1", "8.8.8.8"]
    attempts = []
    tcp_socket = object()

    def create_connection(address, timeout):
        attempts.append(address[0])
        if address[0] == "2a02:6b8::1":
            raise OSError(101, "Network is unreachable")
        return tcp_socket

    class Context:
        def wrap_socket(self, sock, server_hostname):
            return sock, server_hostname

    monkeypatch.setattr(socket, "create_connection", create_connection)
    connection = plan_icons._PinnedHTTPSConnection("images.example", ips, 443, 5, float("inf"))
    connection._context = Context()
    connection.connect()
    assert attempts == ["2a02:6b8::1", "8.8.8.8"]
    assert connection.sock == (tcp_socket, "images.example")

    attempts.clear()
    unreachable = plan_icons._PinnedHTTPSConnection("images.example", ["2a02:6b8::1"], 443, 5, float("inf"))
    with pytest.raises(OSError, match="unreachable"):
        unreachable.connect()

    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443)),
    ])
    with pytest.raises(plan_icons.InvalidPlanIcon, match="non-public"):
        plan_icons._resolve_public_ips("images.example", 443)


def test_icon_redirect_requires_https(monkeypatch):
    monkeypatch.setattr(plan_icons, "_fetch_one", lambda url, deadline: (302, "http://127.0.0.1/icon", None))
    with pytest.raises(plan_icons.InvalidPlanIcon, match="HTTPS"):
        plan_icons._download_icon("https://images.example/a.png")


def test_icon_rejects_oversized_response_and_pixels(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
    ])

    class Response:
        status = 200

        def getheader(self, name, default=None):
            return {"Content-Type": "image/png", "Content-Length": str(plan_icons.MAX_SOURCE_BYTES + 1)}.get(name, default)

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
        plan_icons._fetch_one("https://images.example/a.png", float("inf"))
    output = io.BytesIO()
    Image.new("RGB", (2001, 2001), "red").save(output, format="PNG")
    with pytest.raises(plan_icons.InvalidPlanIcon, match="Unsupported"):
        plan_icons._normalize_image(output.getvalue())


@pytest.mark.asyncio
async def test_icon_refresh_keeps_previous_copy_on_failure(db: AsyncSession, monkeypatch):
    plan = Plan(
        name="refresh", name_ru="Обновление", name_en="Refresh", plan_type="periodic",
        price=0, duration_days=1, icon_source_url="https://images.example/a.png",
        icon_data=_png("red"), icon_content_type="image/png", icon_revision=1,
    )
    db.add(plan)
    await db.commit()
    plan_id = plan.id
    monkeypatch.setattr(plan_icon_sync, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def unavailable(url):
        raise plan_icons.InvalidPlanIcon("Icon source is unavailable")

    monkeypatch.setattr(plan_icon_sync, "download_plan_icon", unavailable)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(plan, attribute_names=["icon_data", "icon_revision"])
    assert plan.icon_data == _png("red") and plan.icon_revision == 1

    async def updated(url):
        return plan_icons.PlanIcon(_png("blue"))

    monkeypatch.setattr(plan_icon_sync, "download_plan_icon", updated)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(plan, attribute_names=["icon_data", "icon_revision"])
    assert plan.id == plan_id and plan.icon_data == _png("blue") and plan.icon_revision > 1

    async def stale_download(url):
        async with async_sessionmaker(db.bind, expire_on_commit=False)() as separate:
            current = (
                await separate.execute(select(Plan).options(undefer(Plan.icon_data)).where(Plan.id == plan_id))
            ).scalar_one()
            plan_icons.store_plan_icon(current, url, plan_icons.PlanIcon(_png("green")))
            await separate.commit()
        return plan_icons.PlanIcon(_png("red"))

    monkeypatch.setattr(plan_icon_sync, "download_plan_icon", stale_download)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(plan, attribute_names=["icon_data", "icon_revision"])
    assert plan.icon_data == _png("green")
