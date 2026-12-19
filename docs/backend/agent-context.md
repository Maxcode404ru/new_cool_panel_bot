# Agent Context

> Контекст сервиса, перенесённый из его AGENT.md в Stage 03. Ссылки на отдельные
> репозитории, их SYNC-файлы и каталоги развёртывания описывают состояние до
> монорепозитория и остаются историческими/переходными; текущая раскладка —
> [структура проекта](../project-structure.md).

Read `docs/backend/design-system/README.md` before changing API, messages or logs.

## Architecture

- FastAPI backend, public prefix `/api` (no `/api/v1`); OpenAPI/Swagger/ReDoc
  disabled. Machine contract: `services/backend/tests/route_contract.json`.
- One Docker Compose project `ttxvpn` on external network `ttxvpn-network`:
  `postgres` (`ttxvpn/ttxvpn-database:18`, container `ttxvpn-database`,
  memory/WAL knobs via `POSTGRES_*` compose args), `redis`
  (`valkey/valkey:9-alpine`, container `ttxvpn-redis`, no ports, no
  persistence, `requirepass` when `REDIS_PASSWORD` is set), `backend`
  (`ttxvpn-backend:latest`), `scheduler` (`ttxvpn-scheduler:latest`,
  APScheduler, exactly one instance), `pgbackrest` (PITR sidecar, uid 70,
  `ttxvpn/ttxvpn-pgbackrest:18`), optional `telegram-bot-api` (profile
  `local-bot-api`). Container names follow `ttxvpn-{service}`; `pgbackrest`
  stays separate because it holds `PITR_CONFIG_API_KEY`.
- PostgreSQL 18 is the durable source of truth for users, payments,
  subscriptions, settings, durable jobs and sync state.
- Remnawave and Telegram use separate loop-scoped HTTP pools (32 connections,
  16 keep-alive); API and scheduler close them during shutdown. Request URL,
  credentials and operation timeouts remain dynamic.
- Production: one AMD Ryzen 5950X/128 GB host, ~1 000 users. Multi-server
  backend, external LB, PostgreSQL HA and Kubernetes are RoadMap items.
- A future second backend shares the same primary DB; never an independent
  write DB or unsynchronized changes. Redis is auxiliary only and implemented
  that way: rate-limit counters, telegram login codes and OIDC states live in
  Redis when `REDIS_ENABLED=true`, every operation falls back to the unchanged
  PostgreSQL path on any Redis error, and Redis is never the authoritative
  payment/subscription store.
- Backend starts with preflight, optional Cloudflare IPs, Alembic upgrade and
  Uvicorn `--no-proxy-headers`; scheduler runs preflight but never migrations.
- API loops include health, metrics, SSE, error reporting and `payment_checker`;
  startup notification, chat check, reconciliation and Bedolaga sweep use advisory locks.
- Hourly `ephemeral_cleanup` owns ephemeral auth, ticket and notification retention;
  financial ledgers are never pruned. See `docs/operations.md`.
- Schema `128`; `backup_worker` owns UTC log/recovery jobs, managed local/S3
  retention and delivery; `.env` is stored separately. See
  `docs/backup-and-pitr.md`.
- Rate limiting (`REDIS_ENABLED=true`): counters are consumed from Redis with
  fixed windows and TTL-refreshed keys (`rl:*`), telegram login codes
  (`tgcode:*`/`tgcodepoll:*`), OIDC states (`oidcstate:*`) and per-IP login
  limits follow; every operation falls back to its unchanged PostgreSQL path
  on any Redis error. Readiness never depends on Redis.

## Service Relationships

- Bot calls backend with `X-Internal-Key` and never reads PostgreSQL directly.
- Admin panel authorization: `OWNER_ID` has `*` and is immutable; employees in
  `admin_employees` use role presets or custom permissions checked by
  `services/admin_permissions.py` on every request (fail-closed route rules,
  optional Partner campaign scope). See `docs/staff-roles.md`.
- Remnawave profiles are snapshotted in `users.remnawave_profile_snapshot`
  (subscription path and protocol credentials), synced before DB backups, and
  restored in ascending user id order by scheduler startup/hourly gap-fill. See
  `docs/remnawave-profiles.md`.
- Frontend uses backend JWT/admin APIs through a server-side proxy, possibly
  on another host; browser/provider access rules live in the public API
  contract. The proxy must overwrite and forward `X-Forwarded-For`/`X-Real-IP`;
  the Uvicorn access layer and the application resolver share the trusted
  proxy allowlist.
- Project branding is stored in the singleton `project_branding` row; public
  readers receive the configured name, the first valid HTTPS frontend origin
  from `ALLOWED_ORIGINS`, theme/background/accent/font appearance, optional
  public Telegram support/news links, and revisioned PNG logo and WOFF2 font
  paths; source URLs are fetched only during admin save.
  Bot consumption is tracked in `BOT_SYNC.md`.
- `JWT_SECRET` is a cross-service contract: frontend verifies session JWTs
  locally (HS256) with the same value. Backend signs only with the `.env`
  value (preflight: ≥32 chars, no `change_me`/`<NAME>`) and mirrors it into
  `application_secrets.jwt_secret` so rollbacks to v1.3.0–v1.3.1 keep signing.
  Never generate or rotate it on the backend alone.
- Backend calls Remnawave, payment providers (Heleket, Platega, Moxin, 2328 Pay,
  cisPay, Anore, RollyPay, Telegram Stars), Telegram Bot API, GitHub, Cloudflare
  and S3.
- Main bot (`BOT_TOKEN`, cloud only) is user-facing; the technical bot uses a DB
  token for service messages. Neither is a fallback for the other.
- `pgbackrest` gets decrypted S3 settings from `GET /api/system/pitr-config`
  with `X-PITR-Config-Key` = `PITR_CONFIG_API_KEY` (not `INTERNAL_API_KEY`);
  only `backend` and `pgbackrest` receive that key; nginx returns `404` for it.
- PostgreSQL has no root `.env` env_file: only explicit POSTGRES/PITR runtime
  variables. Keep category encryption keys, JWT/internal/bot and PITR API keys
  out of its environment; WAL uses the sidecar-written read-only pitr_config.
- Sibling services live in this monorepo; old `/opt/ttxvpn-*` checkouts are
  read-only reserve sources holding the local-only legacy `*_SYNC.md`
  contracts (no new cross-repository SYNC files for these three services).
- Backend v2.0.0 removes `white_lists_enabled` (schema `088`). Deploy compatible
  bot (`589a824` or descendant) and frontend (`917ffff` or descendant) first;
  release publication does not establish that clients are deployed. Version
  constraints are in `docs/releases-upgrades.md`.

## Critical Constraints

Release and schema:
- Manual production runbook owner: `docs/deployment.md`; preflight precedes
  migrations, both API/scheduler writers stop before verified backup/restore.
  Preserve PostgreSQL, PITR and shared resources; no routine orphan cleanup.
- Release statistics/technical handoff: `docs/releases.md`; per-version
  compatibility: `docs/releases-upgrades.md`; both are separate from public
  `CHANGELOG.md`. Commands are operator-executed, not proof of a deployment.
- Releases boot on the preceding state; new ENV needs safe defaults except
  mandatory `APP_ENCRYPTION_KEY_*`. Migrations use expand/backfill/contract.
- Downgrade while newer code is available, then checkout old tag; unknown schema
  revision prevents startup. Never reset production volumes. Destructive
  `066`/downgrades require verified backup; see `docs/releases-upgrades.md`.

Transactions and background work:
- Never hold a SQLAlchemy transaction while waiting for Remnawave, GitHub,
  Telegram, payment APIs or an SSE stream.
- Every `select(User)...with_for_update()` adds
  `.execution_options(populate_existing=True)`; otherwise identity-map rows
  keep stale balances/counters after the lock.
- Money and entitlements come from what the payment row recorded at invoice
  time (`promo_code`, `device_addon_quantity`, `device_addon_target`), not from
  mutable user state at completion.
- Invoice creation and plan provisioning keep their business transaction
  semantics; no blind commits without an outbox design.
- New background work is bounded, restartable, idempotent and multi-process
  safe; prefer keyset pages and `FOR UPDATE SKIP LOCKED`.
- Dynamic configuration is loaded from the DB before external calls and
  refreshed after an admin update; payment/referral/merchant settings are read
  at operation time so all workers see changes immediately.
- APScheduler runs only in the one-instance `scheduler` service; API workers
  never start it. `max_instances=1` stays in code; PostgreSQL advisory locks
  remain the cross-process duplicate guard. Do not scale `scheduler`.
- Every scheduler job runs under `run_singleton(job_lock_name(name))`; the
  manual admin Remnawave sync takes the same `scheduler:remnawave_sync` lock
  and answers `already_running` while it is held.
- The scheduler process refreshes runtime settings from the DB every 60 s
  (`RUNTIME_SETTINGS_REFRESH_SECONDS`), so jobs see admin changes. Job enable
  flags, intervals and daily times are read once in `setup_scheduler`: changing
  them needs a `scheduler` restart. Its ERROR logs reach the error chat under
  the `Scheduler` category.
- Blocking work goes through `asyncio.to_thread`: in jobs `pg_dump`,
  compression, S3 boto3 calls and file cleanup (the scheduler loop also drives
  the settings refresh and every other job); in the API the Bedolaga backup
  parse on upload.

SSE:
- Long-lived SSE routes authorize through short-lived DB sessions closed
  before streaming; never attach a request-scoped DB dependency to a stream.
- Stream only through `sse.event_stream`: Uvicorn waits for open responses
  before lifespan shutdown, so an endless generator blocks `docker stop` until
  SIGKILL. The drain signal handler schedules
  `readiness.begin_drain` via `call_soon_threadsafe`; its callback
  `sse.close_streams` ends every stream. `SHUTDOWN_DRAIN_SECONDS` sleeps after
  the listener is closed.
- SSE accepts the JWT as `?token=`; `configure_access_log_redaction()` in
  `app/main.py` keeps Uvicorn access lines at `token=<redacted>` and redacts the
  whole branded QR query string to `<redacted>`. Keep it when changing logging
  or the Uvicorn launch.
- Cross-worker SSE uses PostgreSQL `LISTEN/NOTIFY`; payloads >8000 bytes are
  rejected and logged.
- `subscribe_user` keeps at most `USER_STREAM_LIMIT` (10) cabinet streams per
  user in each worker and closes the oldest one.

Secrets:
- Never commit, log or return secrets. Admin secret fields are write-only:
  omitted = unchanged, empty = clear; responses expose only `*_configured`.
- Integration secrets: AES-256-GCM in `application_secrets`, one `.env` key per
  category: `APP_ENCRYPTION_KEY_AUTH`, `_TELEGRAM`, `_PAYMENTS`, `_STORAGE`,
  `_INTEGRATIONS`, `_SESSION`. All six are mandatory; preflight
  (`services/backend/scripts/preflight.py`) fails before `alembic upgrade head`, leaving
  the schema untouched.
- DB-backed secrets: technical bot, GitHub, Remnawave, S3, payment
  credentials (Moxin: DB-only, payments category), backup password, OpenID
  provider secrets.
- `.env` bootstrap exceptions: PostgreSQL, encryption keys, non-placeholder
  `BOT_TOKEN`, numeric `OWNER_ID`, `INTERNAL_API_KEY`, `JWT_SECRET`,
  `OAUTH_REDIRECT_BASE_URL`, `PITR_CIPHER_PASS`, `PITR_CONFIG_API_KEY`,
  Docker/runtime, WAL/PITR and local Bot API (`TELEGRAM_API_ID`,
  `TELEGRAM_API_HASH`, `TECH_BOT_API_URL`; empty IDs use the Telegram Cloud
  API; `COMPOSE_PROFILES` controls optional Compose services). OAuth provider
  client IDs/secrets are not env values.
- Changing the Remnawave URL never reuses the stored API key; the key must be
  sent in the same request.
- Legacy ENV import runs at startup under a transaction advisory lock (one
  worker imports, others wait). It fills
  absent DB values and replaces migration-061 defaults (webhook paths, Platega
  RU templates unless equal to v1.2.0 defaults, Stars rate) only while the
  `updated_by_user_id` is NULL. Backup and S3 ENV values are not imported. DB OpenID
  credentials win over ENV; old OpenID ciphertexts still need
  `AUTH_PROVIDER_ENCRYPTION_KEY`.

Network trust:
- Uvicorn `--no-proxy-headers`; `ForwardedHeadersMiddleware` is outermost,
  stores the socket peer under `SOCKET_PEER_SCOPE_KEY`, then applies the
  proxy-header rewrite. `client_address` walks the chain right to left,
  inserting `CF-Connecting-IP` before a Cloudflare hop. Forwarded headers are
  trusted only from `TRUSTED_PROXY_NETWORKS` (keep Docker private ranges when
  nginx fronts the container).
- `CLOUDFLARE_PROXY_ENABLED=true` adds Cloudflare ranges fetched at startup;
  the frontend egress CIDR must still stay in `TRUSTED_PROXY_NETWORKS`.
  `CF-Ray` with the flag off logs `CONFIGURATION RISK` once per worker; the
  header alone does not prove a Cloudflare hop and never grants trust.
- Mini App context (`X-Twentur-Client-Context`) is trusted only when the hop
  that sent the client address is in `TRUSTED_PROXY_NETWORKS` and not
  Cloudflare. Host nginx forwards it only from the frontend egress IP (plus
  Cloudflare ranges in proxy mode), because the nginx Docker gateway is
  trusted and a direct caller could otherwise skip Turnstile `always`.
- Separate servers must work DNS Only and behind Cloudflare proxy. Production
  `api-vpn.twentur.net` is DNS Only since 2026-09-28 with
  `CLOUDFLARE_PROXY_ENABLED=false`; Russian home/mobile ISPs block Cloudflare,
  so the user-facing frontend domain stays off the proxy.

Runtime baseline and budget:
- Defaults: `BACKEND_WORKERS=1`, `BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS=75`
  (must exceed nginx upstream `keepalive_timeout` 60 s), `DB_POOL_SIZE=10`,
  `DB_MAX_OVERFLOW=30`, `DB_POOL_TIMEOUT_SECONDS=60`,
  `DB_POOL_RECYCLE_SECONDS=600`, `WORKER_LOCK_POOL_SIZE=8`,
  `SHUTDOWN_DRAIN_SECONDS=10`, `SHUTDOWN_GRACEFUL_TIMEOUT=60`,
  `POSTGRES_MAX_CONNECTIONS=300` (applied only on postgres start).
  `WORKER_LOCK_POOL_SIZE` is 8 so independent scheduler jobs do not serialize
  behind one held advisory-lock connection; the budget includes this pool.
- Connection budget: `(API workers + 1 scheduler) × (pool + overflow +
  max(2, WORKER_LOCK_POOL_SIZE)) + 10`; checked at startup; recalculate across
  all replicas before raising workers or pools.

Design system: `docs/backend/design-system/` owns API, Telegram, localization and logs;
fix divergent code or update outdated rules in the same change set.
- Source/log style: `docs/backend/design-system/logging-and-code-layout.md`.

## Current Implementation State

- Panel traffic limit `0` means unlimited and normalizes to local `NULL`;
  `clear_traffic_limit` sends `0` (never `null`). See `docs/backend-resilience.md`.
- OAuth callbacks use one canonical `/api/auth/{provider}/callback` builder;
  provider credentials are DB-only in `auth_provider_settings`. See `docs/openid.md`.
- Google ID tokens verify only `RS256`; the unverified header `alg` never
  selects the algorithm, and audience, issuer and nonce remain checked. PQC
  limits and evidence: `docs/post-quantum-migration.md`.
- Readiness waits once for the first bot heartbeat after start, then depends
  only on drain/PostgreSQL; startup requires `BOT_TOKEN`, `INTERNAL_API_KEY`,
  numeric `OWNER_ID`. See `docs/operations.md`.
- Remnawave 3.x node restart sends `forceRestart: true` and accepts `202`. See
  `docs/external-dependency-resilience.md`.
- Plan visibility/archived grace/30-day owner rule: see `docs/plan-catalog.md`.
- Squad locations/order (`schema 111/113`): admin CRUD and optimistic reorder,
  plans expose `locations`/`location_groups`, public `/api/flags` SVGs support
  alpha-2 and alpha-3 subdivision codes. See `docs/plan-catalog.md`.
- Branding contacts: schema `106` adds nullable
  `project_branding.support_url`/`news_channel_url`; admin PATCH accepts only
  absolute HTTPS `t.me`/`telegram.me` links without credentials, port or
  fragment, and both are exposed by public `GET /api/branding`.
- Payment method lists: unauthenticated `GET /api/payment-methods` is the
  stable public alias of `GET /api/me/balance/payment-methods`; both return
  enabled `site`/`both` methods in priority order and an empty list is valid.
  `yoomoney` is a first-class method key used by Anore and displayed as
  `YOOMONEY`; card keys remain MIR-only and canonical `card_mir`.
- Plan names are unique: `plans.name` carries `uq_plans_name` (schema `099`);
  `POST /api/admin/plans` answers `409 duplicate_plan_name`. The plan key is
  derived from the display names (`plan_key_from_names`: first non-blank
  `name_en`, else `name_ru`); create and every admin save re-derive it and,
  when it changes, rebind `users.current_plan_name` in the same transaction,
  so an admin rename never orphans subscribers. Empty/whitespace-only names
  and explicit nulls answer `422 invalid_plan_name`. Schema `100` re-derived
  existing keys once. Sync lookups by `current_plan_name` resolve the lowest
  `id` defensively; duplicates used to abort the plan-drift step with
  `MultipleResultsFound`
  (`docs/operations.md#дубликаты-имён-тарифов`).
- Traffic reset: `global_monthly` uses Remnawave `MONTH`; `billing_cycle_monthly`
  stores `users.traffic_reset_anchor_at`, uses panel `NO_RESET`, and is reset by
  the hourly `anchored_traffic_reset` job. Cabinet, bot and admin responses expose
  nullable `traffic_reset_mode` / `traffic_reset_at`. See `docs/api.md` and
  `docs/plan-catalog.md`.
- Branding appearance (`schema 102`) and revisioned custom WOFF2 font are
  exposed publicly; see `docs/admin-settings.md` and `docs/api.md`.
- Telegram profile photo: `users.photo_url` (schema `098`) stores the OIDC
  `picture` / MiniApp `photo_url`, is exposed as nullable `photo_url` in
  `GET /api/me` and is rewritten by OIDC login and MiniApp auth only. The
  `t.me/i/userpic` link redirects to `cdn*.telesco.pe`; consumers' CSP must
  allow both hosts. See `docs/api.md`; the frontend CSP fix is tracked in
  `FRONTEND_SYNC.md`.
- Subscription abuse alerts/actions: see `docs/api.md` and `docs/operations.md`.
- Expired plans are removed 30 days after the Remnawave `expireAt` (no-profile
  and locked migration use the local date); the profile becomes `DISABLED`
  without squads, archived plans keep 30 days, banned users get no reminders.
  Users with paused gift segments or open subscription delivery intents are skipped
  and panel mutations are serialized with delivery. Final user revalidation takes
  the accounting lock before locking user rows.
- The 8-hourly `subscription_expiry_notifications` job sends main-bot reminders
  5, 3 and 1 day before `subscription_expires_at` (most urgent due window, one
  per run) with a `Продлить тариф` button using callback `menu:subscribe`, and
  records `(user_id, threshold_days, expires_on)` in
  `subscription_expiry_notifications` (schema `105`); failed Telegram delivery
  is retried, renewal starts a new cycle, and `notifications_muted` only
  disables sound.
- Branded QR: `GET /api/branding/qr?theme=light|dark|auto` renders monochrome Soft
  Square blocks with a reserved central logo zone; bot requests with the internal
  key default to light, public requests use the project theme (`auto` falls back
  to light), explicit `theme` wins. Payment QR payloads stay base64-compatible.
- Logs: every record carries `service` and `error_number`; remote frontend/bot
  warnings/errors go to `frontend.log`/`bot.log` and are rotated into separate
  service bundles. Error numbers are stable `E####` codes; API bodies are
  unchanged and `X-Error-Number` is additive. See `docs/error-codes.md`.
- Entitlements: traffic follows the plan (admin override wins); devices are the
  plan/admin base plus live paid add-ons. `device_limit_max` restricts new
  purchases and renewals, not existing entitlement. See `docs/plan-catalog.md`
  and `docs/devices.md`.
- Cabinet and bot checkout share `services/user/checkout.py`; fulfillment uses
  the saved payment snapshot for price, plan and device target. See
  `docs/payments.md` and `docs/payment-disputes.md`.
- Gift checkout/promo activation/refund rules (schema `107`/`121`) are
  documented in `docs/gifts.md`; plans are non-deletable and can be disabled.
- Subscription term accounting (`schema 123`): ordered personal/gift segments,
  refund holds, `lock_accounting` ordering and `gift_hold_status` behavior are
  specified in `docs/payment-disputes.md` and `docs/gifts.md`.
- Panel delivery (`services/panel_delivery.py`, table
  `subscription_provisioning`, schema `120`): every Remnawave mutation stages a
  desired snapshot in the caller transaction, then dispatches outside it under a
  per-user session advisory lock. A newer local change overwrites the open
  snapshot and is sent after the in-flight request; stale late replies are
  repaired by sending the latest snapshot. Definitive panel rejection restores
  the coalesced operation rollback journal (when marked) and fails; a confirmed
  panel success retires only the rollback layers included in that request, so a
  later rejected merged snapshot rolls back only newer operations; ambiguous `RemnawaveUnavailable`
  or unexpected failure marks `reconciliation_required` and keeps local state
  without blind resend/refund. Prepared intents recover via payment checker;
  interrupted `dispatching` intents and ambiguous intents are fenced until an
  administrator verifies remote state via
  `/api/admin/invoice-reconciliations/subscription-deliveries`; newer desired
  state is kept in `_pending_request_snapshot` for explicit `complete`/`retry`/
  `fail` resolution. Autopay additionally
  snapshots paid devices and `panel_dispatch_started` (schema `124`), validates
  the full panel response, and never refunds/retries after dispatch started.
  Bedolaga migration stores a restorable target baseline before changing the
  user (including balance, segments, plan/device/autopay fields and added legacy
  identities) and restores it when panel delivery is definitively rejected.
- Remnawave profile lifecycle: new users get an immediate disabled minimal
  profile (empty squads, no traffic/device limits, far-future sentinel expiry);
  DB backup pre-sync pulls profile snapshots; startup/hourly restore creates
  missing profiles in ascending `id` order preserving `shortUuid`, `vlessUuid`,
  `trojanPassword`, `ssPassword`, expiry/status/limits/squads (including
  `LIMITED`/`EXPIRED`, while planless profiles always stay `DISABLED` with empty
  squads), and adopts existing panel profiles by id/username/shortUuid only
  after contact-identity validation. Restore takes the per-user panel delivery
  lock and skips open delivery intents; paid delivery adopts an owned collision.
  Admin deletion calls Remnawave outside the DB transaction; account merge
  deletes the secondary default profile and clears its identity; planless unban
  stays DISABLED. Schema `125`; see `docs/remnawave-profiles.md`.
- Campaign links for the bot are plain `{RK}` (`?start=<label>`, no `c_`
  prefix); labels beginning with `login`, `topup_`, `pay_` or `c_` are
  reserved for built-in bot payloads. Campaign labels and referral codes cannot
  collide case-insensitively: new writes serialize through a shared transaction
  advisory lock (campaign/resolve create checks, custom-code `taken`, auto-code
  generation); migration `127` resolves legacy duplicates in favor of campaigns
  and rolls the affected user back to the original auto referral code. See
  `docs/campaigns.md`.
- Staff roles (`admin_employees`, schema `126`): presets Administrator, Analyst,
  Developer, Support and Partner with granular `admin.*` permissions,
  `admin.employees` API, Partner `campaign_ids` scope, login JWT permissions
  (`is_admin=true` for employees), fail-closed route enforcement, immediate
  rejection of banned staff JWT sessions and staff-target ban/unban protection
  across single, bulk and abuse paths. See `docs/staff-roles.md`.
- Provider safety: confirmed provider minimum rejection only maps to
  `payment_amount_below_minimum`; legacy `min_amount_rub` is `0` and ignored.
  Invoices reserve before provider calls (`creating`), retain uncertain outcomes
  for reconciliation, and never auto-create a duplicate. Platega identity is
  pinned per account (schema `117`); Telegram Stars receipts are durable
  (schemas `116/118/119`), legacy unverifiable Stars charges credit the balance
  at the frozen rate or saved gift price; Heleket/2328 refund observations are
  retained read-only for admin reconciliation. Paid reused-discount external
  invoices go to `reconciliation` instead of `failed`.
- Remnawave provisioning never requires a pre-existing contact: users without
  `telegram_id` and without a verified OpenID email (e.g. Yandex consent
  without the email permission) get the deterministic fallback identity email
  `ttx{user_id}@<public ALLOWED_ORIGINS domain>`; a later verified email
  replaces it at the next provisioning, while a Telegram binding alone does not
  update the panel contact. `docs/openid.md` owns the details.
- Payment providers and canonical method labels are documented per integration:
  see `docs/payments.md`, `docs/anore-integration.md`,
  `docs/cispay-integration.md`, `docs/rollypay-integration.md` and
  `docs/moxin-integration.md`. Card methods are MIR-only (`card_mir`,
  displayed `CARD MIR`); Moxin's technical ID is `moxin` (schema `101`);
  legacy request aliases normalize to `card_mir`.
- Bot runtime contract (`bot-runtime-v1` in `GET /api/version` contracts,
  schema `103`): `GET /api/internal/bot/settings` serves
  `stars_min_amount` (1..10000) and `heartbeat_interval_seconds` (5..300)
  from the admin surface `GET/PATCH /api/admin/settings/bot`
  (`admin_bot_runtime_settings`); the stored heartbeat also drives the
  `bot_alive` alert window (×3) via `refresh_runtime_settings`, and the
  legacy ENV import seeds it from `BOT_HEARTBEAT_INTERVAL_SECONDS` only
  while `updated_by_user_id` is NULL (preflight enforces the 5..300 bounds).
  `GET /api/internal/bot/terms/{telegram_id}` reports onboarding state and
  never creates a user; `POST /api/internal/bot/terms/accept` creates the
  user with `terms_accepted_at`, language selection, referral binding and
  campaign attribution in the `get_or_create_user` creation transaction
  (repeat calls are idempotent; banned users return `is_banned`), while
  `POST /api/users` and `POST /api/users/{telegram_id}/accept-terms` keep
  their previous semantics. See `docs/api.md` and `docs/admin-settings.md`.
- Scheduler `bot_heartbeat_monitor` runs every 60 s and probes
  `GET /api/health/ready` on every run. If `service_heartbeats.bot` is older
  than three configured heartbeat intervals and backend is ready, it sends one
  error-chat alert and one recovery notice; a 300 s grace applies after
  scheduler start and after a backend outage, preventing false alerts during
  maintenance. Readiness covers drain and the database, so a live-but-unready
  backend does not produce a bot alert. State is in-process, so a scheduler
  restart can repeat one alert or lose one recovery notice; no schema change.
  See `docs/telegram-bots.md` and `docs/operations.md`.
- Website/OpenID and Mini App login consent (schema `104`): the login
  initiation routes accept only literal query `terms_accepted=true` (or JSON
  boolean `true` for Mini App) and answer `400 terms_required` before any
  state/code/user/session; consent is stored in `external_auth_states` and
  `telegram_login_codes` (Redis and PostgreSQL), successful login sets
  `users.terms_accepted_at` only when null, `mode=link` ignores consent, and
  a stored code without consent cannot create or update a user. Deployment
  order is consent-aware frontend first, enforcing backend second.
  See `docs/openid.md`, `docs/database-migrations.md`, migration `104`.
- Custom referral codes are 3–20 `[A-Z0-9]`; a new value whose lowercase form
  starts with `login` is rejected as `invalid_format`, so `/start login<CODE>`
  cannot be shadowed; codes matching a campaign label return `taken`.
  Same-code and original-code submissions stay idempotent; migration `127`
  resolves legacy campaign/referral duplicates in favor of campaigns. See
  `docs/admin-settings.md` and `docs/campaigns.md`.
- Support ticket lifecycle: the hourly `ticket_autoclose` job closes open tickets
  in bounded batches whose latest message is from an admin and is at least 72 h
  old (`closed_by=auto`); `GET /api/admin/support/pending-count` returns
  `pending_count` for open tickets whose latest message is from the user. The
  frontend indicator and `closed_by=auto` rendering are tracked in
  `FRONTEND_SYNC.md`. See `docs/api.md`.
- Plan sync, staged Remnawave snapshots, device cleanup and resilience behavior
  are documented in `docs/backend-resilience.md`,
  `docs/external-dependency-resilience.md` and `docs/devices.md`.
- Branding, admin settings, OpenID, campaigns and broadcasts are documented in
  their topic files; `docs/api.md` is the route catalog and
  `services/backend/tests/route_contract.json` is the machine contract.
- Provider-specific payment contracts, migrations, backup behavior and config
  ownership stay in their integration, database, backup and configuration
  documents. Verify implementation before recording new state here.

## Active Work / Known Gaps

- No production load measurements (RPS, SSE, job backlog); phase 0 open.
- Scheduler has no durable heartbeat/job-progress probe; startup/process/log
  checks do not prove each job completed. APScheduler success logs are suppressed.
- PITR enable path after the DB-backed S3 move is not re-verified on real
  Timeweb S3/MinIO; no scheduled restore drills.
- Payment checker and autopay scan keyset pages (500); attempts use batch inserts.
- Bulk recipients remain an O(N) ID list; Remnawave gap-fill still loads all candidates.
- Rate limiting: counters live in Redis when enabled; valid internal heartbeats
  skip the middleware DB session and the session closes outside its 1 s timeout.
- Redis Pub/Sub for SSE fan-out not started; needs a measured reason
  (primary load or the 8000-byte `pg_notify` limit).
- No transaction-duration or worker-failure metrics; no disk-pressure or
  restore-failure alerts.
- Local Bot API delivery not verified with real `api_id`/`api_hash`.
- A container stop during a manual Remnawave sync or a database backup waits
  for it (worker-lock connection, non-cancellable `pg_dump`/S3 thread) up to
  the stop timeout.
- Redis, multi-host backend + migration job, PostgreSQL HA, Kubernetes:
  planned, waiting on owner decisions (`docs/backend-resilience.md`).

## Key Decisions

- Decision: Redis (Valkey 9, dedicated container) is the auxiliary store for
  rate-limit counters and ephemeral auth state, feature-flagged
  (`REDIS_ENABLED`, default false) with PostgreSQL fallback per operation.
  Reason: removes the hottest PG upsert from every `/api/*` request and
  unbounded ephemeral tables; approved 2026-11-20 as the first slice of
  resilience phase 3. SSE fan-out stays on `LISTEN/NOTIFY` until measured need.
- Decision: one backend + one PostgreSQL on a dedicated host for now.
  Reason: ~1 000 users; multi-host waits for measured load and owner budget.
- Decision: keyset pagination for API lists not done.
  Reason: 29.8 ms worst case at 100 000 users vs 300 ms gate; would change
  cabinet/admin pagination contracts. Revisit near 1 000 000 users.
- Decision: no scheduled PITR restore drill; daily `check` + `verify` only.
  The first real PITR restore may happen during an incident; `verify`
  does not see WAL dropped on queue overflow (detected via `queue_drop`, R7).
- Decision: backend downtime sends no Telegram alert; the bot shows
  "service temporarily unavailable".
- Decision: local Bot API serves only the technical bot; it is a single
  point of failure for service messages when enabled.
- Decision: `PITR_CIPHER_PASS` is separate from the dump password and
  immutable after `stanza-create`; stored off-server.
- Decision: readiness never depends on external providers, so a Remnawave
  outage cannot eject every backend from a balancer. The first bot heartbeat
  after startup is the only internal readiness prerequisite; later heartbeat
  staleness never makes the backend unready.

## Documentation References

- Map: `docs/README.md`; architecture/stack/jobs: `docs/architecture.md`; tree: `docs/project-structure.md`.
- Start/deploy, network, proxy and server requirements: `docs/deployment.md`, `docs/deployment-network.md`, `docs/examples/nginx-backend.conf.example`, `docs/server-requirements.md`.
- Release compatibility/technical handoff/statistics: `docs/releases.md`; per-version requirements: `docs/releases-upgrades.md`; pre-v2.0.0 upgrade steps: `docs/releases-legacy-upgrades.md`; update/rollback owner: `docs/deployment.md`; current schema/head (`128`): `docs/database.md`; migration notes: `docs/database-migrations.md`.
- Backup/PITR/restore: `docs/backup-and-pitr.md`; configuration: `docs/configuration.md`; diagnostics and error numbers: `docs/operations.md`, `docs/error-codes.md`; tests: `docs/testing.md`; secrets: `docs/security-and-secrets.md`, `docs/post-quantum-migration.md`.
- API: `docs/api.md`; broadcasts: `docs/broadcasts.md`; catalog: `docs/plan-catalog.md`; admin settings/statistics: `docs/admin-settings.md`, `docs/admin-statistics.md`; bots: `docs/telegram-bots.md`.
- Staff roles/permissions: `docs/staff-roles.md`; Remnawave profile lifecycle: `docs/remnawave-profiles.md`.
- Binding style rules: `docs/backend/design-system/README.md`, the sole source of design rules.
- Payments: `docs/payments.md`, `docs/cispay-integration.md`, `docs/anore-integration.md`, `docs/moxin-integration.md`; gifts: `docs/gifts.md`; promo/community: `docs/promo-codes.md`, `docs/community-discounts.md`; campaigns/OpenID: `docs/campaigns.md`, `docs/openid.md`.
- Resilience/performance: `docs/backend-resilience.md`, `docs/capacity-measurements.md`, `docs/external-dependency-resilience.md`; RoadMap: `docs/roadmap.md`; public release notes: `CHANGELOG.md`.
