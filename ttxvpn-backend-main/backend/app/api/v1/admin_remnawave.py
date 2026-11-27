from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.models import AdminIntegrationSettings, ApplicationSecret, RemnawaveSettings
from app.services import remnawave, remnawave_subpage
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

router = APIRouter(prefix="/admin/remnawave", tags=["admin-remnawave"])


class AdminRemnawaveSettingsOut(BaseModel):
    subscription_page_id: UUID
    default_subscription_page_id: UUID
    is_default: bool
    remnawave_url: str | None
    api_key_configured: bool


class AdminRemnawaveSettingsUpdate(BaseModel):
    subscription_page_id: UUID | None = Field(default=None,
        description="Remnawave Subscription Page UUID; null restores the default"
    )
    remnawave_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=4096)


class AdminRemnawaveSubscriptionPage(BaseModel):
    uuid: UUID
    name: str
    view_position: int


def _settings_out(page_id: str, remnawave_url: str | None, api_key_configured: bool) -> AdminRemnawaveSettingsOut:
    try:
        parsed_id = UUID(page_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Invalid Remnawave settings",
        )
    default_id = UUID(remnawave_subpage.DEFAULT_SUBSCRIPTION_PAGE_ID)
    return AdminRemnawaveSettingsOut(
        subscription_page_id=parsed_id,
        default_subscription_page_id=default_id,
        is_default=parsed_id == default_id,
        remnawave_url=remnawave_url,
        api_key_configured=api_key_configured,
    )


@router.get("/settings", response_model=AdminRemnawaveSettingsOut, dependencies=[AdminAuth])
async def get_admin_remnawave_settings(db: AsyncSession = DB):
    page_id = await remnawave_subpage.get_subscription_page_id(db)
    integration = await db.get(AdminIntegrationSettings, 1)
    api_key = await db.get(ApplicationSecret, "remnawave_api_key")
    return _settings_out(
        page_id,
        integration.remnawave_url if integration else None,
        bool(api_key and api_key.ciphertext),
    )


@router.patch("/settings", response_model=AdminRemnawaveSettingsOut)
async def update_admin_remnawave_settings(
    body: AdminRemnawaveSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    current_page_id = await remnawave_subpage.get_subscription_page_id(db)
    page_id = (
        str(body.subscription_page_id or remnawave_subpage.DEFAULT_SUBSCRIPTION_PAGE_ID)
        if "subscription_page_id" in body.model_fields_set
        else current_page_id
    )
    previous_url = settings_url = remnawave.remnawave_url_value()
    previous_key = remnawave.remnawave_api_key_value()
    if "remnawave_url" in body.model_fields_set:
        candidate_url = (body.remnawave_url or "").strip()
        if candidate_url:
            parsed = urlsplit(candidate_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_remnawave_url")
        settings_url = candidate_url
    candidate_key = previous_key
    if "api_key" in body.model_fields_set:
        candidate_key = body.api_key or ""
    elif settings_url and previous_key and settings_url != previous_url:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="remnawave_api_key_required")
    if settings_url != previous_url or candidate_key != previous_key:
        remnawave.set_runtime_credentials(settings_url, candidate_key)
    credentials_configured = bool(settings_url and candidate_key)
    page_changed = page_id != current_page_id
    credentials_changed = settings_url != previous_url or candidate_key != previous_key
    if credentials_configured and (page_changed or credentials_changed):
        try:
            await remnawave.get_subscription_page_config(page_id)
        except remnawave.RemnawaveNotFound:
            remnawave.set_runtime_credentials(previous_url, previous_key)
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="subscription_page_not_found")
        except remnawave.RemnawaveError:
            remnawave.set_runtime_credentials(previous_url, previous_key)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    integration = await db.get(AdminIntegrationSettings, 1)
    if integration is None:
        integration = AdminIntegrationSettings(id=1)
        db.add(integration)
        await db.flush()

    if "remnawave_url" in body.model_fields_set:
        integration.remnawave_url = settings_url or None
    if "api_key" in body.model_fields_set:
        actor = await resolve_session_user(db, session)
        await set_secret(
            db, "remnawave_api_key", SecretCategory.INTEGRATIONS, candidate_key or None,
            actor_user_id=actor.id if actor else None,
        )

    row = await db.get(RemnawaveSettings, 1)
    if row is None:
        row = RemnawaveSettings(id=1, subscription_page_id=page_id)
        db.add(row)
    else:
        row.subscription_page_id = page_id

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    api_key = await db.get(ApplicationSecret, "remnawave_api_key")
    return _settings_out(
        row.subscription_page_id,
        integration.remnawave_url,
        bool(api_key and api_key.ciphertext),
    )


@router.get(
    "/subscription-pages",
    response_model=list[AdminRemnawaveSubscriptionPage],
    dependencies=[AdminAuth],
)
async def list_admin_remnawave_subscription_pages():
    try:
        pages = await remnawave.get_subscription_page_configs()
    except remnawave.RemnawaveError:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable")

    result: list[AdminRemnawaveSubscriptionPage] = []
    for page in pages:
        summary = remnawave_subpage.page_summary(page)
        if summary is None:
            continue
        try:
            result.append(AdminRemnawaveSubscriptionPage(**summary))
        except ValueError:
            continue
    return result
