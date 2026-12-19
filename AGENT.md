# Agent Context

Project memory for the TWENTUR VPN monorepo. Read `README.md` for navigation.
Before changing UI, API, Telegram messages, localization or logs, read
`docs/design-system/README.md` and the owning service design rules immediately
after this title.

## Architecture

- One repository, three services on `main`: `services/frontend` (stateless
  Next.js App Router + same-origin BFF), `services/backend` (FastAPI, public
  prefix `/api`, no `/api/v1`, OpenAPI/Swagger/ReDoc disabled) and
  `services/bot` (thin aiogram long-polling client). PostgreSQL 18 plus
  PITR/pgBackRest live in `infrastructure/postgres`.
- PostgreSQL is the durable source of truth for users, payments,
  subscriptions, settings, durable jobs and sync state. The frontend owns no
  database, session store or persistent application cache. The bot owns no
  business state.
- One Docker Compose project `ttxvpn` on external network `ttxvpn-network`;
  existing container names stay `ttxvpn-{service}` (database role
  `ttxvpn-database`, Redis `ttxvpn-redis`, backend `ttxvpn-backend`,
  scheduler `ttxvpn-scheduler`, bot `ttxvpn-bot`, frontend
  `ttxvpn-frontend`). Do not rename containers, ports, volumes or networks in
  this migration. Root `docker-compose.yml` is the only runtime manifest;
  each container receives an explicit environment allowlist, never the whole
  root `.env`.
- Remnawave, payment providers, Telegram Bot API, GitHub, Cloudflare and S3
  are external integrations. Remnawave and Telegram use separate
  loop-scoped HTTP pools (32 connections, 16 keep-alive) closed on shutdown.
- Redis (Valkey) is auxiliary only: rate-limit counters, Telegram login codes
  and OIDC states when `REDIS_ENABLED=true`; every operation falls back to its
  unchanged PostgreSQL path on Redis error. Redis is never the authoritative
  payment/subscription store.
- Backend starts with preflight, optional Cloudflare IPs, Alembic upgrade and
  Uvicorn `--no-proxy-headers`; the single scheduler instance runs preflight
  but never migrations. APScheduler runs only in `scheduler`; API workers
  never start it; never scale `scheduler`.
- Current backend schema head is `128`; migrations `001`–`127` (especially
  `124` and `127`) are immutable and already applied on DEV, and `128` is the
  additive Remnawave merge-cleanup table. Never rewrite published migrations.
- Project version is `1.0.0` from the root `VERSION` file only. Service
  mirrors are generated and checked by `scripts/release/version.py`; backend
  reads a baked `APP_VERSION` constant and the environment cannot override
  it. `v1.0.0` is not released (no tag or GitHub Release); Stage 09 publishes
  only private DEV/candidate images. See `docs/releases.md`.
- CI/CD: `.github/workflows/ci.yml` is the only workflow (push `main`, pull
  requests), CI-only with exactly eight jobs. Publish and the candidate manifest
  run only on `main` after every gate; PRs never get secrets or publish. Images
  live in private `ghcr.io/mxlxtxff/ttxvpn-*` as immutable `git-<64hex>` tags
  (frontend DEV flavor `-dev`), never `latest` for deployment. CI has no deploy
  job, environment, SSH runner or DEV secrets; workflow checks/tests reject
  their return. Manual `--plan`/`--once` use a completed/success run, strict
  manifest and DEV fingerprint, host lock, no-op health, backup/restore proof
  and rollback; `--status`/`--rollback`/`--resolve-unsafe` use local state and
  images only; downloaded artifacts are data, never shell. State lives in
  protected ignored `/opt/ttxvpn/.deploy`; GitHub `dev` environment/old enable
  settings are unused and not deleted; `ttxvpn-dev-deploy` deferred to `docs/roadmap.md`; runbook `docs/ci-cd.md`.

## Service Relationships

- Bot calls backend with `X-Internal-Key` and never reads PostgreSQL
  directly. Frontend uses backend JWT/admin APIs through a server-side proxy;
  browser code calls same-origin `/api/**` and never receives the backend
  Bearer token or `INTERNAL_API_KEY`.
- `JWT_SECRET` is a cross-service contract: the frontend verifies session
  JWTs locally (HS256) with the same value the backend uses to sign. Never
  rotate or generate it in one service alone.
- Backend is the upstream owner of the `/api` contract and business rules.
  Frontend owns its interface and local design rules; bot owns its Telegram
  presentation.
- Admin authorization: `OWNER_ID` has `*` and is immutable; employees in
  `admin_employees` use role presets or custom permissions checked by
  `services/admin_permissions.py` on every request (fail-closed route rules,
  optional Partner campaign scope).
- The proxy must overwrite and forward `X-Forwarded-For`/`X-Real-IP`; the
  Uvicorn access layer and the application resolver share the trusted proxy
  allowlist (`TRUSTED_PROXY_NETWORKS`). Mini App context is trusted only from a
  non-Cloudflare hop inside that allowlist.
- `pgbackrest` receives decrypted S3 settings from
  `GET /api/system/pitr-config` with `X-PITR-Config-Key`
  (`PITR_CONFIG_API_KEY`, not `INTERNAL_API_KEY`); only backend and
  pgbackrest receive it.
- Old repositories and directories `/opt/ttxvpn-{backend,frontend,bot}` are
  read-only reserve sources. Cross-service `*_SYNC.md` contracts stay
  local-only and are not published; new cross-repository SYNC files for the
  three services are not needed. TTXWEB and external infrastructure remain
  separate projects.
- Production update order is backend -> bot -> frontend; a published release
  does not prove deployment. The live DEV cutover was completed in Stage 07 on
  2026-12-17 from SHA
  `faa44aa0deeba35b31ca75b33af4ec4133308ccfc82dca16db9db659fe478490`;
  Stage 08 later updated backend, scheduler and bot on DEV from
  `c907d7a3786b167c77e93e82e2d717636fc62909c743ed7129440e591bbfddce`
  (frontend unchanged). PROD remains human-operated and separate.

## Critical Constraints

- Never change historical migrations, `services/backend/tests/route_contract.json`,
  dependency manifests or lockfiles during a structural task; preserve
  executable bits.
- Secrets: never commit, log or return them. Admin secret fields are
  write-only (omitted = unchanged, empty = clear; responses expose only
  `*_configured`). Integration secrets are AES-256-GCM in
  `application_secrets`; the six `APP_ENCRYPTION_KEY_*` values are mandatory
  and preflight fails before `alembic upgrade head`. Real `.env` files stay
  local; only `.env.example` templates are tracked.
- Transactions: never hold a SQLAlchemy transaction while waiting for
  Remnawave, GitHub, Telegram, payment APIs or an SSE stream. Money and
  entitlements come from the payment row snapshot at invoice time, not
  mutable user state. New background work must be bounded, restartable,
  idempotent and multi-process safe.
- SSE: authorize through short-lived DB sessions closed before streaming;
  stream only through `sse.event_stream`; keep access-log redaction of
  `?token=` and branded QR query strings.
- Payments: backend quote endpoints own payable prices; never submit a
  frontend-calculated price. Invoices reserve before provider calls, retain
  uncertain outcomes for reconciliation and never auto-create duplicates.
  Confirmed provider minimum rejection maps only to
  `payment_amount_below_minimum`; legacy `min_amount_rub` is `0` and ignored.
- RBAC: enforce authorization server-side at the resource boundary; never
  rely on hidden UI, route obscurity or client claims. Admin pages repeat the
  permission guard; `/admin/**` without `admin` answers HTTP 404 in the
  frontend while admin API denials stay JSON 403.
- Frontend: no Next.js Server Actions (`src/proxy.ts` rejects them). Turnstile
  gating lives in the cabinet layout/login provider, never the root layout.
  Build and runtime config share `scripts/env-config.mjs`; `NEXT_PUBLIC_*`
  values are public build-time values, secrets are runtime-only.
- Bot: one long-polling process per `BOT_TOKEN`; Telegram 409 conflicts stop
  the duplicate poller. All user-visible text comes from `locales/*.json`.
  Error/warning records go only to `POST /api/system/errors` with
  `service="bot"`, never to Telegram. `chat_member` updates stay enabled.
- Backups/PITR: recovery backups capture the running backend source plus
  deployment inputs (`docker-compose.yml`, `README.md`, `postgres/`, `docs/`)
  from `/run/backup-deployment`; `PITR_CIPHER_PASS` is separate from the dump
  password and immutable after `stanza-create`. Never reset production
  volumes.
- Network trust: forwarded headers are trusted only from
  `TRUSTED_PROXY_NETWORKS`; `CLOUDFLARE_PROXY_ENABLED=true` adds Cloudflare
  ranges at startup. Keep Docker private ranges when nginx fronts the
  container.
- Runtime budget defaults: `BACKEND_WORKERS=1`, keep-alive 75 s (above nginx
  60 s), `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=30`, `WORKER_LOCK_POOL_SIZE=8`,
  `POSTGRES_MAX_CONNECTIONS=300`. Recalculate the startup connection budget
  across replicas before raising workers or pools.
- Releases boot on the preceding state: new ENV needs safe defaults except
  mandatory encryption keys; migrations use expand/backfill/contract; an
  unknown schema revision prevents startup; destructive downgrades require a
  verified backup.
- Version lineage: only root `VERSION` is edited, then
  `python3 scripts/release/version.py --write`; `--check` must pass. Compare
  service versions with releases only within one major lineage; the old
  2.x/3.x service lines are legacy/transition, never newer or older than 1.x.
- Update tracking has one project source (`MXLXTXFF/ttxvpn`) and one stable
  release feed. `update_command` is always null; never reintroduce executable
  update commands from the database or GitHub payloads. Legacy queued
  notifications are skipped, not replayed.

## Current Implementation State

- Git object format is SHA-256 after Stage 03A. The accepted 1200-commit SHA-1
  `main` was converted, verified and published; SHA-1 history stays in
  `MXLXTXFF/ttxvpn-sha1-archive`. Active maps: `docs/history/commit-mapping.jsonl`
  and `docs/history/sha256-mapping.jsonl` (checkpoint
  `fbba840d6872835119db17cadc236a383dc9b30f893091238c668329f1d5ab23`). No SHA-1
  objects/refs belong in the active database; full SHA is never truncated to 40.
- Stage 05 prepared the unified run configuration: root `docker-compose.yml`
  (`name: ttxvpn`), root `.env.example` (tracked) and local `.env` (0600,
  ignored), selective allowlists, external data volumes/networks, the
  `ttxvpn_bot_state` Stars spool volume and the fixed Valkey command.
- Stage 07 (2026-12-17) switched live DEV to that root manifest on the
  original PostgreSQL volume/identity, upgraded `127 -> 128`, normalized update
  tracking and verified one backend/scheduler/bot/frontend with a real bot
  heartbeat; backup restored on disposable PostgreSQL, rollback images/tags/
  old checkouts/protected backups remain outside Git. `v1.0.0` is unreleased.
- Stage 09 (2026-12-17) added GitHub Actions CI, private GHCR candidates with
  immutable digests, the validated manifest and DEV deployment tooling; not a
  release (no tag, GitHub Release, public package or PROD deployment).
- Stage 09B added the Remnawave backup-sync freshness recheck under locks,
  artifact/DEV-fingerprint hardening, protected `.deploy` state and temporary
  GHCR auth. Stage 09C removed the CI `deploy-dev` job, restricted SSH
  handler/runner and current-run mode, keeping strict manifest/no-op health/
  host lock/state/rollback for the manual CLI. The owner read-only
  `ttxvpn-deploy` Deploy Key is for SSH Git fetch/pull, not host/GHCR access;
  `ttxvpn-dev-deploy` is deferred to `docs/roadmap.md`; push stays HTTPS.
  Details: `docs/ci-cd.md`.
- Stage 08 (2026-12-17) completed internal functional acceptance: legacy
  pre-monorepo 2.x/3.x versions classified honestly, corrupt Stars spool
  quarantined without overwrite, isolated suites green. Live authenticated
  cabinet/admin, real providers, release token, S3/PITR, PQC/CDN, edge nginx
  and TTXWEB acceptance remain operator-owned.
- Backend schema `128`; migration `124` adds the autopay device/dispatch
  snapshot, `127` resolves legacy campaign/referral code conflicts in favor of
  campaigns, and `128` adds `remnawave_profile_cleanup_jobs`. Migrations
  `124` and `127` are published/DEV-applied and must stay byte-identical.
- Stage 04/04A implemented internal consumer contracts (bot Stars reserve/
  settle, provider minimum, gift holds, RollyPay, campaign labels; frontend
  RollyPay/staff RBAC), durable fenced secondary-profile cleanup
  (`remnawave_profile_cleanup_jobs`) and fail-closed payment catalog/dispatch;
  live authenticated/provider acceptance and external handoffs remain pending.
- Stage 06 unified the version line and release tooling: root `VERSION`,
  checked mirrors, `CHANGELOG.md`, `docs/releases.md` and one update feed;
  legacy rows normalized without migration. Nothing was released or deployed.
  Pre-monorepo 2.x/3.x service lines are legacy and never SemVer-compared to 1.x.

## Active Work / Known Gaps

- Open migration work is tracked in the ignored local `goal-plan.md` and in
  the read-only SYNC contracts of the old repositories; the full inventory
  and reviewer notes are preserved there for follow-up stages.
- Stage 04 reconciled the seven read-only SYNC files (41 unique Task IDs):
  internal consumer contracts are implemented and locally tested; live
  acceptance still needs authenticated DEV sessions, real provider credentials
  or operator-controlled infrastructure and stays recorded in the ignored plan.
  External/operator handoffs remain open: `INFRA-20261204-001` edge nginx
  subscription URL access-log redaction, `INFRA-20261204-002` and
  `FRONTEND-20261204-002` PQC/CDN, Moxin merchant callback,
  `INFRA-20261211-001` named-volume backup/deploy tooling, HTTP/2/default nginx
  page/multi-image ingress, TTXWEB cross-linking and other legacy items in the
  original contracts. Implemented-but-unverified records are not accepted
  without evidence.
- Migration `124` preflight is an explicit read-only deployment step:
  `services/backend/scripts/preflight_migration_124.py`, documented
  authoritatively in `docs/backend/deployment.md` and linked from
  `docs/backend/releases-upgrades.md` (isolated verified target checkout,
  `run --no-deps --build`, stop all writers, repeat before checkout/backup/start,
  stop on 1/2). It mirrors the migration guard and fails closed on blocking
  autopay statuses, missing required table, unexpected revision or read/access/
  connection error; Stage 05/06/09/11 unified Compose/GHCR must keep this
  single authoritative gate. Migration `127` is immutable (published and DEV-applied)
  with a measured synthetic one-time N+1 (synthetic 50k: 50 004 SELECTs/16.90s
  baseline vs candidate 6/0.197s; not a production benchmark); no speed-up
  migration is added.
- Stage 05 delivered the bot Stars spool volume (`ttxvpn_bot_state`, uid 1000,
  isolated recreate check), the unified root env/Compose with selective secret
  delivery, external data volumes/networks, the Valkey maxmemory fix and
  backup/PITR checks on disposable resources. Stage 07 completed the cutover:
  the live bot had no `/app/state`, so a new empty `ttxvpn_bot_state` volume
  was created after proving it absent; any future spool transfer keeps the
  documented snapshot/checksum/UID procedure.
- Backend known gaps: no production load measurements, no durable scheduler
  job-progress probe, PITR enable path not re-verified on real S3/MinIO, no
  scheduled restore drills, no transaction/worker-failure metrics. Frontend:
  pending live acceptance for backups, payments, OAuth and new contracts.
  Bot: no admin menu; backend remains the source of truth.

## Key Decisions

- One backend and one PostgreSQL on a dedicated host for now (~1 000 users);
  multi-host/HA/Kubernetes are roadmap items waiting on measured load.
- Redis (Valkey 9) is the auxiliary ephemeral store behind `REDIS_ENABLED`
  (default false) with per-operation PostgreSQL fallback; SSE fan-out stays on
  `LISTEN/NOTIFY` until a measured need.
- Keyset pagination for API lists is not implemented (measured worst case far
  below the latency gate); revisit near 1 000 000 users.
- Readiness never depends on external providers; the first bot heartbeat
  after startup is the only internal readiness prerequisite.
- No scheduled PITR restore drill; daily `check` + `verify` only.
- Monorepo migration keeps existing container names, ports and volume
  identity; old repositories stay as backups until the migration completes.

## Working Rules

- One coordinating agent, one working copy on `main`, no extra branches or
  worktrees. Subagents get disjoint write scopes; only the coordinator writes
  `goal-plan.md`/`*_SYNC.md`, integrates, commits and pushes.
- Earlier stages established the structural (03), history-only (03A), contract
  (04/04A) and unified configuration (05) baseline. Stage 06 changes only
  versioning, update tracking, documentation and their tests: no dependency,
  Alembic, runtime, Compose or `.env` change, no DEV restart, no production
  action. Historical SHA-1 identifiers in accepted snapshots stay unchanged.
- Mandatory checks for the current stage: `git diff --check`, file modes and
  full move map; migrations/lockfiles/route contract unchanged; Markdown link
  check; Docker contexts and isolated builds; frontend tests/typecheck/build;
  backend and bot pytest collection and safe suites; Compose static
  validation; history count/ancestry/`git fsck`; secret scan of new content.
- Isolated test resources only: own names, networks, volumes, ports,
  synthetic data and separate configuration; no connection to the live
  database or production endpoints; no real payments, notifications,
  Remnawave or Telegram requests; no second real bot/scheduler; no global
  Docker prune.
- DEV runs from the root manifest since Stage 07. Runtime changes require the
  documented backup/preflight/rollback runbook; preserve PostgreSQL volume
  identity and never recreate it. Tests stay isolated with synthetic data.
  Production is always operated by a human; never execute production commands.

## Documentation References

- Map: `docs/README.md`; architecture: `docs/architecture.md`; tree:
  `docs/project-structure.md`; unified configuration and deployment:
  `docs/configuration.md`, `docs/deployment.md`; CI/CD: `docs/ci-cd.md`;
  roadmap: `docs/roadmap.md`; versions, releases and update tracking:
  `docs/releases.md`; changelog: `CHANGELOG.md`.
- Backend context (moved memory, full constraints): `docs/backend/agent-context.md`;
  frontend: `docs/frontend/agent-context.md`; bot: `docs/bot/agent-context.md`.
- Design rules: `docs/design-system/README.md` indexes the three service design
  systems (`docs/{backend,frontend,bot}/design-system/`).
- History provenance and mapping: `docs/history/README.md`; historical
  changelogs: `docs/history/CHANGELOG-{backend,frontend,bot}.md`.
- Service documentation indexes: `docs/backend/README.md`,
  `docs/frontend/README.md`, `docs/bot/README.md`.
