# Agent Context

> Контекст сервиса, перенесённый из его AGENT.md в Stage 03. Ссылки на отдельные
> репозитории, их SYNC-файлы и каталоги развёртывания описывают состояние до
> монорепозитория и остаются историческими/переходными; текущая раскладка —
> [структура проекта](../project-structure.md).

Read `docs/bot/design-system/README.md` before changing Telegram messages, UI, or log format.

Compact project memory for `ttxvpn-bot`. `docs/bot/overview.md` and the service
docs are the public guide; this file stores only implementation context that
prevents architectural drift.

## Architecture

- The bot is a thin aiogram long-polling client. Business rules, persistence,
  subscription state, payments, and operational notification delivery belong to
  `ttxvpn-backend`.
- `services/api.py` is the only backend HTTP client and owns the shared error
  mapping (`ApiHttpError`, `ApiRateLimitError`, payment-specific errors) and
  the bot error-report transport.
- Runtime policy (heartbeat interval, and the still-validated Stars minimum
  field) comes from `GET /api/internal/bot/settings`; the public cabinet origin
  comes from `GET /api/branding`. Both are refreshed every 60 seconds. The bot
  requires these backend contracts and stops before polling when they are
  absent; no local additive defaults exist. The Stars reservation owns the
  charged amount, so the bot no longer applies `stars_min_amount` locally.

## Service Relationships

- Bot and backend communicate over the external Docker network using
  `X-Internal-Key`; the bot has no database or Remnawave access.
- `INTERNAL_API_KEY` is a required `SecretStr`; HTTP is limited to the local
  Docker backend name and loopback, while remote backend URLs require HTTPS.
- Backend sends operational, ticket, privilege, broadcast, and release
  notifications directly through Bot API. The bot only controls the user's
  `notifications_muted` preference and sends no technical Telegram messages.
- Bot `v1.2.0`+ requires a backend release newer than backend `v1.2.0`
  (`/api/maintenance`, `/api/information/visibility`, `/api/system/version`,
  `/api/system/errors`). Older backends degrade silently and drop bot error
  reports; deploy backend before the bot.
- Bot `v1.2.2`+ requires backend `v1.5.1`+ for the `url` field in
  `GET /api/information/documents`; older backends leave the Documents list
  empty. Backend builds the URL from its `ALLOWED_ORIGINS`.
- Bot `v1.3.0`+ supports Moxin `sbp`/`crypto` rows from the bot payment
  catalog (backend `v1.7.0`+) and the `processing` check status (backend
  `v1.8.0`+). Older backends never return these values, so nothing breaks.
- Bot `v1.4.0`+ targets backend `v1.10.0`+ (community offer routes,
  `campaign_label`, quoted Stars price, owner-bound payment check). Backend
  `v1.10.0` rejects manual checks from bot `v1.3.1` and older, so the bot is
  updated right after the backend.
- Bot `v1.5.0`+ supports Moxin labels and 2328 Pay with a backend newer than
  `v1.13.3` (migration `083`).
- Bot `v1.6.0`+ uses the 2328 Pay provider id `2328pay` (backend `v1.15.0`+,
  migration `085`, no aliases). Catalog rows with the old `pay2328` id are
  skipped, so bot and backend must be updated in the same window. Plan labels
  (`display_name`, `current_plan_display_name`) and freeze fields
  (`subscription_frozen_at/_seconds`) come from backend newer than `v1.15.0`
  (migration `086`); all are additive and optional.
- Bot `v2.2.0`+ supports Anore `sbp`/`card_mir`/`yoomoney`/`crypto` with
  backend commit `2a9a43f` (schema `108`); older catalogs simply omit Anore.
- Telegram community benefits and membership state belong to the backend. The
  bot renders discount/free-plan eligibility from `/start` and manual-check
  responses, forwards `chat_member` updates only for the configured chat, and
  sends no separate membership-status notices.
- `/start <label>` passes valid plain campaign labels to the terms-acceptance
  payload; the backend owns attribution and benefit eligibility. A payload that
  also matches the referral format is forwarded as both `campaign_label` and
  `referral_code_used`, and the backend resolves the namespace. The retired
  `c_<label>` form is neither a campaign nor a referral. Built-in `login`,
  `topup_` and `pay_` payloads keep priority.
- User commands and callback buttons are private-chat only. The private-chat
  middleware is attached to message and callback updates; the separate
  `chat_member` path remains for the configured community.

## Critical Constraints

- Runtime and tests are Docker-first; changed code requires a rebuilt image.
- Keep backend-owned notification/rate-limit/maintenance policy out of local
  bot state. User-changing flows check public maintenance status, while
  harmless navigation remains available.
- Release metadata is the fixed `__version__` in `version.py`; report it to
  `POST /api/system/version` without executing or exposing update commands.
- `services/telegram_session.py` retries one `TelegramNetworkError` for
  duplicate-safe notifications; `getUpdates`, invoice creation and one-shot
  actions keep a single attempt. A final failure is one `WARNING` with method
  and error kind, never an unhandled `ERROR` update.
- `services/backend_health.py` owns one outage state for heartbeat, settings,
  branding and API errors: `INFO` below five minutes, one `WARNING` per
  15-minute cooldown, one recovery `INFO` with duration. API records are
  deduplicated; backend-unavailable handler failures are not `ERROR`.
- `services/api.py` uses explicit health/default/payment/report timeouts and
  resets the shared session after three connector/DNS failures. `POST`/`PATCH`
  and payment creation are never retried; startup retries for 60 seconds, then
  fails closed.
- `502 payment_provider_error`/`E2023` is a provider failure: one `WARNING`
  with provider and error number, the localized provider notice, no POST retry.
- ERROR and WARNING records are buffered in `utils/error_log.py` and sent only
  to `POST /api/system/errors` with `service="bot"`; warnings use the compatible
  `warning_counts`/`warnings` payload. Bounded retry buffers report dropped
  oldest lines and never target Telegram. Log timestamps use UTC RFC 3339; user
  IDs and raw backend details are excluded. Validated `X-Error-Number` values
  are retained in safe API error logs for support.
- All user-visible text comes from `locales/*.json`, including invoice markup
  (`payment_markup`) and period buttons (`period_button`); amount-line helpers
  take `t`.
- `BOT_TOKEN`, `BOT_USERNAME`, `BACKEND_URL` and `INTERNAL_API_KEY` are required;
  no deployment-specific username or web origin fallback is allowed. Settings
  rejects placeholders and validates the token, key and backend URL. The public
  Mini App origin comes only from backend branding; backend HTTP retains its
  local allowlist.
- The root `.env.example` must cover every `config.Settings` field, and every
  field must be read by runtime code (`tests/test_configuration.py`). The root
  template is shared with other services, so the bot checks coverage of its own
  fields rather than equality with the whole file. `BOT_TOKEN`, `BOT_USERNAME`,
  `BACKEND_URL` and `INTERNAL_API_KEY` are required; support and news links are
  backend branding settings, not `.env` variables.
- No captcha exists in the bot; Telegram throttling is the only anti-spam
  layer. Terms acceptance is always required, and no user row is created
  before the bot receives explicit acceptance.
- Backend connection failures, timeouts, and 502/503/504 responses use the
  localized temporary-unavailable message; 4xx and `maintenance_active` stay
  on their separate paths.
- Every new Telegram Stars invoice is backed by `POST /api/payments/stars/reserve`;
  the invoice payload carries only the reservation, Telegram id, Stars amount
  and kind. Pre-checkout calls the backend and fails closed; legacy invoices are
  refused before the charge. A charged receipt is spooled under `state/` before
  settlement and retried until the backend answers definitively.
- Backend `min_amount_rub=0` means no minimum: the bot invents no local floor,
  shows "from N ₽" only for a positive backend value, and accepts any positive
  amount. A confirmed `400 payment_amount_below_minimum` gets its localized
  invoice error; ambiguous failures stay non-successful.
- One active long-polling process is required per `BOT_TOKEN`; Compose keeps a
  fixed `ttxvpn-bot` container name and `ttxvpn-bot` image tag, while
  Telegram 409 conflicts stop and diagnose a duplicate poller.
- Telegram `chat_member` updates must remain explicitly enabled in polling;
  Telegram delivers them only when the bot is an administrator in the chat.

## Current Implementation State

- Bot `2.3.3` adds bounded Telegram delivery retry, shared backend-outage
  diagnostics with explicit aiohttp timeouts and session reset, provider-502
  classification and a verified TLS/PQC assessment. No new backend contract;
  DEV evidence is recorded in `BOT_SYNC.md` after deployment.
- Unreleased on `main`: Telegram Stars uses reserve -> pre-checkout -> settle
  with a durable receipt spool and legacy charged-invoice delivery. RollyPay
  (`sbp`/`card_mir`/`crypto`) is available for subscription, top-up and gift
  checkouts. Campaign links use plain labels and forward campaign and referral
  together. Gift activation renders `period_id=null` from `duration_days`, and
  `gift_hold_status=gift_paused` is explained without buyer details.
- Bot `v2.1.0` adds gift checkout from the profile: only periodic plans with
  periods, the normal plan/period screens, an explicit confirmation, and
  `gift:*` payment callbacks so an expired gift screen cannot create a normal
  self-purchase. Gift requests send `is_gift`/`device_addon_quantity=0` (the
  bot has no device selector for normal purchases either); a Stars gift is
  reserved with the backend before the invoice, so the reservation owns its
  amount and terms. The buyer's plan is never changed by the bot.
- Gift codes and `gift_purchased`/`gift_activated` notifications are
  backend-owned; the bot never inserts the code and shows a forward-the-code
  success screen. `POST /api/promo/apply` now sends `confirm`; gift
  `confirmation_required` renders a change summary, and `already_used`,
  `activation_in_progress`, `revoked` have dedicated messages. A non-`gift`
  quote mode is shown as unavailable.
- Bot `v2.1.0` targets backend commit `2cef7a7` (schema `107`); DEV quote/UI
  verified, live purchase pending. `v2.2.1` maps `gift_plan_not_public` to the
  gift notice and hides non-public plans; live private-plan acceptance remains
  pending.
- Bot `v2.2.0` adds Anore checkout for subscription, top-up and gifts; labels
  come from the backend catalog, legacy `card`/`mir_card` normalize to
  `card_mir`. Live invoice acceptance awaits DEV credentials and methods.
- Moxin provider id is `moxin` (migration `101`); paths are
  `POST /api/payments/moxin/create|topup` and `check/{payment_id}`; catalog and
  history rows report `provider=moxin`, invoice errors map
  `moxin_not_configured`/`moxin_configuration_error`, and already-sent
  `datagio` buttons normalize. Live invoice/check acceptance remains pending.
- Bot `v1.12.0`+ adds canonical MIR-only methods and cisPay USDT; `v1.12.1`
  maps `payment_method_unavailable` (`E2037`, backend `v2.5.1`+) to a dedicated
  message and needs backend `0582d3b2` (in `v2.4.0`). Production is operator-owned.
- Bot `v2.2.2` maps a manual-check `status="error"` `reason` to localized
  alerts: `*_payment_amount_mismatch` advises support, and
  `provider_check_failed` reports a retryable failure; null/missing/unknown
  reasons keep the pending text (schema `109`, older backends omit the field).
- Profile menus open the web cabinet as a Telegram Mini App. Legacy
  `menu:refresh` redraws the profile and reports that the old function was
  removed; new keyboards must not emit it.
- Information menus consume backend visibility flags for News, FAQ, and
  Documents; the News button also requires the branding `news_channel_url`.
  Onboarding Terms/Privacy links remain independent.
- Public `GET /api/branding` supplies the greeting, Stars invoice titles and
  optional support/news links; `services/api.py` caches the name for 60 seconds
  and reuses the last value on errors with no cold-cache fallback. Contacts
  require validated HTTPS `t.me`/`telegram.me`; absent or invalid values hide
  the buttons, with no local env or hard-coded usernames.
- Bot `v1.9.0`+ requires the backend branding API; `v1.10.0`+ uses its
  `public_origin` for frontend links and stops before polling without a valid
  origin. Backend `v2.3.0`+ supplies the normalized HTTPS origin.
- Payment kinds in `services/payment_methods.flat_methods()`: `platega`
  (numeric method id), `heleket` (currency), keyed `moxin`, `2328pay`, `cispay`,
  `anore` and `rollypay`, and `stars`. cisPay keys are `sbp`, `card_mir`, `crypto`;
  Anore keys are `sbp`, `card_mir`, `yoomoney`, `crypto`; RollyPay keys are
  `sbp`, `card_mir`, `crypto`.
  Platega accepts only method ids `2` (`sbp`), `11` (`card_mir`) and `13`
  (`crypto`); removed `erip`/`ru_card`/`world_card` keys and ids `3`/`12`
  must not be selected or sent. Keyed callbacks are
  `pay:{provider}:m:{method_key}:{plan_id}` and
  `topup:method:{provider}:{method_key}`; creation is never retried or
  rerouted. `payment_methods.canonical_provider()` maps the legacy `pay2328`
  id and the pre-schema-101 Moxin id `datagio` from already-sent buttons
  (pay, top-up, check) to `2328pay` and `moxin`. Python identifiers keep the
  `pay2328` spelling, as in the backend.
- Catalog button labels use the operator-configured `display_name_ru` /
  `display_name_en` for the interface language (fallback: other language →
  canonical `display_name` → method key). Invoice headers keep the provider
  canonical method label (`Moxin (SBP)`, `cisPay (CARD MIR)`, `Anore (YOOMONEY)`,
  etc.). `canonical_cispay_method_key()`/`canonical_anore_method_key()` normalize
  legacy `mir_card`/`card` clicks to `card_mir`; new callbacks never emit them.
- Bot `v1.12.1` targets backend `v2.5.1` for canonical `card_mir`/`crypto`;
  older catalogs hide legacy rows while other methods work; production is
  operator-owned (`BACKEND_SYNC.md`).
- 2328 Pay supports only `method_key=crypto`; coin and network are chosen on
  the hosted checkout. The amount line shows `rub_amount` plus markup and adds
  `display_amount display_currency` only when both are present; the bot never
  estimates crypto amounts and never credits or activates on its own.
- cisPay supports separate catalog rows `sbp`, `card_mir` (MIR cards) and
  `crypto` (USDT); the selected key is sent as `payment_method` for
  subscription and top-up invoices. The amount line uses `display_amount` with
  `display_currency` (`RUB` or `USD`) so USD crypto invoices are not shown
  with `₽`; the bot reports refunded status, while backend owns settlement,
  refunds and the hosted page's network/asset choice. cisPay requires backend
  `v2.1.0` (`29587dbf`); live acceptance is operator-owned (no test mode).
- User-facing plan labels go through `utils/helpers.plan_display_name()`
  (catalog `display_name` → `name`) and `current_plan_label()`
  (`current_plan_display_name` → `current_plan_name` → `plan_none`); `name`,
  plan and period ids stay the purchase/renewal keys. HTML texts escape labels.
- Buy/change-plan catalogs pass the caller's `telegram_id` to `GET /api/plans`;
  backend resolves plan and period prices/discounts for that user. Catalog
  message rules are in `docs/bot/design-system/telegram-catalog.md`.
- Buy/change catalog pagination uses `catalog:subscribe:<page>` and
  `catalog:change:<page>`; cached prices remain scoped to language and user.
  Expired FSM reloads the catalog; `plan:<id>` and period callbacks are unchanged.
- A subscription is frozen when `subscription_frozen_at` is set (negative
  balance). `utils/helpers.frozen_notice()` renders the paused state, saved
  days and the debt to top up; profile, the plan screen, plan list and
  payment success screens use it. Backend owns freeze/resume and its messages.
- `utils/stars_payload.py` builds and parses the `s3` reservation payload
  (reservation id, Telegram id, Stars amount, kind) and still parses legacy
  `s1`/`s2`/JSON payloads for already-charged invoices.
- Invoice error texts map backend `detail` codes first
  (`handlers/payment/common.py::_INVOICE_DETAIL_KEYS`), then 502/unavailable.
- Information document links are rendered only from a backend-provided absolute
  `url`; the bot never constructs a document redirect from `slug`.
- The profile button and screen title are "Мой тариф" / "My plan". The plan
  screen renders `traffic_limit_bytes` and the planned `traffic_reset_at` for
  known `traffic_reset_mode` values (null/unknown hides the date), hides the
  subscription URL under an HTML spoiler, and names no client apps. It fetches
  `GET /api/branding/qr?data=<url>` only after "Show QR code", replaces the menu
  with the unchanged PNG, and returns via "Back"; an undeletable QR photo falls
  back to a new plan message, while a QR failure keeps the menu and shows an
  alert.
- `menu:subscribe` opens renewal of the active current plan (period choices,
  quote total, balance or live methods); `menu:change_plan` keeps the full
  catalog, and a missing current plan falls back to it. The renewal action is
  "Продлить тариф" / "Renew plan".
- `handlers/abuse.py` only serves legacy private abuse cards already delivered
  to the owner: it maps `abuse:*` callbacks (`block`, `block7`, `block30`,
  `reissue`, `dismiss`) to `POST /api/users/abuse/{id}/action`, passes
  `actor_telegram_id`, and appends the returned status/action after success.
  New `subscription_abuse` cards go to `notification_chat` through the technical
  bot as informational cards without buttons; the bot does not receive them.
  Authorization remains backend-owned.
- `ResilientDispatcher` waits for GetUpdates 429 `retry_after`, uses bounded
  1–60 second backoff, logs transient failures at `INFO`, and emits one throttled
  `ERROR` after five minutes; 409/non-retryable API errors stop with `CRITICAL`.
- Manual payment-check callbacks are bound to the payer and pass `telegram_id`;
  ownerless legacy callbacks and backend `v1.10.0`+ owner (404)/ban checks apply.
- New Telegram Stars invoices use the `s3` reservation payload;
  approved receipts still settle without a group reply, while old payloads are
  rejected before charge approval and still delivered after a charge.
- Bot `v2.3.2` handles `https://t.me/<bot>?start=login<CODE>` before
  terms/ordinary start: 8-char base36, uppercase normalization, other `login*`
  rejected locally, valid codes use the backend confirm route.
- Tests are organized by behavior: API errors, version/error reporting, service
  boundaries, catalogs/payments, gifts, maintenance, guards, callbacks,
  formatting, language and locale integrity.
- Unreleased on `main`: all `CAPTCHA_*`, `TERMS_AGREEMENT_ENABLED`,
  `STARS_MIN_AMOUNT`, `BOT_HEARTBEAT_INTERVAL_SECONDS` and `WEB_APP_URL`
  variables were removed. `/start` reads onboarding state from
  `GET /api/internal/bot/terms/{telegram_id}` and creates the user only in
  `POST /api/internal/bot/terms/accept`, preserving referral/campaign payloads
  from the original deep link. The terms gate renders backend document URLs,
  including operator-added rows, and keeps fixed `terms`/`privacy` links built
  from branding `public_origin` when the catalog is empty or hidden. Backend and
  frontend obligations are recorded in the read-only legacy
  `/opt/ttxvpn-bot/BACKEND_SYNC.md` and `/opt/ttxvpn-bot/FRONTEND_SYNC.md`
  (pre-monorepo sources; no new cross-repository SYNC files are created).

## Active Work / Known Gaps

- There is no bot admin menu. Do not add admin settings or release UI until a
  product surface requires it; backend remains the source of truth meanwhile.

## Documentation References

- Documentation map: `docs/README.md`.
- Design system (the only source of message design rules):
  `docs/bot/design-system/README.md`.
- Secret storage and rotation: `docs/security-and-secrets.md`.
- Architecture and stack: `docs/architecture.md`; module layout:
  `docs/project-structure.md`.
- Environment variables: `docs/configuration.md`; startup, update order and
  release checkout: `docs/deployment.md`.
- Backend calls for user, service and error surfaces: `docs/api.md`; payment
  calls, providers, Stars reservations and check statuses:
  `docs/api-payments.md`.
- Test commands and coverage: `docs/testing.md`; diagnostics:
  `docs/operations.md`.
- Manual production tag/SHA update and rollback: `docs/production-update.md`.
- Technical release handoff and immutable endpoint statistics:
  `docs/release-management.md`, `scripts/release_stats.py`; separate from public notes.
- Release notes and development log: see `CHANGELOG.md`.
- Local legacy contracts targeting backend: `/opt/ttxvpn-bot/BACKEND_SYNC.md`;
  targeting frontend: `/opt/ttxvpn-bot/FRONTEND_SYNC.md`; incoming bot contracts:
  `/opt/ttxvpn-backend/BOT_SYNC.md` (all read-only pre-monorepo sources).

## Memory Maintenance

- Keep `AGENT.md` within 300 lines (hard limit 500).
- Retain current facts and finalized decisions only. Chronological narratives,
  resolved incidents, duplicated README/API instructions, and generic
  engineering rules belong in Git history, `CHANGELOG.md`, or shared skills.
