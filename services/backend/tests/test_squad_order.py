import pytest

from app.services import remnawave, telegram_auth


FAST = {"uuid": "00000000-0000-0000-0000-0000000000fa", "name": "FAST"}
STABLE = {"uuid": "00000000-0000-0000-0000-0000000000fb", "name": "STABLE"}
EMPTY = {"uuid": "00000000-0000-0000-0000-0000000000fc", "name": "EMPTY"}
NEW = {"uuid": "00000000-0000-0000-0000-0000000000fd", "name": "NEW"}
AAA = {"uuid": "00000000-0000-0000-0000-000000000001", "name": "AAA"}


async def _admin_headers(make_user, cabinet_auth, monkeypatch, telegram_id: int):
    admin = await make_user(telegram_id=telegram_id)
    monkeypatch.setattr(
        telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id
    )
    return cabinet_auth(admin)


async def _create_location(client, headers, **payload):
    response = await client.post("/api/admin/locations", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _create_plan(client, headers, *, name: str, squad_ids: list[str]):
    response = await client.post(
        "/api/admin/plans",
        headers=headers,
        json={
            "plan_type": "periodic",
            "name_ru": name,
            "name_en": name,
            "squad_ids": squad_ids,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _install_squads(monkeypatch, squads: list[dict]):
    async def _list():
        return squads

    monkeypatch.setattr(remnawave, "get_internal_squads", _list)


def _plan_from_catalog(body: list[dict], plan_id: int) -> dict:
    return next(item for item in body if item["id"] == plan_id)


def _group_names(plan: dict) -> list[str]:
    return [group["name"] for group in plan["location_groups"]]


@pytest.mark.asyncio
async def test_squad_and_location_order_drive_plan_groups(
    client, db, make_user, cabinet_auth, internal_auth, monkeypatch
):
    _install_squads(monkeypatch, [FAST, STABLE, EMPTY])
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 922010001)

    germany = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="Germany", country_code="de"
    )
    france = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="France", country_code="fr"
    )
    japan = await _create_location(
        client, headers, squad_id=STABLE["uuid"], name="Japan", country_code="jp"
    )

    squads = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [(item["id"], item["name"], item["sort_order"]) for item in squads] == [
        (FAST["uuid"], "FAST", 0),
        (STABLE["uuid"], "STABLE", 1),
        (EMPTY["uuid"], "EMPTY", 2),
    ]

    plan = await _create_plan(
        client,
        headers,
        name="Ordered plan",
        squad_ids=[EMPTY["uuid"], STABLE["uuid"], FAST["uuid"]],
    )
    assert _group_names(plan) == ["FAST", "STABLE"]
    catalog = (await client.get("/api/plans", headers=internal_auth)).json()
    plan_read = _plan_from_catalog(catalog, plan["id"])
    assert [group["squad_id"] for group in plan_read["location_groups"]] == [
        FAST["uuid"],
        STABLE["uuid"],
    ]
    assert [location["name"] for location in plan_read["location_groups"][0]["locations"]] == [
        "Germany",
        "France",
    ]
    assert [location["name"] for location in plan_read["locations"]] == [
        "Germany",
        "France",
        "Japan",
    ]

    reordered = await client.put(
        "/api/admin/squads/order",
        headers=headers,
        json={
            "expected_squad_ids": [FAST["uuid"], STABLE["uuid"], EMPTY["uuid"]],
            "squad_ids": [STABLE["uuid"], FAST["uuid"], EMPTY["uuid"]],
        },
    )
    assert reordered.status_code == 200, reordered.text
    assert [item["name"] for item in reordered.json()] == ["STABLE", "FAST", "EMPTY"]

    catalog = (await client.get("/api/plans", headers=internal_auth)).json()
    plan_read = _plan_from_catalog(catalog, plan["id"])
    assert _group_names(plan_read) == ["STABLE", "FAST"]
    assert [location["name"] for location in plan_read["locations"]] == [
        "Japan",
        "Germany",
        "France",
    ]
    admin_plan = await client.get(f"/api/admin/plans/{plan['id']}", headers=headers)
    assert _group_names(admin_plan.json()) == ["STABLE", "FAST"]

    locations = (await client.get("/api/admin/locations", headers=headers)).json()
    fast_ids = [item["id"] for item in locations if item["squad_id"] == FAST["uuid"]]
    assert fast_ids == [germany["id"], france["id"]]
    moved = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": FAST["uuid"],
            "expected_location_ids": fast_ids,
            "location_ids": list(reversed(fast_ids)),
        },
    )
    assert moved.status_code == 200, moved.text
    assert [item["id"] for item in moved.json()] == [france["id"], germany["id"]]

    catalog = (await client.get("/api/plans", headers=internal_auth)).json()
    plan_read = _plan_from_catalog(catalog, plan["id"])
    assert _group_names(plan_read) == ["STABLE", "FAST"]
    assert [location["name"] for location in plan_read["location_groups"][1]["locations"]] == [
        "France",
        "Germany",
    ]
    assert [location["name"] for location in plan_read["locations"]] == [
        "Japan",
        "France",
        "Germany",
    ]
    assert all(group["squad_id"] != EMPTY["uuid"] for group in plan_read["location_groups"])
    assert japan["sort_order"] == 0


@pytest.mark.asyncio
async def test_squad_and_location_reorders_reject_stale_or_invalid_ids_atomically(
    client, db, make_user, cabinet_auth, monkeypatch
):
    _install_squads(monkeypatch, [FAST, STABLE])
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 922010002)
    first = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="First", country_code="de"
    )
    second = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="Second", country_code="fr"
    )

    squads = (await client.get("/api/admin/squads", headers=headers)).json()
    current_squads = [item["id"] for item in squads]
    assert current_squads == [FAST["uuid"], STABLE["uuid"]]

    duplicate_squads = await client.put(
        "/api/admin/squads/order",
        headers=headers,
        json={
            "expected_squad_ids": current_squads,
            "squad_ids": [FAST["uuid"], FAST["uuid"]],
        },
    )
    assert duplicate_squads.status_code == 422
    assert duplicate_squads.json()["detail"] == "invalid_squad_order"

    missing_squads = await client.put(
        "/api/admin/squads/order",
        headers=headers,
        json={"expected_squad_ids": current_squads, "squad_ids": [FAST["uuid"]]},
    )
    assert missing_squads.status_code == 409
    assert missing_squads.json()["detail"] == "stale_squad_order"

    foreign_squads = await client.put(
        "/api/admin/squads/order",
        headers=headers,
        json={
            "expected_squad_ids": current_squads,
            "squad_ids": [FAST["uuid"], "foreign-squad"],
        },
    )
    assert foreign_squads.status_code == 409
    assert foreign_squads.json()["detail"] == "stale_squad_order"

    stale_squads = await client.put(
        "/api/admin/squads/order",
        headers=headers,
        json={
            "expected_squad_ids": [STABLE["uuid"], FAST["uuid"]],
            "squad_ids": [STABLE["uuid"], FAST["uuid"]],
        },
    )
    assert stale_squads.status_code == 409
    assert stale_squads.json()["detail"] == "stale_squad_order"

    after_squads = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [item["id"] for item in after_squads] == current_squads

    locations = (await client.get("/api/admin/locations", headers=headers)).json()
    current_locations = [item["id"] for item in locations]
    assert current_locations == [first["id"], second["id"]]

    unknown_squad = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": "foreign-squad",
            "expected_location_ids": [],
            "location_ids": [],
        },
    )
    assert unknown_squad.status_code == 409
    assert unknown_squad.json()["detail"] == "stale_location_order"

    duplicate_locations = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": FAST["uuid"],
            "expected_location_ids": current_locations,
            "location_ids": [first["id"], first["id"]],
        },
    )
    assert duplicate_locations.status_code == 422
    assert duplicate_locations.json()["detail"] == "invalid_location_order"

    missing_locations = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": FAST["uuid"],
            "expected_location_ids": current_locations,
            "location_ids": [first["id"]],
        },
    )
    assert missing_locations.status_code == 409
    assert missing_locations.json()["detail"] == "stale_location_order"

    foreign_locations = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": FAST["uuid"],
            "expected_location_ids": current_locations,
            "location_ids": [first["id"], 999999],
        },
    )
    assert foreign_locations.status_code == 409
    assert foreign_locations.json()["detail"] == "stale_location_order"

    stale_locations = await client.put(
        "/api/admin/locations/order",
        headers=headers,
        json={
            "squad_id": FAST["uuid"],
            "expected_location_ids": [second["id"], first["id"]],
            "location_ids": [second["id"], first["id"]],
        },
    )
    assert stale_locations.status_code == 409
    assert stale_locations.json()["detail"] == "stale_location_order"

    after_locations = (await client.get("/api/admin/locations", headers=headers)).json()
    assert [item["id"] for item in after_locations] == current_locations


@pytest.mark.asyncio
async def test_new_and_deleted_squads_have_deterministic_order(
    client, db, make_user, cabinet_auth, monkeypatch
):
    live = [FAST, STABLE]
    _install_squads(monkeypatch, live)
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 922010003)

    initial = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [item["name"] for item in initial] == ["FAST", "STABLE"]

    live.append(NEW)
    discovered = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [item["name"] for item in discovered] == ["FAST", "STABLE", "NEW"]

    live.remove(STABLE)
    deleted = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [item["name"] for item in deleted] == ["FAST", "NEW"]

    live.append(STABLE)
    restored = (await client.get("/api/admin/squads", headers=headers)).json()
    assert [item["name"] for item in restored] == ["FAST", "STABLE", "NEW"]


@pytest.mark.asyncio
async def test_new_squad_does_not_reuse_a_deleted_squad_order(
    client, db, make_user, cabinet_auth, monkeypatch
):
    live = [FAST, STABLE]
    _install_squads(monkeypatch, live)
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 922010005)

    assert [item["name"] for item in (await client.get("/api/admin/squads", headers=headers)).json()] == [
        "FAST",
        "STABLE",
    ]

    live.remove(STABLE)
    assert [item["name"] for item in (await client.get("/api/admin/squads", headers=headers)).json()] == [
        "FAST"
    ]

    live.append(AAA)
    assert [item["name"] for item in (await client.get("/api/admin/squads", headers=headers)).json()] == [
        "FAST",
        "AAA",
    ]

    live.append(STABLE)
    assert [item["name"] for item in (await client.get("/api/admin/squads", headers=headers)).json()] == [
        "FAST",
        "STABLE",
        "AAA",
    ]


@pytest.mark.asyncio
async def test_moving_location_appends_to_target_squad(
    client, db, make_user, cabinet_auth, internal_auth, monkeypatch
):
    _install_squads(monkeypatch, [FAST, STABLE])
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch, 922010004)
    first = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="First", country_code="de"
    )
    second = await _create_location(
        client, headers, squad_id=FAST["uuid"], name="Second", country_code="fr"
    )
    moved = await _create_location(
        client, headers, squad_id=STABLE["uuid"], name="Moved", country_code="jp"
    )

    response = await client.patch(
        f"/api/admin/locations/{moved['id']}",
        headers=headers,
        json={"squad_id": FAST["uuid"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["sort_order"] == 2

    locations = (await client.get("/api/admin/locations", headers=headers)).json()
    fast_locations = [item for item in locations if item["squad_id"] == FAST["uuid"]]
    assert [item["id"] for item in fast_locations] == [
        first["id"],
        second["id"],
        moved["id"],
    ]
    await client.get("/api/admin/squads", headers=headers)

    plan = await _create_plan(
        client, headers, name="Moved location plan", squad_ids=[FAST["uuid"], STABLE["uuid"]]
    )
    catalog = (await client.get("/api/plans", headers=internal_auth)).json()
    plan_read = _plan_from_catalog(catalog, plan["id"])
    assert _group_names(plan_read) == ["FAST"]
    assert [item["name"] for item in plan_read["location_groups"][0]["locations"]] == [
        "First",
        "Second",
        "Moved",
    ]
