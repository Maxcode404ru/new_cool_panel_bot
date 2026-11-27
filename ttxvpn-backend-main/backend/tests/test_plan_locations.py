import io
import json

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import undefer

from app.models import Plan, PlanLocation, PlanLocationCategory
from app.services import plan_icons, plan_location_icons, telegram_auth


def _png(color: str) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (2, 2), color).save(output, format="PNG")
    return output.getvalue()


def _group_names(categories: list[dict]) -> list[tuple[str, list[str]]]:
    return [
        (category["name"], [location["name"] for location in category["locations"]])
        for category in categories
    ]


async def _create_plan(client, headers, *, name: str, categories: list[dict] | None = None):
    payload = {
        "plan_type": "periodic",
        "name_ru": name,
        "name_en": name,
    }
    if categories is not None:
        payload["location_categories"] = categories
    response = await client.post("/api/admin/plans", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_admin_plan_location_categories_lifecycle(client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=920710001)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)

    image_data = _png("red")
    fetched_urls: list[str] = []

    async def fetch_icon(url: str):
        fetched_urls.append(url)
        return plan_icons.PlanIcon(image_data)

    monkeypatch.setattr("app.services.plan_locations.fetch_plan_location_icon", fetch_icon)

    source_url = "https://images.example/germany.png"
    created = await _create_plan(
        client,
        headers,
        name="Locations",
        categories=[
            {
                "name": "Europe",
                "locations": [
                    {"name": "Germany", "icon_source_url": source_url},
                    {"name": "France"},
                ],
            },
            {"name": "Asia", "locations": [{"name": "Japan"}]},
        ],
    )
    plan_id = created["id"]
    created_categories = created["location_categories"]
    assert _group_names(created_categories) == [
        ("Europe", ["Germany", "France"]),
        ("Asia", ["Japan"]),
    ]
    germany_id, france_id = [location["id"] for location in created_categories[0]["locations"]]
    japan_id = created_categories[1]["locations"][0]["id"]
    germany = created_categories[0]["locations"][0]
    assert germany["icon_source_url"] == source_url
    assert germany["icon_revision"] is not None
    assert created_categories[0]["locations"][1]["icon_source_url"] is None
    assert created_categories[0]["locations"][1]["icon_revision"] is None
    assert fetched_urls == [source_url]

    public_catalog = await client.get("/api/plans", headers=headers)
    assert public_catalog.status_code == 200, public_catalog.text
    public_plan = next(item for item in public_catalog.json() if item["id"] == plan_id)
    public_categories = public_plan["location_categories"]
    assert _group_names(public_categories) == [
        ("Europe", ["Germany", "France"]),
        ("Asia", ["Japan"]),
    ]
    assert "white_lists_enabled" not in public_plan
    assert "icon_source_url" not in json.dumps(public_plan)
    assert source_url not in json.dumps(public_plan)
    assert public_categories[0]["locations"][0]["id"] == germany_id
    assert "icon_revision" in public_categories[0]["locations"][0]

    admin_read = await client.get(f"/api/admin/plans/{plan_id}", headers=headers)
    assert admin_read.status_code == 200, admin_read.text
    assert admin_read.json()["location_categories"] == created_categories
    assert "white_lists_enabled" not in admin_read.json()

    icon_path = f"/api/plans/{plan_id}/locations/{germany_id}/icon"
    assert (await client.get(icon_path)).status_code == 401
    icon_response = await client.get(icon_path, headers=headers)
    assert icon_response.status_code == 200, icon_response.text
    assert icon_response.content == image_data
    assert icon_response.headers["content-type"] == "image/png"

    omitted = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={"name_en": "Locations renamed"},
    )
    assert omitted.status_code == 200, omitted.text
    assert omitted.json()["location_categories"] == created_categories
    assert "white_lists_enabled" not in omitted.json()

    changed = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={
            "white_lists_enabled": True,
            "location_categories": [
                {
                    "name": "Asia",
                    "locations": [
                        {"id": japan_id, "name": "Japan"},
                        {"id": germany_id, "name": "Germany"},
                    ],
                },
                {"name": "Europe", "locations": [{"id": france_id, "name": "France"}]},
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    changed_categories = changed.json()["location_categories"]
    assert "white_lists_enabled" not in changed.json()
    assert _group_names(changed_categories) == [
        ("Asia", ["Japan", "Germany"]),
        ("Europe", ["France"]),
    ]
    assert [location["id"] for category in changed_categories for location in category["locations"]] == [
        japan_id,
        germany_id,
        france_id,
    ]
    moved_germany = changed_categories[0]["locations"][1]
    assert moved_germany["icon_source_url"] == source_url
    assert moved_germany["icon_revision"] == germany["icon_revision"]
    assert fetched_urls == [source_url]

    cleared_icon = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={
            "location_categories": [
                {
                    "name": "Asia",
                    "locations": [
                        {"id": japan_id, "name": "Japan"},
                        {"id": germany_id, "name": "Germany", "icon_source_url": None},
                    ],
                },
                {"name": "Europe", "locations": [{"id": france_id, "name": "France"}]},
            ]
        },
    )
    assert cleared_icon.status_code == 200, cleared_icon.text
    cleared_germany = cleared_icon.json()["location_categories"][0]["locations"][1]
    assert cleared_germany["icon_source_url"] is None
    assert cleared_germany["icon_revision"] is None
    assert (await client.get(icon_path, headers=headers)).status_code == 404

    one_category = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={
            "location_categories": [
                {
                    "name": "All regions",
                    "locations": [
                        {"id": japan_id, "name": "Japan"},
                        {"id": germany_id, "name": "Germany"},
                        {"id": france_id, "name": "France"},
                    ],
                }
            ]
        },
    )
    assert one_category.status_code == 200, one_category.text
    assert _group_names(one_category.json()["location_categories"]) == [
        ("All regions", ["Japan", "Germany", "France"])
    ]
    assert [location["id"] for location in one_category.json()["location_categories"][0]["locations"]] == [
        japan_id,
        germany_id,
        france_id,
    ]

    expanded = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={
            "location_categories": [
                {
                    "name": "All regions",
                    "locations": [
                        {"id": japan_id, "name": "Japan"},
                        {"id": germany_id, "name": "Germany"},
                        {"id": france_id, "name": "France"},
                    ],
                },
                {"name": "Americas", "locations": [{"name": "Canada"}]},
            ]
        },
    )
    assert expanded.status_code == 200, expanded.text
    expanded_categories = expanded.json()["location_categories"]
    assert _group_names(expanded_categories) == [
        ("All regions", ["Japan", "Germany", "France"]),
        ("Americas", ["Canada"]),
    ]
    assert [location["id"] for location in expanded_categories[0]["locations"]] == [
        japan_id,
        germany_id,
        france_id,
    ]
    canada_id = expanded_categories[1]["locations"][0]["id"]
    assert canada_id not in {japan_id, germany_id, france_id}

    cleared_categories = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"location_categories": []}
    )
    assert cleared_categories.status_code == 200, cleared_categories.text
    assert cleared_categories.json()["location_categories"] == []
    assert "white_lists_enabled" not in cleared_categories.json()
    public_after_clear = await client.get("/api/plans", headers=headers)
    public_after_clear_plan = next(item for item in public_after_clear.json() if item["id"] == plan_id)
    assert public_after_clear_plan["location_categories"] == []


@pytest.mark.asyncio
async def test_admin_plan_location_ids_must_be_unique_and_belong_to_the_plan(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710002)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)

    first = await _create_plan(
        client,
        headers,
        name="First",
        categories=[{"name": "One", "locations": [{"name": "One"}]}],
    )
    second = await _create_plan(
        client,
        headers,
        name="Second",
        categories=[{"name": "Other", "locations": [{"name": "Other"}]}],
    )
    first_location_id = first["location_categories"][0]["locations"][0]["id"]
    foreign_location_id = second["location_categories"][0]["locations"][0]["id"]
    invalid_updates = [
        [
            {
                "name": "Duplicate",
                "locations": [
                    {"id": first_location_id, "name": "First"},
                    {"id": first_location_id, "name": "Repeated"},
                ],
            }
        ],
        [{"name": "Unknown", "locations": [{"id": 987654321, "name": "Unknown"}]}],
        [{"name": "Foreign", "locations": [{"id": foreign_location_id, "name": "Foreign"}]}],
    ]

    for categories in invalid_updates:
        response = await client.patch(
            f"/api/admin/plans/{first['id']}",
            headers=headers,
            json={"location_categories": categories},
        )
        assert response.status_code == 422, response.text

    unchanged = await client.get(f"/api/admin/plans/{first['id']}", headers=headers)
    assert unchanged.status_code == 200, unchanged.text
    assert _group_names(unchanged.json()["location_categories"]) == [("One", ["One"])]
    assert unchanged.json()["location_categories"][0]["locations"][0]["id"] == first_location_id


@pytest.mark.asyncio
async def test_admin_plan_ignores_legacy_white_lists_property_and_omits_it_from_responses(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710003)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)

    base_payload = {"plan_type": "periodic", "name_ru": "Legacy", "name_en": "Legacy"}
    created_without_property = await client.post("/api/admin/plans", headers=headers, json=base_payload)
    assert created_without_property.status_code == 201, created_without_property.text
    assert "white_lists_enabled" not in created_without_property.json()
    assert created_without_property.json()["location_categories"] == []

    for index, legacy_value in enumerate((True, None, "legacy", 1)):
        response = await client.post(
            "/api/admin/plans",
            headers=headers,
            json={
                **base_payload,
                "name_ru": f"Legacy {index}",
                "name_en": f"Legacy {index}",
                "white_lists_enabled": legacy_value,
            },
        )
        assert response.status_code == 201, response.text
        assert "white_lists_enabled" not in response.json()
        assert response.json()["location_categories"] == []

    admin_list = await client.get("/api/admin/plans", headers=headers)
    assert admin_list.status_code == 200, admin_list.text
    assert all("white_lists_enabled" not in item for item in admin_list.json())

    plan_id = created_without_property.json()["id"]
    ignored_legacy_patch = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"white_lists_enabled": None}
    )
    assert ignored_legacy_patch.status_code == 200, ignored_legacy_patch.text
    assert "white_lists_enabled" not in ignored_legacy_patch.json()
    null_categories = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"location_categories": None}
    )
    assert null_categories.status_code == 422

    null_on_create = await client.post(
        "/api/admin/plans",
        headers=headers,
        json={**base_payload, "location_categories": None},
    )
    assert null_on_create.status_code == 422


@pytest.mark.asyncio
async def test_plan_location_icon_fetch_failure_uses_stable_validation_code(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710004)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)

    async def invalid_icon(url: str):
        raise plan_icons.InvalidPlanIcon("Icon source is unavailable")

    monkeypatch.setattr("app.services.plan_locations.fetch_plan_location_icon", invalid_icon)
    response = await client.post(
        "/api/admin/plans",
        headers=headers,
        json={
            "plan_type": "periodic",
            "name_ru": "Invalid icon",
            "name_en": "Invalid icon",
            "location_categories": [
                {
                    "name": "Europe",
                    "locations": [
                        {"name": "Germany", "icon_source_url": "https://images.example/bad.png"}
                    ],
                }
            ],
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "invalid_plan_location_icon"
    assert (await client.get("/api/admin/plans", headers=headers)).json() == []


@pytest.mark.asyncio
async def test_plan_location_names_and_collection_limits_are_validated(
    client, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710005)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    base = {
        "plan_type": "periodic",
        "name_ru": "Limits",
        "name_en": "Limits",
    }
    invalid_categories = [
        [{"name": "", "locations": []}],
        [{"name": " " * 2, "locations": []}],
        [{"name": "c" * 65, "locations": []}],
        [{"name": "Valid", "locations": [{"name": ""}]}],
        [{"name": "Valid", "locations": [{"name": " " * 2}]}],
        [{"name": "Valid", "locations": [{"name": "l" * 129}]}],
        [{"name": f"Category {index}", "locations": []} for index in range(33)],
        [
            {"name": "First", "locations": [{"name": "First"} for _ in range(257)]},
            {"name": "Second", "locations": [{"name": "Second"} for _ in range(256)]},
        ],
        [{"name": "Too many", "locations": [{"name": "Location"} for _ in range(513)]}],
    ]

    for categories in invalid_categories:
        response = await client.post(
            "/api/admin/plans",
            headers=headers,
            json={**base, "location_categories": categories},
        )
        assert response.status_code == 422, response.text

    assert (await client.get("/api/admin/plans", headers=headers)).json() == []


@pytest.mark.asyncio
async def test_location_icon_fetch_helper_uses_plan_icon_downloader(monkeypatch):
    requested: list[str] = []
    icon = plan_icons.PlanIcon(_png("blue"))

    async def fake_download(url: str):
        requested.append(url)
        return icon

    monkeypatch.setattr(plan_location_icons, "download_plan_icon", fake_download)
    result = await plan_location_icons.fetch_plan_location_icon("https://images.example/icon.png")
    assert result is icon
    assert requested == ["https://images.example/icon.png"]


@pytest.mark.asyncio
async def test_failed_location_icon_patch_preserves_plan_and_existing_location_data(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710006)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    old_url = "https://images.example/current.png"
    current_icon = plan_icons.PlanIcon(_png("green"))

    async def fetch_icon(url: str):
        if url == old_url:
            return current_icon
        raise plan_icons.InvalidPlanIcon("Icon source is unavailable")

    monkeypatch.setattr("app.services.plan_locations.fetch_plan_location_icon", fetch_icon)
    created = await _create_plan(
        client,
        headers,
        name="Stable plan",
        categories=[
            {"name": "Europe", "locations": [{"name": "Germany", "icon_source_url": old_url}]}
        ],
    )
    plan_id = created["id"]
    before = await client.get(f"/api/admin/plans/{plan_id}", headers=headers)
    assert before.status_code == 200, before.text
    before_body = before.json()
    location_id = before_body["location_categories"][0]["locations"][0]["id"]

    failed = await client.patch(
        f"/api/admin/plans/{plan_id}",
        headers=headers,
        json={
            "name_ru": "Should not persist",
            "white_lists_enabled": True,
            "location_categories": [
                {
                    "name": "Should not persist",
                    "locations": [
                        {
                            "id": location_id,
                            "name": "Should not persist",
                            "icon_source_url": "https://images.example/unavailable.png",
                        }
                    ],
                }
            ],
        },
    )
    assert failed.status_code == 422
    assert failed.json()["detail"] == "invalid_plan_location_icon"

    after = await client.get(f"/api/admin/plans/{plan_id}", headers=headers)
    assert after.status_code == 200, after.text
    after_body = after.json()
    assert after_body["name_ru"] == before_body["name_ru"]
    assert "white_lists_enabled" not in after_body
    assert after_body["location_categories"] == before_body["location_categories"]
    icon_response = await client.get(
        f"/api/plans/{plan_id}/locations/{location_id}/icon", headers=headers
    )
    assert icon_response.status_code == 200, icon_response.text
    assert icon_response.content == current_icon.data


@pytest.mark.asyncio
async def test_plan_delete_cascades_location_categories_and_icons(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710007)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)

    async def fetch_icon(url: str):
        return plan_icons.PlanIcon(_png("purple"))

    monkeypatch.setattr("app.services.plan_locations.fetch_plan_location_icon", fetch_icon)
    created = await _create_plan(
        client,
        headers,
        name="Delete with locations",
        categories=[
            {
                "name": "Europe",
                "locations": [
                    {"name": "Germany", "icon_source_url": "https://images.example/de.png"},
                    {"name": "France", "icon_source_url": "https://images.example/fr.png"},
                ],
            },
            {"name": "Asia", "locations": [{"name": "Japan"}]},
        ],
    )
    plan_id = created["id"]

    deleted = await client.delete(f"/api/admin/plans/{plan_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    assert await db.scalar(select(func.count()).select_from(Plan).where(Plan.id == plan_id)) == 0
    assert await db.scalar(
        select(func.count()).select_from(PlanLocationCategory).where(PlanLocationCategory.plan_id == plan_id)
    ) == 0
    assert await db.scalar(
        select(func.count()).select_from(PlanLocation).where(PlanLocation.plan_id == plan_id)
    ) == 0


@pytest.mark.asyncio
async def test_plan_location_icon_endpoint_rejects_missing_foreign_and_non_png_icons(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=920710008)
    headers = cabinet_auth(admin)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    for path in (
        "/api/plans/0/locations/1/icon",
        "/api/plans/1/locations/2147483648/icon",
        "/api/plans/2147483648/locations/1/icon",
    ):
        assert (await client.get(path, headers=headers)).status_code == 422

    async def fetch_icon(url: str):
        return plan_icons.PlanIcon(_png("orange"))

    monkeypatch.setattr("app.services.plan_locations.fetch_plan_location_icon", fetch_icon)
    first = await _create_plan(
        client,
        headers,
        name="First icon plan",
        categories=[
            {"name": "First", "locations": [{"name": "First", "icon_source_url": "https://images.example/first.png"}]}
        ],
    )
    second = await _create_plan(
        client,
        headers,
        name="Second icon plan",
        categories=[
            {"name": "Second", "locations": [{"name": "Second", "icon_source_url": "https://images.example/second.png"}]}
        ],
    )
    first_location_id = first["location_categories"][0]["locations"][0]["id"]
    second_location_id = second["location_categories"][0]["locations"][0]["id"]

    missing = await client.get(
        f"/api/plans/{first['id']}/locations/987654321/icon", headers=headers
    )
    assert missing.status_code == 404
    foreign = await client.get(
        f"/api/plans/{first['id']}/locations/{second_location_id}/icon", headers=headers
    )
    assert foreign.status_code == 404

    location = await db.scalar(
        select(PlanLocation).options(undefer(PlanLocation.icon_data)).where(PlanLocation.id == first_location_id)
    )
    assert location is not None and location.icon_data
    location.icon_content_type = "image/jpeg"
    await db.commit()
    wrong_content_type = await client.get(
        f"/api/plans/{first['id']}/locations/{first_location_id}/icon", headers=headers
    )
    assert wrong_content_type.status_code == 404
