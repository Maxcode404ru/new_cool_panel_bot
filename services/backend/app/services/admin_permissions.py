"""Central staff role presets, permission catalog and fail-closed admin route rules."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminEmployee, User

logger = logging.getLogger(__name__)

OWNER_ROLE = "owner"
BASE_PERMISSION = "admin"

PERMISSION_ORDER = (
    "admin",
    "admin.analytics",
    "admin.database",
    "admin.database.manage",
    "admin.database.balance",
    "admin.database.delete",
    "admin.database.security",
    "admin.database.security.manage",
    "admin.database.bulk",
    "admin.database.bulk.manage",
    "admin.commerce",
    "admin.commerce.plans.manage",
    "admin.commerce.locations.manage",
    "admin.commerce.payment_methods.manage",
    "admin.commerce.payment_settings.manage",
    "admin.commerce.payment_providers.manage",
    "admin.marketing",
    "admin.marketing.promos.manage",
    "admin.marketing.privileges.manage",
    "admin.marketing.referral.manage",
    "admin.marketing.campaigns",
    "admin.marketing.campaigns.manage",
    "admin.content",
    "admin.content.manage",
    "admin.support",
    "admin.support.reply",
    "admin.support.close",
    "admin.administration",
    "admin.administration.manage",
    "admin.administration.branding.manage",
    "admin.employees",
    "admin.employees.manage",
    "admin.backups",
    "admin.backups.run",
    "admin.backups.manage",
    "admin.backups.download",
    "admin.backups.delete",
    "admin.migrations",
    "admin.migrations.manage",
    "admin.payments",
    "admin.payments.manage",
)
KNOWN_PERMISSIONS = frozenset(PERMISSION_ORDER)

_ANALYST_PERMISSIONS = {
    BASE_PERMISSION,
    "admin.analytics",
    "admin.database",
    "admin.database.security",
    "admin.database.bulk",
    "admin.commerce",
    "admin.marketing",
    "admin.marketing.campaigns",
    "admin.content",
    "admin.support",
    "admin.administration",
    "admin.employees",
    "admin.backups",
    "admin.migrations",
    "admin.payments",
}
_DEVELOPER_PERMISSIONS = {
    BASE_PERMISSION,
    "admin.administration",
    "admin.administration.manage",
    "admin.backups",
    "admin.backups.run",
    "admin.commerce",
    "admin.commerce.plans.manage",
    "admin.commerce.locations.manage",
    "admin.commerce.payment_methods.manage",
    "admin.commerce.payment_settings.manage",
    "admin.employees",
}
_SUPPORT_PERMISSIONS = {
    BASE_PERMISSION,
    "admin.support",
    "admin.support.reply",
    "admin.support.close",
    "admin.database",
}
_PARTNER_PERMISSIONS = {
    BASE_PERMISSION,
    "admin.marketing.campaigns",
}

ROLE_PRESETS: dict[str, frozenset[str]] = {
    "admin": frozenset(KNOWN_PERMISSIONS - {"admin.employees.manage"}),
    "analyst": frozenset(_ANALYST_PERMISSIONS),
    "developer": frozenset(_DEVELOPER_PERMISSIONS),
    "support": frozenset(_SUPPORT_PERMISSIONS),
    "partner": frozenset(_PARTNER_PERMISSIONS),
}
ROLE_KEYS = tuple(ROLE_PRESETS)
CAMPAIGN_SCOPED_ROLES = frozenset({"partner"})


def has_permission(permissions: list[str] | tuple[str, ...] | set[str], key: str) -> bool:
    return "*" in permissions or key in permissions


def permissions_for_role(role: str) -> list[str]:
    preset = ROLE_PRESETS.get(role, frozenset())
    return [key for key in PERMISSION_ORDER if key in preset]


def effective_permissions(employee: AdminEmployee | None) -> list[str]:
    if employee is None:
        return []
    if employee.permissions is not None:
        raw = {p for p in employee.permissions if isinstance(p, str) and p in KNOWN_PERMISSIONS}
    else:
        raw = set(ROLE_PRESETS.get(employee.role, frozenset()))
    raw.add(BASE_PERMISSION)
    return [key for key in PERMISSION_ORDER if key in raw]


def validate_permissions(values: list[str]) -> list[str]:
    cleaned = []
    for value in values:
        if not isinstance(value, str) or value not in KNOWN_PERMISSIONS:
            raise ValueError("invalid_admin_permission")
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def roles_catalog() -> dict:
    return {
        "roles": [
            {
                "key": role,
                "permissions": permissions_for_role(role),
                "campaign_scoped": role in CAMPAIGN_SCOPED_ROLES,
            }
            for role in ROLE_KEYS
        ],
        "permissions": list(PERMISSION_ORDER),
    }


async def admin_access_for_user(
    db: AsyncSession, user: User | None,
) -> tuple[bool, list[str], list[int] | None, bool]:
    """Return (has_access, permissions, campaign_ids, is_owner)."""
    if user is None:
        return False, [], None, False
    from app.services.telegram_auth import is_admin_telegram_id

    if is_admin_telegram_id(user.telegram_id):
        return True, ["*"], None, True
    employee = await db.get(AdminEmployee, user.id)
    if employee is None:
        return False, [], None, False
    campaign_ids = employee.campaign_ids if isinstance(employee.campaign_ids, list) else None
    return True, effective_permissions(employee), campaign_ids, False


async def admin_session_access(db: AsyncSession, user: User) -> tuple[bool, list[str]]:
    has_access, permissions, _campaign_ids, _is_owner = await admin_access_for_user(db, user)
    return has_access, permissions


def campaign_scope(session: object) -> list[int] | None:
    if not isinstance(session, dict) or session.get("is_owner"):
        return None
    scope = session.get("admin_campaign_ids")
    return list(scope) if isinstance(scope, list) else None


def ensure_campaign_access(session: object, campaign_id: int) -> None:
    scope = campaign_scope(session)
    if scope is not None and campaign_id not in scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="campaign_access_denied")


@dataclass(frozen=True)
class AdminRouteRule:
    methods: frozenset[str]
    pattern: re.Pattern[str]
    permission: str

    def matches(self, method: str, path: str) -> bool:
        return method in self.methods and self.pattern.fullmatch(path) is not None


def _rule(methods: str | tuple[str, ...] | list[str], pattern: str, permission: str) -> AdminRouteRule:
    if isinstance(methods, str):
        methods = (methods,)
    return AdminRouteRule(
        frozenset(method.upper() for method in methods),
        re.compile(pattern),
        permission,
    )


_GET = ("GET",)
_WRITE = ("POST", "PATCH", "PUT", "DELETE")

# Ordered most-specific first. Any /api/admin route not matching a rule is
# denied for employees (fail closed); owner wildcard remains accepted.
ADMIN_ROUTE_RULES: tuple[AdminRouteRule, ...] = (
    # Employees / roles
    _rule(_GET, r"/api/admin/employees(?:/roles)?", "admin.employees"),
    _rule(("POST", "PATCH", "DELETE"), r"/api/admin/employees(?:/[^/]+)?", "admin.employees.manage"),

    # Backups
    _rule(_GET, r"/api/admin/backups/files/[^/]+", "admin.backups.download"),
    _rule("DELETE", r"/api/admin/backups/files/[^/]+", "admin.backups.delete"),
    _rule("POST", r"/api/admin/backups/jobs", "admin.backups.run"),
    _rule(("POST", "PATCH", "DELETE"), r"/api/admin/backups/(?:settings|storages(?:/[^/]+)?)$", "admin.backups.manage"),
    _rule("POST", r"/api/admin/backups/storages/[^/]+/test", "admin.backups.manage"),
    _rule(_GET, r"/api/admin/backups(?:/.*)?", "admin.backups"),

    # Bedolaga migration tools
    _rule(_GET, r"/api/admin/migrations/bedolaga(?:/.*)?", "admin.migrations"),
    _rule(_WRITE, r"/api/admin/migrations/bedolaga(?:/.*)?", "admin.migrations.manage"),

    # Payments and reconciliation
    _rule(_GET, r"/api/admin/payments(?:/.*)?", "admin.payments"),
    _rule(_WRITE, r"/api/admin/payments(?:/.*)?", "admin.payments.manage"),
    _rule(_GET, r"/api/admin/invoice-reconciliations(?:/.*)?", "admin.payments"),
    _rule(_WRITE, r"/api/admin/invoice-reconciliations(?:/.*)?", "admin.payments.manage"),

    # Campaigns (partner scope checked in handlers)
    _rule(_GET, r"/api/admin/campaigns(?:/.*)?", "admin.marketing.campaigns"),
    _rule(_WRITE, r"/api/admin/campaigns(?:/.*)?", "admin.marketing.campaigns.manage"),

    # Marketing
    _rule(_GET, r"/api/admin/promo-offers(?:/.*)?", "admin.marketing"),
    _rule(_WRITE, r"/api/admin/promo-offers(?:/.*)?", "admin.marketing.promos.manage"),
    _rule(_GET, r"/api/admin/promo-codes(?:/.*)?", "admin.marketing"),
    _rule(_WRITE, r"/api/admin/promo-codes(?:/.*)?", "admin.marketing.promos.manage"),
    _rule(_GET, r"/api/admin/privileges(?:/.*)?", "admin.marketing"),
    _rule(_WRITE, r"/api/admin/privileges(?:/.*)?", "admin.marketing.privileges.manage"),
    _rule(_GET, r"/api/admin/settings/referral", "admin.marketing"),
    _rule(_WRITE, r"/api/admin/settings/referral", "admin.marketing.referral.manage"),

    # Content / broadcasts / documents
    _rule(_GET, r"/api/admin/(?:broadcasts|documents|faq|information)(?:/.*)?", "admin.content"),
    _rule(_WRITE, r"/api/admin/(?:broadcasts|documents|faq|information)(?:/.*)?", "admin.content.manage"),

    # Administration settings
    _rule(_GET, r"/api/admin/settings/branding(?:/.*)?", "admin.administration"),
    _rule(_WRITE, r"/api/admin/settings/branding(?:/.*)?", "admin.administration.branding.manage"),
    _rule(_GET, r"/api/admin/settings/s3", "admin.backups"),
    _rule(_WRITE, r"/api/admin/settings/s3", "admin.backups.manage"),
    _rule(_GET, r"/api/admin/settings/(?:bot|maintenance|notifications|rate-limits|turnstile|updates|telegram)", "admin.administration"),
    _rule(_WRITE, r"/api/admin/settings/(?:bot|maintenance|notifications|rate-limits|turnstile|updates|telegram)", "admin.administration.manage"),
    _rule(_GET, r"/api/admin/auth-providers(?:/.*)?", "admin.administration"),
    _rule(_WRITE, r"/api/admin/auth-providers(?:/.*)?", "admin.administration.manage"),
    _rule(_GET, r"/api/admin/remnawave/(?:settings|subscription-pages)", "admin.administration"),
    _rule(_WRITE, r"/api/admin/remnawave/(?:settings|sync)", "admin.administration.manage"),
    _rule(_GET, r"/api/admin/nodes(?:/.*)?", "admin.administration"),
    _rule(_WRITE, r"/api/admin/nodes(?:/.*)?", "admin.administration.manage"),
    _rule(_GET, r"/api/admin/health", "admin.administration"),

    # Commerce
    _rule(_GET, r"/api/admin/settings/payments", "admin.commerce"),
    _rule(_WRITE, r"/api/admin/settings/payments", "admin.commerce.payment_settings.manage"),
    _rule(_GET, r"/api/admin/plans(?:/.*)?", "admin.commerce"),
    _rule(_WRITE, r"/api/admin/plans(?:/.*)?", "admin.commerce.plans.manage"),
    _rule(_GET, r"/api/admin/locations(?:/.*)?", "admin.commerce"),
    _rule(_WRITE, r"/api/admin/locations(?:/.*)?", "admin.commerce.locations.manage"),
    _rule(_GET, r"/api/admin/squads(?:/order)?", "admin.commerce"),
    _rule("PUT", r"/api/admin/squads/order", "admin.commerce.plans.manage"),
    _rule(_GET, r"/api/admin/payment-methods(?:/.*)?", "admin.commerce"),
    _rule(_WRITE, r"/api/admin/payment-methods(?:/.*)?", "admin.commerce.payment_methods.manage"),
    _rule(_GET, r"/api/admin/payment-providers(?:/.*)?", "admin.commerce"),
    _rule(_WRITE, r"/api/admin/payment-providers(?:/.*)?", "admin.commerce.payment_providers.manage"),

    # Database / users
    _rule(_GET, r"/api/admin/subscription-abuse(?:/.*)?", "admin.database.security"),
    _rule(_WRITE, r"/api/admin/subscription-abuse(?:/.*)?", "admin.database.security.manage"),
    _rule("POST", r"/api/admin/bulk-actions/preview", "admin.database.bulk"),
    _rule("POST", r"/api/admin/bulk-actions/apply", "admin.database.bulk.manage"),
    _rule(_GET, r"/api/admin/bulk-actions(?:/.*)?", "admin.database.bulk"),
    _rule(_GET, r"/api/admin/users(?:/.*)?", "admin.database"),
    _rule("DELETE", r"/api/admin/users/[^/]+", "admin.database.delete"),
    _rule("POST", r"/api/admin/users/[^/]+/balance/adjust", "admin.database.balance"),
    _rule(_WRITE, r"/api/admin/users(?:/.*)?", "admin.database.manage"),

    # Support
    _rule(_GET, r"/api/admin/stats/statistics/support", "admin.support"),
    _rule(_GET, r"/api/admin/support(?:/.*)?", "admin.support"),
    _rule("POST", r"/api/admin/support/tickets/[^/]+/messages", "admin.support.reply"),
    _rule("POST", r"/api/admin/support/tickets/[^/]+/close", "admin.support.close"),

    # Analytics
    _rule(_GET, r"/api/admin/stats(?:/.*)?", "admin.analytics"),
)


def required_permission(method: str, path: str) -> str | None:
    normalized = path.rstrip("/") or "/"
    for rule in ADMIN_ROUTE_RULES:
        if rule.matches(method.upper(), normalized):
            return rule.permission
    return None
