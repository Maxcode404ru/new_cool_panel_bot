from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DeviceAlias,
    ExternalLogin,
    LegacyProviderIdentity,
    Payment,
    ReferralCode,
    User,
)
from app.schemas.user import UserCreate
from app.services import ban
from app.services.external_auth.providers import NormalizedIdentity
from app.services.user.referrals import (
    _is_referral_code_conflict,
    generate_unique_referral_code,
    try_bind_referral,
)


async def get_user_by_telegram_id(db: AsyncSession, telegram_id: int) -> User | None:
    result = await db.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def get_user_by_username(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(func.lower(User.username) == username.lower()))
    users = result.scalars().all()
    return users[0] if len(users) == 1 else None


async def get_user_by_external_login(db: AsyncSession, provider: str, provider_subject: str) -> User | None:
    result = await db.execute(
        select(User)
        .join(ExternalLogin, ExternalLogin.user_id == User.id)
        .where(ExternalLogin.provider == provider, ExternalLogin.provider_subject == provider_subject)
    )
    return result.scalar_one_or_none()


async def link_external_login(
    db: AsyncSession,
    user: User,
    provider: str,
    provider_subject: str,
    email: str | None = None,
    email_verified: bool = False,
    display_name: str | None = None,
    avatar_url: str | None = None,
) -> None:
    db.add(ExternalLogin(
        provider=provider, provider_subject=provider_subject, user_id=user.id,
        email=email, email_verified=email_verified, display_name=display_name,
        avatar_url=avatar_url, last_login_at=datetime.now(timezone.utc),
    ))
    await db.commit()


async def refresh_external_login(
    db: AsyncSession,
    provider: str,
    provider_subject: str,
    *,
    email: str | None,
    email_verified: bool,
    display_name: str | None,
    avatar_url: str | None,
) -> bool:
    result = await db.execute(
        select(ExternalLogin).where(
            ExternalLogin.provider == provider,
            ExternalLogin.provider_subject == provider_subject,
        )
    )
    login = result.scalar_one_or_none()
    if login is None:
        return False

    if email is not None:
        login.email = email
        login.email_verified = email_verified
    if display_name is not None:
        login.display_name = display_name
    if avatar_url is not None:
        login.avatar_url = avatar_url
    login.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    return True


async def create_user_without_login_identity(
    db: AsyncSession,
    *,
    registration_method: str | None = None,
    campaign_id: int | None = None,
    sync_remnawave: bool = True,
) -> User:
    plan_grant = None
    for attempt in range(3):
        code = await generate_unique_referral_code(db)
        user = User(
            telegram_id=None,
            referral_code=code,
            registration_method=registration_method,
        )
        db.add(user)
        try:
            await db.flush()
            db.add(ReferralCode(user_id=user.id, code=code, kind="auto"))
            if registration_method is not None:
                from app.services import campaigns

                plan_grant = await campaigns.apply_registration_campaign(
                    db,
                    user,
                    registration_method=registration_method,
                    campaign_id=campaign_id,
                )
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            if _is_referral_code_conflict(exc) and attempt < 2:
                continue
            raise
        else:
            break
    await db.refresh(user)
    if sync_remnawave and plan_grant is None:
        from app.services import remnawave_profiles

        user = await remnawave_profiles.create_initial_disabled_profile(db, user)
    return user


async def create_user_from_external_identity(
    db: AsyncSession,
    identity: NormalizedIdentity,
    *,
    campaign_id: int | None = None,
) -> User:
    user = await create_user_without_login_identity(
        db,
        registration_method=identity.provider,
        campaign_id=campaign_id,
        sync_remnawave=False,
    )
    await link_external_login(
        db, user, identity.provider, identity.provider_subject,
        email=identity.email, email_verified=identity.email_verified,
        display_name=identity.display_name, avatar_url=identity.avatar_url,
    )
    if user.current_plan_name and user.subscription_expires_at is not None:
        from app.services import campaigns
        from app.services.renewal_period import current_plan

        plan = await current_plan(db, user)
        if plan is not None:
            await campaigns.provision_registration_plan(
                db,
                user,
                campaigns.RegistrationPlanGrant(plan=plan, expires_at=user.subscription_expires_at),
            )
    else:
        from app.services import remnawave_profiles

        user = await remnawave_profiles.create_initial_disabled_profile(db, user)
    return user


_EMAIL_PROVIDER_PRIORITY = ("google", "yandex", "discord", "github")
_DISPLAY_NAME_PROVIDER_PRIORITY = (*_EMAIL_PROVIDER_PRIORITY, "telegram")


def _preferred_openid_identity(
    external_logins: Sequence[ExternalLogin], legacy_identities: Sequence[LegacyProviderIdentity]
) -> tuple[str | None, str | None]:
    by_provider = {row.provider: row for row in external_logins}
    display_name = next(
        (
            by_provider[provider].display_name
            for provider in _DISPLAY_NAME_PROVIDER_PRIORITY
            if provider in by_provider and by_provider[provider].display_name
        ),
        None,
    )

    email = next(
        (
            by_provider[provider].email
            for provider in _EMAIL_PROVIDER_PRIORITY
            if provider in by_provider
            and by_provider[provider].email
            and by_provider[provider].email_verified is True
        ),
        None,
    )
    if email is None:
        legacy_by_provider = {row.provider: row for row in legacy_identities}
        email = next(
            (
                legacy_by_provider[provider].email
                for provider in _EMAIL_PROVIDER_PRIORITY
                if provider in legacy_by_provider
                and legacy_by_provider[provider].email
                and legacy_by_provider[provider].email_verified is True
            ),
            None,
        )
    return display_name, email


async def get_preferred_openid_identities(
    db: AsyncSession, user_ids: Sequence[int]
) -> dict[int, tuple[str | None, str | None]]:
    unique_user_ids = tuple(dict.fromkeys(user_ids))
    if not unique_user_ids:
        return {}

    external_result = await db.execute(
        select(ExternalLogin).where(ExternalLogin.user_id.in_(unique_user_ids))
    )
    legacy_result = await db.execute(
        select(LegacyProviderIdentity).where(LegacyProviderIdentity.user_id.in_(unique_user_ids))
    )

    external_by_user: dict[int, list[ExternalLogin]] = {user_id: [] for user_id in unique_user_ids}
    for login in external_result.scalars().all():
        external_by_user[login.user_id].append(login)
    legacy_by_user: dict[int, list[LegacyProviderIdentity]] = {user_id: [] for user_id in unique_user_ids}
    for identity in legacy_result.scalars().all():
        legacy_by_user[identity.user_id].append(identity)

    return {
        user_id: _preferred_openid_identity(external_by_user[user_id], legacy_by_user[user_id])
        for user_id in unique_user_ids
    }


async def get_preferred_email(db: AsyncSession, user: User) -> tuple[str | None, str | None]:
    result = await db.execute(
        select(ExternalLogin).where(ExternalLogin.user_id == user.id, ExternalLogin.email_verified.is_(True))
    )
    by_provider = {row.provider: row.email for row in result.scalars().all() if row.email}
    for provider in _EMAIL_PROVIDER_PRIORITY:
        if provider in by_provider:
            return by_provider[provider], provider

    legacy_result = await db.execute(
        select(LegacyProviderIdentity).where(
            LegacyProviderIdentity.user_id == user.id, LegacyProviderIdentity.email_verified.is_(True)
        )
    )
    legacy_by_provider = {row.provider: row.email for row in legacy_result.scalars().all() if row.email}
    for provider in _EMAIL_PROVIDER_PRIORITY:
        if provider in legacy_by_provider:
            return legacy_by_provider[provider], provider

    return None, None


_SUBSCRIPTION_GRANTING_PROMO_TYPES = ("full_plan", "subscription_days")


async def user_has_subscription_history(db: AsyncSession, user: User) -> bool:
    if user.subscription_expires_at is not None:
        return True
    if user.subscription_status in ("active", "expired"):
        return True
    if user.current_plan_name is not None:
        return True
    result = await db.execute(
        select(exists().where(
            Payment.user_id == user.id,
            Payment.status == "completed",
            or_(
                Payment.payment_type == "subscription",
                and_(Payment.payment_type == "promo", Payment.promo_type.in_(_SUBSCRIPTION_GRANTING_PROMO_TYPES)),
            ),
        ))
    )
    return bool(result.scalar())


async def get_device_aliases(db: AsyncSession, user_id: int) -> dict[str, str]:
    result = await db.execute(select(DeviceAlias).where(DeviceAlias.user_id == user_id))
    return {d.hwid: d.alias for d in result.scalars().all()}


async def upsert_device_alias(db: AsyncSession, user_id: int, hwid: str, alias: str) -> None:
    result = await db.execute(
        select(DeviceAlias).where(DeviceAlias.user_id == user_id, DeviceAlias.hwid == hwid)
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.alias = alias
    else:
        db.add(DeviceAlias(user_id=user_id, hwid=hwid, alias=alias))
    await db.commit()


async def delete_device_alias(db: AsyncSession, user_id: int, hwid: str) -> None:
    result = await db.execute(
        select(DeviceAlias).where(DeviceAlias.user_id == user_id, DeviceAlias.hwid == hwid)
    )
    existing = result.scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()


class _PhotoUnset:
    __slots__ = ()

    def __repr__(self) -> str:
        return "_PHOTO_UNSET"


_PHOTO_UNSET = _PhotoUnset()


def apply_telegram_profile_fields(
    user: User,
    *,
    username: str | None,
    first_name: str | None,
    last_name: str | None,
    photo_url: object = _PHOTO_UNSET,
) -> bool:
    changed = False
    if username is not None and user.username != username:
        user.username = username
        user.remnawave_description_synced = False
        changed = True
    if first_name is not None and user.first_name != first_name:
        user.first_name = first_name
        changed = True
    if last_name is not None and user.last_name != last_name:
        user.last_name = last_name
        changed = True
    if photo_url is not _PHOTO_UNSET:
        stored_photo = photo_url if isinstance(photo_url, str) and len(photo_url) <= 512 else None
        if user.photo_url != stored_photo:
            user.photo_url = stored_photo
            changed = True
    return changed


async def get_or_create_user(
    db: AsyncSession,
    data: UserCreate,
    *,
    campaign_id: int | None = None,
    registration_method: str = "telegram",
    terms_accepted_at: datetime | None = None,
    language_code: str | None = None,
    sync_remnawave: bool = True,
) -> tuple[User, bool]:
    user = await get_user_by_telegram_id(db, data.telegram_id)
    is_new = False
    plan_grant = None

    if user:
        changed = apply_telegram_profile_fields(
            user, username=data.username, first_name=data.first_name, last_name=data.last_name
        )
        if not user.is_banned:
            active_ban = await ban.get_active_ban(db, data.telegram_id)
            if active_ban is not None:
                user.is_banned = True
                user.ban_reason = active_ban.reason
                user.ban_until = active_ban.banned_until
                changed = True
        if terms_accepted_at is not None and user.terms_accepted_at is None:
            user.terms_accepted_at = terms_accepted_at
            changed = True
        if language_code is not None and (
            user.language_code != language_code or not user.language_selected
        ):
            user.language_code = language_code
            user.language_selected = True
            changed = True
        if changed:
            await db.commit()
            await db.refresh(user)
    else:
        active_ban = await ban.get_active_ban(db, data.telegram_id)
        for attempt in range(3):
            code = await generate_unique_referral_code(db)
            user = User(
                telegram_id=data.telegram_id,
                username=data.username,
                first_name=data.first_name,
                last_name=data.last_name,
                referral_code=code,
                registration_method=registration_method,
                is_banned=active_ban is not None,
                ban_reason=active_ban.reason if active_ban else None,
                ban_until=active_ban.banned_until if active_ban else None,
                terms_accepted_at=terms_accepted_at,
                language_code=language_code if language_code is not None else "ru",
                language_selected=language_code is not None,
            )
            db.add(user)
            try:
                await db.flush()
                db.add(ReferralCode(user_id=user.id, code=code, kind="auto"))
                if active_ban is None:
                    from app.services import campaigns

                    plan_grant = await campaigns.apply_registration_campaign(
                        db,
                        user,
                        registration_method=registration_method,
                        campaign_id=campaign_id,
                        campaign_label=data.campaign_label,
                    )
                await db.commit()
            except IntegrityError as exc:
                await db.rollback()
                if _is_referral_code_conflict(exc) and attempt < 2:
                    continue
                if "telegram_id" in str(exc).lower():
                    user = await get_user_by_telegram_id(db, data.telegram_id)
                    if user is not None:
                        plan_grant = None
                        break
                raise
            else:
                is_new = True
                break
        await db.refresh(user)
        if is_new and plan_grant is not None:
            from app.services import campaigns

            await campaigns.provision_registration_plan(db, user, plan_grant)

    if data.referral_code_used:
        await try_bind_referral(db, user, data.referral_code_used)

    if is_new and sync_remnawave and plan_grant is None:
        from app.services import remnawave_profiles

        user = await remnawave_profiles.create_initial_disabled_profile(db, user)

    return user, is_new
