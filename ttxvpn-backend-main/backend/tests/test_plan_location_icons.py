from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import undefer

from app.models import Plan, PlanLocation, PlanLocationCategory
from app.services import plan_icons, plan_location_icons
from app.tasks import plan_icon_sync


@pytest.mark.asyncio
async def test_fetch_plan_location_icon_uses_safe_plan_downloader(monkeypatch):
    icon = plan_icons.PlanIcon(b"normalized-png")
    calls = []

    async def download(source_url):
        calls.append(source_url)
        return icon

    monkeypatch.setattr(plan_location_icons, "download_plan_icon", download)

    result = await plan_location_icons.fetch_plan_location_icon("https://images.example/location.png")

    assert result is icon
    assert calls == ["https://images.example/location.png"]


def test_save_plan_location_icon_preserves_revision_when_bytes_are_unchanged():
    icon = plan_icons.PlanIcon(b"normalized-png")
    location = SimpleNamespace(
        icon_source_url="https://images.example/old.png",
        icon_data=icon.data,
        icon_content_type=icon.content_type,
        icon_revision=42,
    )

    changed = plan_location_icons.save_plan_location_icon(
        location,
        "https://images.example/new.png",
        icon,
    )

    assert changed is True
    assert location.icon_source_url == "https://images.example/new.png"
    assert location.icon_data == icon.data
    assert location.icon_revision == 42


def test_location_refresh_snapshot_requires_same_source_and_revision():
    location = SimpleNamespace(
        icon_source_url="https://images.example/current.png",
        icon_revision=42,
    )

    assert plan_location_icons.is_plan_location_icon_current(
        location,
        "https://images.example/current.png",
        42,
    )
    assert not plan_location_icons.is_plan_location_icon_current(
        location,
        "https://images.example/changed.png",
        42,
    )
    assert not plan_location_icons.is_plan_location_icon_current(
        location,
        "https://images.example/current.png",
        41,
    )


def test_save_plan_location_icon_advances_revision_only_for_changed_bytes():
    original = plan_icons.PlanIcon(b"old-png")
    location = SimpleNamespace(
        icon_source_url="https://images.example/a.png",
        icon_data=original.data,
        icon_content_type=original.content_type,
        icon_revision=42,
    )

    changed = plan_location_icons.save_plan_location_icon(
        location,
        "https://images.example/a.png",
        plan_icons.PlanIcon(b"new-png"),
    )

    assert changed is True
    assert location.icon_revision > 42
    assert location.icon_data == b"new-png"

    cleared = plan_location_icons.save_plan_location_icon(location, None, None)

    assert cleared is True
    assert location.icon_source_url is None
    assert location.icon_data is None
    assert location.icon_content_type is None
    assert location.icon_revision is None


@pytest.mark.asyncio
async def test_periodic_location_icon_refresh_keeps_good_copy_and_guards_source(db, monkeypatch):
    plan = Plan(
        name="location-icons",
        name_ru="Локации",
        name_en="Locations",
        plan_type="periodic",
        price=0,
        duration_days=1,
    )
    db.add(plan)
    await db.flush()
    category = PlanLocationCategory(plan_id=plan.id, position=0, name="Европа")
    db.add(category)
    await db.flush()
    location = PlanLocation(
        plan_id=plan.id,
        category_id=category.id,
        position=0,
        name="Берлин",
        icon_source_url="https://images.example/a.png",
        icon_data=b"old-png",
        icon_content_type="image/png",
        icon_revision=1,
    )
    db.add(location)
    await db.commit()
    location_id = location.id
    session_factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(plan_icon_sync, "AsyncSessionFactory", session_factory)

    async def updated(_source_url):
        return plan_icons.PlanIcon(b"new-png")

    monkeypatch.setattr(plan_icon_sync, "fetch_plan_location_icon", updated)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(location, attribute_names=["icon_data", "icon_revision"])
    assert location.icon_data == b"new-png"
    assert location.icon_revision > 1
    good_revision = location.icon_revision

    async def unavailable(_source_url):
        raise plan_icons.InvalidPlanIcon("Icon source is unavailable")

    monkeypatch.setattr(plan_icon_sync, "fetch_plan_location_icon", unavailable)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(location, attribute_names=["icon_data", "icon_revision"])
    assert location.icon_data == b"new-png"
    assert location.icon_revision == good_revision

    async def stale_download(source_url):
        async with session_factory() as separate:
            current = (
                await separate.execute(
                    select(PlanLocation)
                    .options(undefer(PlanLocation.icon_data))
                    .where(PlanLocation.id == location_id)
                )
            ).scalar_one()
            current.icon_source_url = "https://images.example/b.png"
            await separate.commit()
        assert source_url == "https://images.example/a.png"
        return plan_icons.PlanIcon(b"stale-png")

    monkeypatch.setattr(plan_icon_sync, "fetch_plan_location_icon", stale_download)
    await plan_icon_sync.run_plan_icon_sync()
    await db.refresh(location, attribute_names=["icon_source_url", "icon_data", "icon_revision"])
    assert location.icon_source_url == "https://images.example/b.png"
    assert location.icon_data == b"new-png"
    assert location.icon_revision == good_revision
