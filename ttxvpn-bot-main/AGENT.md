# Agent Context

Read `docs/design-system/README.md` before changing Telegram messages, UI, or log format.

Compact project memory for `ttxvpn-bot`. `README.md` and `docs/` are the public
guide; this file stores only implementation context that prevents architectural
drift.

## Architecture

- The bot is a thin aiogram long-polling client. Business rules, persistence,
  subscription state, payments, and operational notification delivery belong to
  `ttxvpn-backend`.
- `services/api.py` is the only backend HTTP client and owns the shared error
  mapping (`ApiHttpError`, `ApiRateLimitError`, payment-specific errors) and
  the bot error-report transport.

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
- Telegram community benefits and membership state belong to the backend. The
  bot renders discount/free-plan eligibility from `/start` and manual-check
  responses, forwards `chat_member` updates only for the configured chat, and
  sends no separate membership-status notices.
- `/start c_{label}` passes valid campaign labels to `POST /api/users`; the
  backend owns attribution and benefit eligibility. Referral, top-up and
  payment deep links keep their separate payload formats.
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
- ERROR and WARNING records are buffered in `utils/error_log.py` and sent only
  to `POST /api/system/errors` with `service="bot"`; warnings use the compatible
  `warning_counts`/`warnings` payload. Bounded retry buffers report dropped
  oldest lines and never target Telegram. Log timestamps use UTC RFC 3339; user
  IDs and raw backend details are excluded. Validated `X-Error-Number` values
  are retained in safe API error logs for support.
- All user-visible text comes from `locales/*.json`, including invoice markup
  (`payment_markup`) and period buttons (`period_button`); amount-line helpers
  take `t`.
- `BOT_TOKEN`, `BOT_USERNAME`, `WEB_APP_URL`, and `INTERNAL_API_KEY` are required;
  no deployment-specific username or web origin fallback is allowed. Settings
  rejects placeholders in every field, validates URLs/token and positive limits.
  The public Mini App requires HTTPS; backend HTTP retains its local allowlist.
- `.env.example` variables must equal `config.Settings` fields and every field
  must be read by runtime code (`tests/test_configuration.py`).
- Backend connection failures, timeouts, and 502/503/504 responses use the
  localized temporary-unavailable message; 4xx and `maintenance_active` stay
  on their separate paths.
- One active long-polling process is required per `BOT_TOKEN`; Compose keeps a
  fixed `ttxvpn-bot` container name and `ttxvpn-bot` image tag, while
  Telegram 409 conflicts stop and diagnose a duplicate poller.
- Telegram `chat_member` updates must remain explicitly enabled in polling;
  Telegram delivers them only when the bot is an administrator in the chat.

## Current Implementation State

- Unreleased on `main`: the Moxin technical id is renamed `datagio` → `moxin`
  to match backend migration `101` (unreleased backend commit `6374d39`).
  Bot-facing paths are `POST /api/payments/moxin/create|topup` and
  `check/{payment_id}`; catalog and history rows report `provider=moxin`;
  invoice error details are `moxin_not_configured`/`moxin_configuration_error`.
  Breaking: the bot and frontend deploy in the same maintenance window as the
  backend; already-sent `datagio` buttons normalize. Live invoice/check
  acceptance stays pending until a backend with `101` is deployed
  (`/opt/ttxvpn-backend/BOT_SYNC.md`).
- Bot `v1.12.0` adds canonical MIR-only payment methods and cisPay USDT
  (`crypto`): catalog labels come from the backend `display_name`, cisPay card
  rows use `card_mir`, and the invoice amount shows the backend
  `display_currency`. Legacy cisPay card callbacks normalize; removed Platega
  ids are rejected.
- Bot `v1.12.1` maps the backend `400 payment_method_unavailable` (`E2037`,
  backend `v2.5.1`+) and the client-side removed-id rejects to a dedicated
  removed-method message instead of the generic error.
- Bot `v1.11.0` adds traffic-reset dates, branded subscription QR, owner abuse
  actions, backend error numbers, and warning reports. Warning and error records
  are routed to separate report fields.
- Bot `v1.12.1` requires a backend release containing commit
  `0582d3b28ca700ca965539223340e3aaa76c2b98` or a compatible successor for the
  `v1.11.0` contracts; they are published in backend `v2.4.0`. Production
  deployment of the bot remains operator-owned.
- Profile menus open the web cabinet as a Telegram Mini App. Legacy
  `menu:refresh` redraws the profile and reports that the old function was
  removed; new keyboards must not emit it.
- Information menus consume backend visibility flags for News, FAQ, and
  Documents; onboarding Terms/Privacy links remain independent.
- Public `GET /api/branding` supplies the new-user greeting and Telegram Stars
  invoice titles; `services/api.py` caches the name for 60 seconds, reuses the
  last successful value on errors, and has no local fallback for a cold cache.
- Bot `v1.10.0` also uses the optional `public_origin` from this response for
  public frontend links. It refreshes the branding cache at startup and once
  per minute; absent/invalid origin falls back to the origin from `WEB_APP_URL`.
  Backend `v2.3.0` supplies the normalized first HTTPS `ALLOWED_ORIGINS` entry;
  production deployment of that backend remains operator-owned.
- Bot `v1.9.0` requires a backend release containing commit
  `02aa0261aa6a0d4abaae816e9236b87e858eec1c` and migration `089` for that API;
  deploy and verify the backend before this bot version.
- Heleket invoice screens hide a missing `crypto_amount` and keep the RUB
  amount plus markup visible.
- Payment kinds in `services/payment_methods.flat_methods()`: `platega`
  (numeric method id), `heleket` (currency), keyed `moxin`, `2328pay` and
  `cispay`, and `stars`. cisPay keys are `sbp`, `card_mir` and `crypto`.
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
  canonical method label (`Moxin (SBP)`, `cisPay (CARD MIR)`, etc.).
  `payment_methods.canonical_cispay_method_key()` normalizes legacy `mir_card`
  and `card` clicks to `card_mir`; new callbacks never emit those legacy keys.
- Bot `v1.12.1` targets the backend containing commit `b485c89` (schema `097`)
  for canonical `card_mir`/`crypto` rows; it is published in backend `v2.5.0`
  with patch `v2.5.1` recommended (DEV-verified, production deployment pending
  in `BACKEND_SYNC.md`). With older catalogs, rows that still use `mir_card`
  or removed Platega keys are hidden while the remaining methods continue to
  work; production deployment remains operator-owned.
- `datagio` is displayed to users as Moxin. The technical id is `moxin`
  (backend migration `101`, previously `datagio`) in catalog rows, API paths,
  callbacks and payment checks. Buttons from already-sent messages that still
  carry `datagio` are normalized to `moxin` on pay, top-up and check clicks;
  invoice labels say Moxin, with canonical method labels
  (`SBP`, `CRYPTO`).
- 2328 Pay supports only `method_key=crypto`; coin and network are chosen on
  the hosted checkout. The amount line shows `rub_amount` plus markup and adds
  `display_amount display_currency` only when both are present; the bot never
  estimates crypto amounts and never credits or activates on its own.
- cisPay supports separate catalog rows `sbp`, `card_mir` (MIR cards) and
  `crypto` (USDT); the selected key is sent as `payment_method` for
  subscription and top-up invoices. The amount line uses `display_amount` with
  `display_currency` (`RUB` or `USD`) so USD crypto invoices are not shown
  with `₽`; the bot reports refunded status, while backend owns settlement,
  refunds and the hosted page's network/asset choice.
- Bot `v1.8.0` adds cisPay, requiring backend `v2.1.0` at
  `29587dbf101423cdd1700a1ebdd5fbd58e66b31b`; backend `v2.0.0` lacks these
  routes. With cisPay disabled, previous backend compatibility is preserved.
  Before migration `088`, deploy compatible clients first, then backend;
  enable cisPay only after both bot and backend are updated. Live payment
  acceptance remains operator-owned; cisPay has no test mode.
- User-facing plan labels go through `utils/helpers.plan_display_name()`
  (catalog `display_name` → `name`) and `current_plan_label()`
  (`current_plan_display_name` → `current_plan_name` → `plan_none`); `name`,
  plan and period ids stay the purchase/renewal keys. HTML texts escape labels.
- Buy/change-plan catalogs pass the caller's `telegram_id` to `GET /api/plans`;
  backend resolves plan and period prices/discounts for that user. Catalog
  message rules are in `docs/design-system/telegram-catalog.md`.
- Bot `v1.8.0` is the confirmed compatible version required before backend
  `v2.0.0` removes `white_lists_enabled` in migration `088`, together with a
  compatible frontend. Backend `v1.17.1` remains usable during the transition
  with generic prices. Bot `v1.9.0` also ignores that field but requires the
  backend branding API and migration `089`, so deploy it after that backend
  release.
- Buy/change catalog pagination uses `catalog:subscribe:<page>` and
  `catalog:change:<page>`; cached prices remain scoped to language and user.
  Expired FSM reloads the catalog; `plan:<id>` and period callbacks are unchanged.
- A subscription is frozen when `subscription_frozen_at` is set (negative
  balance). `utils/helpers.frozen_notice()` renders the paused state, saved
  days and the debt to top up; profile, the plan screen, plan list and
  payment success screens use it. Backend owns freeze/resume and its messages.
- `utils/stars_payload.py` stores the quote's tariff price and discount code in
  the Stars invoice payload, and still parses legacy JSON invoice payloads.
- Invoice error texts map backend `detail` codes first
  (`handlers/payment/common.py::_INVOICE_DETAIL_KEYS`), then 502/unavailable.
- Information document links are rendered only from a backend-provided absolute
  `url`; the bot never constructs a document redirect from `slug`.
- The profile button and screen title are "Мой тариф" / "My plan". The plan
  screen renders `traffic_limit_bytes` and the planned `traffic_reset_at` for
  known `traffic_reset_mode` values (null/unknown hides the date), hides the
  subscription URL under an HTML spoiler, and names no client apps. It fetches
  `GET /api/branding/qr?data=<url>` only after "Show QR code", replaces the menu
  with the unchanged PNG, and returns via "Back"; a QR failure keeps the menu
  and shows an alert.
- `handlers/abuse.py` maps backend alert callbacks (`block`, `block7`,
  `block30`, `reissue`, `dismiss`) to `POST /api/users/abuse/{id}/action`,
  passes `actor_telegram_id`, and replaces the card with the returned
  status/action after success. Authorization remains backend-owned.
- `ResilientDispatcher` waits for Telegram's `retry_after` on GetUpdates 429
  and uses bounded 1–60 second backoff for transient polling failures.
- Manual payment-check callbacks are bound to the payer and pass `telegram_id`
  to the backend; ownerless legacy callbacks are rejected. Backend `v1.10.0`+
  requires `telegram_id` and enforces owner (404) and ban checks.
- New Telegram Stars invoices use the current private-flow payload version.
  Already approved receipts are still settled without a group reply, while old
  invoice payloads are rejected before charge approval.
- Tests are organized by behavior/function: API errors, version reporting,
  error reporting, service boundaries, plan/payment catalogs, captcha state, maintenance,
  payment methods/errors, Stars pre-checkout, access guards, callback routing,
  formatting, language resolution, and locale integrity.

## Active Work / Known Gaps

- There is no bot admin menu. Do not add admin settings or release UI until a
  product surface requires it; backend remains the source of truth meanwhile.

## Documentation References

- Documentation map: `docs/README.md`.
- Design system (the only source of message design rules):
  `docs/design-system/README.md`.
- Secret storage and rotation: `docs/security-and-secrets.md`.
- Architecture and stack: `docs/architecture.md`; module layout:
  `docs/project-structure.md`.
- Environment variables: `docs/configuration.md`; startup, update order and
  release checkout: `docs/deployment.md`.
- Backend calls, Moxin, 2328 Pay, cisPay flows and check statuses: `docs/api.md`.
- Test commands and coverage: `docs/testing.md`; diagnostics:
  `docs/operations.md`.
- Manual production tag/SHA update and rollback: `docs/production-update.md`.
- Technical release handoff and immutable endpoint statistics:
  `docs/release-management.md`, `scripts/release_stats.py`; separate from public notes.
- Release notes and development log: see `CHANGELOG.md`.
- Local contracts targeting backend: `BACKEND_SYNC.md`; incoming bot contracts:
  `/opt/ttxvpn-backend/BOT_SYNC.md`.

## Memory Maintenance

- Keep `AGENT.md` within 300 lines (hard limit 500).
- Retain current facts and finalized decisions only. Chronological narratives,
  resolved incidents, duplicated README/API instructions, and generic
  engineering rules belong in Git history, `CHANGELOG.md`, or shared skills.
