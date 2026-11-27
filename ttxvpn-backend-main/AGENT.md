# Agent Context

Read `docs/design-system/README.md` before changing API, messages or logs.

## Architecture

- FastAPI backend, public prefix `/api` (no `/api/v1`); OpenAPI/Swagger/ReDoc
  disabled. Machine contract: `backend/tests/route_contract.json`.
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
- `backend` start: `scripts/preflight` → Cloudflare IPs (if enabled) →
  `alembic upgrade head` → Uvicorn `--no-proxy-headers`. `scheduler` runs only
  preflight, never migrations.
- API loops: health, pool metrics, SSE, error reporter and `payment_checker`
  (polling stops at drain; async `stop` awaits cleanup). Startup notification,
  chat check, referral reconciliation and Bedolaga sweep use advisory locks.
- `services/ephemeral_retention.py` (hourly `ephemeral_cleanup` job) owns
  retention: expired login codes/states/challenges after 24 h, login rate
  limits and ticket deliveries after 30 days, notifications and resolved abuse
  alerts after 90 days. Financial ledgers are never pruned. Root-run operator
  tooling must not create root-owned directories under `backup/` (uid 1000
  writes there; `INFRA_SYNC.md` tracks the rule).
- Log rotation sweeps orphaned dated files from any earlier day in `LOG_DIR`
  and prunes both `LOG_DIR` and the archive dir by `LOG_ROTATION_KEEP_DAYS`;
  per-file archive failures are logged and skipped, never abort the job.
- Rate limiting (`REDIS_ENABLED=true`): counters are consumed from Redis with
  fixed windows and TTL-refreshed keys (`rl:*`), telegram login codes
  (`tgcode:*`/`tgcodepoll:*`), OIDC states (`oidcstate:*`) and per-IP login
  limits follow; every operation falls back to its unchanged PostgreSQL path
  on any Redis error. Readiness never depends on Redis.

## Service Relationships

- Bot calls backend with `X-Internal-Key` and never reads PostgreSQL directly.
- Frontend uses backend JWT/admin APIs through a server-side proxy, possibly
  on another host; browser/provider access rules live in the public API
  contract. The proxy must overwrite and forward `X-Forwarded-For`/`X-Real-IP`;
  the Uvicorn access layer and the application resolver share the trusted
  proxy allowlist.
- Project branding is stored in the singleton `project_branding` row; public
  readers receive the configured name, the first valid HTTPS frontend origin
  from `ALLOWED_ORIGINS`, theme/background/accent/font appearance, and revisioned
  PNG logo and WOFF2 font paths; source URLs are fetched only during admin save.
  Bot consumption is tracked in `BOT_SYNC.md`.
- `JWT_SECRET` is a cross-service contract: frontend verifies session JWTs
  locally (HS256) with the same value. Backend signs only with the `.env`
  value (preflight: ≥32 chars, no `change_me`/`<NAME>`) and mirrors it into
  `application_secrets.jwt_secret` so rollbacks to v1.3.0–v1.3.1 keep signing.
  Never generate or rotate it on the backend alone.
- Backend calls Remnawave, payment providers (Heleket, Platega, Moxin, 2328 Pay,
  cisPay, Telegram Stars), Telegram Bot API, GitHub, Cloudflare and S3.
- Main Telegram bot (`BOT_TOKEN`, cloud only) is user-facing only. Technical
  bot (DB token) sends all service messages and is never a fallback to the main
  bot, nor the main bot a fallback to it.
- `pgbackrest` gets decrypted S3 settings from `GET /api/system/pitr-config`
  with `X-PITR-Config-Key` = `PITR_CONFIG_API_KEY` (not `INTERNAL_API_KEY`);
  only `backend` and `pgbackrest` receive that key; nginx returns `404` for it.
- PostgreSQL has no root `.env` env_file: only explicit POSTGRES/PITR runtime
  variables. Keep category encryption keys, JWT/internal/bot and PITR API keys
  out of its environment; WAL uses the sidecar-written read-only pitr_config.
- Sibling repos are read-only. Cross-session work uses git-ignored
  `FRONTEND_SYNC.md`/`BOT_SYNC.md`/`INFRA_SYNC.md` in English; remove tasks only after
  verification.
- Incoming backend contracts: `/opt/ttxvpn-frontend/BACKEND_SYNC.md` and
  `/opt/ttxvpn-bot/BACKEND_SYNC.md`; outgoing frontend and bot work: this root's
  `FRONTEND_SYNC.md` and `BOT_SYNC.md`.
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
  `app/main.py` keeps Uvicorn access lines at `token=<redacted>`. Keep it when
  changing logging or the Uvicorn launch.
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
  (`backend/scripts/preflight.py`) fails before `alembic upgrade head`, leaving
  the schema untouched.
- DB-backed secrets: technical bot, GitHub, Remnawave, S3, payment
  credentials (Moxin: DB-only, payments category), backup password, OpenID
  provider secrets.
- `.env` bootstrap exceptions: PostgreSQL, encryption keys, `BOT_TOKEN`,
  `OWNER_ID`, Telegram OIDC, `INTERNAL_API_KEY`, `JWT_SECRET`,
  `PITR_CIPHER_PASS`, `PITR_CONFIG_API_KEY`, Docker/runtime, WAL/PITR and
  local Bot API (`TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TECH_BOT_API_URL`;
  empty IDs use the Telegram Cloud API; `COMPOSE_PROFILES` controls optional
  Compose services).
- Changing the Remnawave URL never reuses the stored API key; the key must be
  sent in the same request.
- Legacy ENV import runs at startup under a transaction advisory lock (one
  worker imports, others wait). It fills
  absent DB values and replaces migration-061 defaults (webhook paths, Platega
  RU templates unless equal to the v1.2.0 `{telegram_id}` defaults, S3
  dir/region, Stars rate) only while `updated_by_user_id` is NULL. DB OpenID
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

Design system: `docs/design-system/` owns API, Telegram, localization and logs;
fix divergent code or update outdated rules in the same change set.
- Source/log style: `docs/design-system/logging-and-code-layout.md`.

## Current Implementation State

- Traffic-limit normalization: the panel models "no limit" as `0` and rejects
  `null` (`UpdateUserBodyDto` requires a number), the local model uses `NULL`.
  `remnawave.update_user(clear_traffic_limit=True)` sends `trafficLimitBytes: 0`;
  panel responses are normalized back to `NULL` (`normalize_panel_traffic_limit`)
  in provisioning, plan-config sync and plan-drift push; drift detection
  compares both through `traffic_limit_matches` (`0` equals `NULL`). Sending
  `null` previously failed every push for unlimited plans with a panel 400.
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
- Branding appearance: schema `102` adds `theme`, `background`, three accent
  colors, `font`, deferred `custom_font_data`, a revision counter and a bounded
  filename to `project_branding`; schema `103` changes the default to `Prisma VPN` and updates the exact
  previous defaults `VPN PROJECT` and `TWENTUR VPN`. Public `/api/branding` exposes the
  appearance group and a revisioned WOFF2 URL; admin font upload accepts only
  `wOF2` up to 2 MiB, stores exact bytes and atomically selects `font=custom`.
  See `docs/api.md`, `docs/admin-settings.md` and migration `102`.
- Telegram profile photo: `users.photo_url` (schema `098`) stores the OIDC
  `picture` / MiniApp `photo_url`, is exposed as nullable `photo_url` in
  `GET /api/me` and is rewritten by OIDC login and MiniApp auth only. The
  `t.me/i/userpic` link redirects to `cdn*.telesco.pe`; consumers' CSP must
  allow both hosts. See `docs/api.md`; the frontend CSP fix is tracked in
  `FRONTEND_SYNC.md`.
- Subscription abuse: hourly `subscription_abuse` compares unique IPs in
  `ABUSE_IP_WINDOW_MINUTES` with the effective device limit. One open alert per
  user is sent to the owner with ban/period/reissue/dismiss actions; admin list
  and internal bot action endpoints are in `docs/api.md`.
- Expired plans are removed after 30 days, and the Remnawave profile is set to
  `DISABLED` with all squads removed.
- Branded QR: `GET /api/branding/qr` renders rounded red modules with the cached
  project logo or geometric fallback; payment QR payloads stay base64-compatible.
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
- Remnawave provisioning never requires a pre-existing contact: users without
  `telegram_id` and without a verified OpenID email (e.g. Yandex consent
  without the email permission) get the deterministic fallback identity email
  `ttx{user_id}@<public ALLOWED_ORIGINS domain>`; a later verified email
  replaces it at the next provisioning, while a Telegram binding alone does not
  update the panel contact. `docs/openid.md` owns the details.
- cisPay supports SBP, MIR cards under the `card_mir` key, and USDT `crypto`;
  the network is chosen on the hosted page. cisPay receives the generic `CARD`
  value, so its shop must be configured to accept MIR cards only. Crypto
  invoices are denominated in RUB, verified by provider RUB source and stored
  USD amount; per-method `min_amount_rub` governs top-ups. See
  `docs/cispay-integration.md`.
- Payment-method labels are canonical English in every locale and match the
  internal key: `sbp`, `card_mir`, `crypto`, `stars`. Public methods expose
  `display_name`; both cisPay and Platega card methods are MIR-only and
  displayed as `CARD MIR`. Platega supports only SBP, MIR cards and crypto;
  international cards (`paymentMethod=12`) and ERIP (`paymentMethod=3`) are
  rejected. Providers receive their own values at the integration boundary.
  Legacy request keys `mir_card`, `ru_card` and cisPay `card` are normalized to
  `card_mir`; `world_card`, Platega `card` and `erip` are rejected. Reserved
  future labels (`GOOGLE PAY`, `APPLE PAY`, `PAYPAL`, `ALIPAY`) are not
  selectable until a provider exists. See `docs/payments.md`.
- The Moxin provider's technical ID is `moxin` (schema `101`, renamed from
  `datagio`): API paths, provider values, webhook default `/api/moxin` and
  secret names `moxin_*`; historical payments were renamed by the migration.
  The provider's legacy `datagio.finance` checkout domain stays in
  `CHECKOUT_HOSTS`; webhook signature is read from `X-Webhook-Signature` only.
  Old frontend/bot releases still call `datagio` paths and need the
  coordinated client update recorded in `FRONTEND_SYNC.md`/`BOT_SYNC.md`.
  See `docs/moxin-integration.md`.
- Plan sync, staged Remnawave snapshots, device cleanup and resilience behavior
  are documented in `docs/backend-resilience.md`,
  `docs/external-dependency-resilience.md` and `docs/devices.md`.
- Branding, admin settings, OpenID, campaigns and broadcasts are documented in
  their topic files; `docs/api.md` is the route catalog and
  `backend/tests/route_contract.json` is the machine contract.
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
- Rate limiting: counters live in Redis when enabled, but the middleware still
  opens its own DB session for policy, Turnstile and identity resolution.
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
  outage cannot eject every backend from a balancer.

## Documentation References

- Map: `docs/README.md`; architecture/stack/jobs: `docs/architecture.md`; tree: `docs/project-structure.md`.
- Start/deploy, network, proxy and server requirements: `docs/deployment.md`, `docs/deployment-network.md`, `docs/examples/nginx-backend.conf.example`, `docs/server-requirements.md`.
- Release compatibility/technical handoff/statistics: `docs/releases.md`; per-version requirements: `docs/releases-upgrades.md`; pre-v2.0.0 upgrade steps: `docs/releases-legacy-upgrades.md`; update/rollback owner: `docs/deployment.md`; current schema/head (`103`): `docs/database.md`; migration notes: `docs/database-migrations.md`.
- Backup/PITR/restore: `docs/backup-and-pitr.md`; configuration: `docs/configuration.md`; diagnostics and error numbers: `docs/operations.md`, `docs/error-codes.md`; tests: `docs/testing.md`; secrets: `docs/security-and-secrets.md`.
- API: `docs/api.md`; broadcasts: `docs/broadcasts.md`; catalog: `docs/plan-catalog.md`; admin settings/statistics: `docs/admin-settings.md`, `docs/admin-statistics.md`; bots: `docs/telegram-bots.md`.
- Binding style rules: `docs/design-system/README.md`, the sole source of design rules.
- Payments: `docs/payments.md`, `docs/cispay-integration.md`, `docs/moxin-integration.md`; promo/community: `docs/promo-codes.md`, `docs/community-discounts.md`; campaigns/OpenID: `docs/campaigns.md`, `docs/openid.md`.
- Resilience/performance: `docs/backend-resilience.md`, `docs/capacity-measurements.md`, `docs/external-dependency-resilience.md`; RoadMap: `docs/roadmap.md`; public release notes: `CHANGELOG.md`.
