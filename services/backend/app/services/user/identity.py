from urllib.parse import urlsplit

from app.config import settings
from app.models import Plan, User
from app.services import device_addon


def build_remnawave_username(user: User) -> str:
    return f"ttx{user.id}"


def fallback_identity_email(user: User) -> str:
    origin = settings.get_public_https_origin() or settings.get_public_site_origin()
    host = urlsplit(origin).hostname
    return f"{build_remnawave_username(user)}@{host}"


def build_remnawave_description(user: User, tariff: str) -> str:
    username = (user.username or "").strip().lstrip("@") or None
    parts = [
        str(user.telegram_id) if user.telegram_id is not None else None,
        username,
        tariff.strip() or None,
    ]
    return " | ".join(part for part in parts if part is not None)


_TRAFFIC_RESET_MODE_TO_STRATEGY: dict[str, str] = {
    "global_monthly": "MONTH",
    "billing_cycle_monthly": "NO_RESET",
}


def compute_remnawave_fields(
    plan: Plan, user: "User | None" = None, ignore_device_limit_override: bool = False,
) -> dict:
    fields = {
        "traffic_limit_strategy": _TRAFFIC_RESET_MODE_TO_STRATEGY.get(plan.traffic_reset_mode, "NO_RESET"),
        "hwid_device_limit": plan.device_limit_default,
        "active_internal_squads": list(plan.squad_ids or []),
        "description": build_remnawave_description(user, plan.name_ru) if user is not None else plan.name_ru,
        "tag": "TRIAL" if plan.plan_type == "trial" else "PAID",
    }
    if user is not None and user.is_banned:
        fields["active_internal_squads"] = []
    if (
        user is not None
        and not ignore_device_limit_override
        and user.device_limit_override is not None
    ):
        fields["hwid_device_limit"] = user.device_limit_override
    if user is not None:
        fields["hwid_device_limit"] += device_addon.active_addon_count(user)
    return fields


def compute_effective_traffic_limit_bytes(
    plan: Plan, user: "User | None" = None, ignore_traffic_limit_override: bool = False,
) -> int | None:
    if (
        user is not None
        and not ignore_traffic_limit_override
        and user.traffic_limit_override_bytes is not None
    ):
        return user.traffic_limit_override_bytes
    return plan.traffic_limit_bytes


def compute_migration_device_addon_count(plan: Plan, source_device_limit: int) -> int:
    return max(source_device_limit - (plan.device_limit_default or 0), 0)


def compute_device_entitlement(plan: Plan | None, user: User) -> tuple[int, int | None, int]:
    if plan is None:
        return 0, None, 0

    return (
        compute_remnawave_fields(plan, user)["hwid_device_limit"],
        plan.device_limit_max,
        device_addon.active_addon_count(user),
    )
