import pytest
from sqlalchemy import func, select

from app.models import PlanLocation, PlanLocationCategory, SquadLocation
from app.schemas.plan_location import SquadLocationCreate, SquadLocationUpdate
from app.services import telegram_auth
from app.services.flags import flag_catalog, flag_emoji, flag_svg


async def _admin_headers(make_user, cabinet_auth, monkeypatch, telegram_id: int):
    admin = await make_user(telegram_id=telegram_id)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    return cabinet_auth(admin)


async def _create_location(client, headers, **payload):
    response = await client.post("/api/admin/locations", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _create_plan(client, headers, *, name: str, squad_ids: list[str] | None = None, **extra):
    response = await client.post(
        "/api/admin/plans",
        headers=headers,
        json={
            "plan_type": "periodic",
            "name_ru": name,
            "name_en": name,
            "squad_ids": squad_ids or [],
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_admin_locations_drive_plan_locations_by_squad(
    client, db, make_user, cabinet_auth, monkeypatch
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 921010001)
    germany = await _create_location(
        client, headers, squad_id="squad-eu", name="Германия", country_code="DE"
    )
    france = await _create_location(
        client, headers, squad_id="squad-eu", name="Франция", country_code="fr"
    )
    japan = await _create_location(
        client, headers, squad_id="squad-asia", name="Япония", country_code="jp"
    )

    assert germany["country_code"] == "de"
    assert germany["flag_url"] == "/api/flags/de.svg"
    assert germany["flag_emoji"] == "🇩🇪"
    assert [germany["sort_order"], france["sort_order"], japan["sort_order"]] == [0, 1, 0]

    listed = await client.get("/api/admin/locations", headers=headers)
    assert listed.status_code == 200, listed.text
    assert {(item["squad_id"], item["country_code"]) for item in listed.json()} == {
        ("squad-eu", "de"),
        ("squad-eu", "fr"),
        ("squad-asia", "jp"),
    }

    all_regions = await _create_plan(
        client, headers, name="All regions", squad_ids=["squad-eu", "squad-asia"]
    )
    asia_only = await _create_plan(
        client, headers, name="Asia only", squad_ids=["squad-asia"]
    )
    no_squads = await _create_plan(client, headers, name="No squads")

    admin_read = await client.get(f"/api/admin/plans/{all_regions['id']}", headers=headers)
    assert admin_read.status_code == 200, admin_read.text
    admin_body = admin_read.json()
    assert [item["name"] for item in admin_body["locations"]] == [
        "Германия",
        "Франция",
        "Япония",
    ]
    assert [item["country_code"] for item in admin_body["locations"]] == ["de", "fr", "jp"]
    assert admin_body["locations"][0]["flag_emoji"] == "🇩🇪"
    assert admin_body["location_categories"][0]["name"] == "Локации"
    assert [item["name"] for item in admin_body["location_categories"][0]["locations"]] == [
        "Германия",
        "Франция",
        "Япония",
    ]
    assert all(
        item["icon_revision"]
        for item in admin_body["location_categories"][0]["locations"]
    )

    public = await client.get("/api/plans", headers=headers)
    assert public.status_code == 200, public.text
    by_id = {item["id"]: item for item in public.json()}
    assert [item["country_code"] for item in by_id[all_regions["id"]]["locations"]] == [
        "de",
        "fr",
        "jp",
    ]
    assert [item["country_code"] for item in by_id[asia_only["id"]]["locations"]] == ["jp"]
    assert by_id[no_squads["id"]]["locations"] == []
    assert by_id[no_squads["id"]]["location_categories"] == []
    assert "icon_source_url" not in str(by_id[all_regions["id"]])
    assert "flag_url" in by_id[all_regions["id"]]["locations"][0]

    flag_path = f"/api/plans/{all_regions['id']}/locations/{germany['id']}/icon"
    flag_response = await client.get(flag_path, headers=headers)
    assert flag_response.status_code == 200, flag_response.text
    assert flag_response.headers["content-type"].startswith("image/svg+xml")
    assert flag_response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in flag_response.headers["content-security-policy"]
    assert flag_response.content.startswith(b"<svg")
    assert (await client.get(flag_path)).status_code == 401
    assert (
        await client.get(f"/api/plans/{asia_only['id']}/locations/{germany['id']}/icon", headers=headers)
    ).status_code == 404

    moved = await client.patch(
        f"/api/admin/locations/{germany['id']}",
        headers=headers,
        json={"name": "Германия (EU)", "sort_order": 5},
    )
    assert moved.status_code == 200, moved.text
    updated_plan = await client.get(f"/api/admin/plans/{all_regions['id']}", headers=headers)
    assert [item["name"] for item in updated_plan.json()["locations"]] == [
        "Франция",
        "Германия (EU)",
        "Япония",
    ]

    deleted = await client.delete(f"/api/admin/locations/{france['id']}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    after_delete = await client.get(f"/api/admin/plans/{all_regions['id']}", headers=headers)
    assert [item["country_code"] for item in after_delete.json()["locations"]] == ["de", "jp"]


@pytest.mark.asyncio
async def test_admin_location_validation_and_duplicate_scope(
    client, db, make_user, cabinet_auth, monkeypatch
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 921010002)
    regular = await make_user(telegram_id=921010004)
    assert (
        await client.get("/api/admin/locations", headers=cabinet_auth(regular))
    ).status_code == 403

    unknown = await client.post(
        "/api/admin/locations",
        headers=headers,
        json={"squad_id": "squad-a", "name": "Unknown", "country_code": "zz"},
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "unknown_flag_code"

    invalid_code = await client.post(
        "/api/admin/locations",
        headers=headers,
        json={"squad_id": "squad-a", "name": "Invalid", "country_code": "deutschland"},
    )
    assert invalid_code.status_code == 422

    first = await _create_location(
        client, headers, squad_id="squad-a", name="Germany", country_code="de"
    )
    duplicate = await client.post(
        "/api/admin/locations",
        headers=headers,
        json={"squad_id": "squad-a", "name": "Germany", "country_code": "at"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "duplicate_location"

    same_flag_same_squad = await _create_location(
        client, headers, squad_id="squad-a", name="Germany North", country_code="de"
    )
    assert same_flag_same_squad["country_code"] == "de"

    changed = await client.patch(
        f"/api/admin/locations/{same_flag_same_squad['id']}",
        headers=headers,
        json={"squad_id": "squad-c", "country_code": "at"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["squad_id"] == "squad-c"
    assert changed.json()["country_code"] == "at"

    same_flag_other_squad = await _create_location(
        client, headers, squad_id="squad-b", name="Germany", country_code="de"
    )
    assert same_flag_other_squad["squad_id"] == "squad-b"

    move_conflict = await client.patch(
        f"/api/admin/locations/{same_flag_other_squad['id']}",
        headers=headers,
        json={"squad_id": "squad-a"},
    )
    assert move_conflict.status_code == 409

    null_name = await client.patch(
        f"/api/admin/locations/{first['id']}", headers=headers, json={"name": None}
    )
    assert null_name.status_code == 422
    assert null_name.json()["detail"] == "invalid_location_name"

    null_squad = await client.patch(
        f"/api/admin/locations/{first['id']}", headers=headers, json={"squad_id": None}
    )
    assert null_squad.status_code == 422
    assert null_squad.json()["detail"] == "invalid_squad_id"

    null_order = await client.patch(
        f"/api/admin/locations/{first['id']}", headers=headers, json={"sort_order": None}
    )
    assert null_order.status_code == 422
    assert null_order.json()["detail"] == "invalid_location_sort_order"

    await _create_location(
        client,
        headers,
        squad_id="squad-order",
        name="Last",
        country_code="us",
        sort_order=2_147_483_647,
    )
    overflow = await client.post(
        "/api/admin/locations",
        headers=headers,
        json={"squad_id": "squad-order", "name": "After last", "country_code": "us"},
    )
    assert overflow.status_code == 422
    assert overflow.json()["detail"] == "invalid_location_sort_order"

    missing = await client.patch(
        "/api/admin/locations/999999", headers=headers, json={"name": "Missing"}
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == "location_not_found"
    assert (
        await client.delete("/api/admin/locations/999999", headers=headers)
    ).status_code == 404

    assert await db.scalar(select(func.count()).select_from(SquadLocation)) == 4
    assert await db.scalar(select(func.count()).select_from(PlanLocation)) == 0
    assert await db.scalar(select(func.count()).select_from(PlanLocationCategory)) == 0


@pytest.mark.asyncio
async def test_legacy_plan_location_payload_is_ignored(
    client, db, make_user, cabinet_auth, monkeypatch
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 921010003)
    location = await _create_location(
        client, headers, squad_id="squad-legacy", name="Flag location", country_code="se"
    )
    legacy_payload = [
        {"name": "Old category", "locations": [{"name": "Old location", "icon_source_url": "https://x/y.png"}]}
    ]
    created = await _create_plan(
        client,
        headers,
        name="Legacy input",
        squad_ids=["squad-legacy"],
        location_categories=legacy_payload,
    )
    assert [item["id"] for item in created["locations"]] == [location["id"]]
    assert [item["name"] for item in created["locations"]] == ["Flag location"]
    assert created["location_categories"][0]["name"] == "Локации"

    changed = await client.patch(
        f"/api/admin/plans/{created['id']}",
        headers=headers,
        json={"location_categories": []},
    )
    assert changed.status_code == 200, changed.text
    assert [item["id"] for item in changed.json()["locations"]] == [location["id"]]
    assert await db.scalar(select(func.count()).select_from(PlanLocation)) == 0
    assert await db.scalar(select(func.count()).select_from(PlanLocationCategory)) == 0


@pytest.mark.asyncio
async def test_flag_catalog_and_svg_endpoints(client):
    catalog = await client.get("/api/flags")
    assert catalog.status_code == 200, catalog.text
    entries = catalog.json()
    assert len(entries) == len(flag_catalog()) >= 230
    by_code = {item["code"]: item for item in entries}
    assert by_code["ru"]["name"] == "Russia"
    assert by_code["de"]["name"] == "Germany"
    assert by_code["gb-eng"]["name"] == "England"

    response = await client.get("/api/flags/ru.svg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/svg+xml"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.content.startswith(b"<svg")
    assert b"<script" not in response.content.lower()
    assert (await client.get("/api/flags/RU.svg")).content == response.content
    missing = await client.get("/api/flags/zz.svg")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "flag_not_found"
    assert (await client.get("/api/flags/not-a-code.svg")).status_code == 404

    assert flag_emoji("ru") == "🇷🇺"
    assert flag_emoji("gb-eng") == "🏴󠁧󠁢󠁥󠁮󠁧󠁿"
    for item in entries:
        code = item["code"]
        assert flag_svg(code) is not None
        svg = await client.get(f"/api/flags/{code}.svg")
        assert svg.status_code == 200, code
        assert svg.headers["content-type"] == "image/svg+xml", code
        assert svg.content.startswith(b"<svg"), code


@pytest.mark.asyncio
async def test_every_catalog_flag_code_is_valid_for_locations(
    client, make_user, cabinet_auth, monkeypatch
):
    entries = (await client.get("/api/flags")).json()
    for item in entries:
        code = item["code"]
        assert (
            SquadLocationCreate(
                squad_id="squad-validation", name=f"Location {code}", country_code=code
            ).country_code
            == code
        )
        assert SquadLocationUpdate(country_code=code).country_code == code

    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 921010005)
    subdivisions = [item["code"] for item in entries if "-" in item["code"]]
    assert {"gb-eng", "gb-sct", "gb-wls", "gb-nir"} <= set(subdivisions)
    for index, code in enumerate(subdivisions):
        created = await _create_location(
            client,
            headers,
            squad_id=f"squad-region-{index}",
            name=f"Region {code}",
            country_code=code,
        )
        assert created["country_code"] == code
        assert created["flag_url"] == f"/api/flags/{code}.svg"
        assert created["flag_emoji"]
        updated = await client.patch(
            f"/api/admin/locations/{created['id']}",
            headers=headers,
            json={"country_code": code},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["country_code"] == code
