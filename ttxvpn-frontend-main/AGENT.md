# Agent Context

Project-specific memory for `ttxvpn-frontend`. Read `README.md` for public
navigation, then the relevant owner topic in `docs/`. Before UI or styling work,
read `docs/design-system/README.md` and its relevant topic.

Keep this file concise and at or below 300 lines. It records current project
context only; public behavior and implementation detail belong in `docs/`, and
release history belongs in `CHANGELOG.md`.

## Architecture

- Stateless Next.js 16 App Router over FastAPI. This service owns no database,
  session store, or persistent application cache.
- Backend-issued HS256 JWT in the `HttpOnly` `ttx_session` cookie is the source
  of authorization. The frontend verifies normalized `permissions`; `"*"`
  grants all permissions.
- `src/proxy.ts` handles locale/session gating, admin API access, attribution,
  short links, and trusted request context. Admin pages also enforce permission
  checks in their layout.
- Browser code calls same-origin `/api/**`. Frontend routes add the backend
  Bearer token server-side; browser code never receives it or `INTERNAL_API_KEY`.

## Service Ownership and Boundaries

- `/opt/ttxvpn-backend` owns persistent state, authorization, business rules,
  and the upstream `/api` contract. `/opt/ttxvpn-bot` owns Telegram login-code
  delivery, Stars invoices, payment deep links, and broadcasts.
- This repository owns its interface and `docs/design-system/`. Static assets
  load directly from `cdn.twentur.com`; project name and optional logo are
  backend-owned settings.
- Related services share the external Docker network `ttxvpn-network`.
  Sibling code, configuration, data, and runtimes are read-only. Coordinate
  required cross-service changes only through designated local contracts.
- `BACKEND_SYNC.md` holds outgoing backend requests; backend
  `/opt/ttxvpn-backend/FRONTEND_SYNC.md` holds incoming frontend work; bot
  requests are tracked in backend `BOT_SYNC.md`. These files are local-only,
  excluded from Git, and removed only after the target verifies completion.

## Critical Constraints

- Every `/api/cabinet/**` mutation must reject immediately if its
  `requireSession()` or `requireAdminSession()` guard fails.
- Build and runtime configuration share `scripts/env-config.mjs`. Keep
  `NEXT_PUBLIC_*` values public and build-time; secrets stay runtime-only.
  `docs/configuration.md` and `docs/security-and-secrets.md` own the details.
- `src/lib/api/backend-url.ts` is the sole upstream URL builder and uses `/api`,
  not `/api/v1`. Keep `BackendError.detail` as `unknown` until narrowed, and do
  not set JSON content type for `FormData`.
- Backend transport limits, GET retry behavior, upload timeouts, DNS, and
  diagnostics are owned by `docs/operations.md`. Preserve backend JSON
  statuses, including auth, maintenance, and Turnstile responses.
- Backend quote endpoints own payable prices. Never submit a frontend-calculated
  price. Provider IDs/methods and hosted invoice rules live in
  `docs/payment-providers.md`; version requirements live in
  `docs/backend-compatibility.md` and `docs/deployment.md`.
- Ticket categories remain backend-defined and fallback-safe. `SupportCenter`
  owns the support notification SSE connection; `TicketThread` consumes its
  synchronized data.
- All SSE handlers use `src/lib/event-stream-relay.ts` so disconnects abort
  upstream work and service shutdown closes active streams.
- Telegram Web App readers await `loadTelegramWebApp()`; do not add the Telegram
  script to the root layout. CSP and client request boundaries are documented
  in `docs/architecture.md` and `docs/security-and-secrets.md`.
- Turnstile widgets inject `api.js` on demand through
  `src/lib/turnstile-script-loader.ts`; do not preload or mount the script in
  the root layout. A `script_unavailable` challenge modal must stay
  dismissible so the suspended request resolves with the original response.
- Do not define Next.js Server Actions. Keep API proxy routes same-origin and
  preserve the current admin authorization boundary.
- `src/proxy.ts` rewrites `/admin/**` to `/404` with HTTP 404 for authenticated
  users without `admin`; `admin/layout.tsx` repeats the guard. Page-level
  `forbidden()`/403 is reserved for future section permissions. Admin API
  denials remain JSON 403. Keep this distinction when adding staff roles.

## Current State and Known Gaps

- Telegram/OIDC login, account linking, Mini App sessions, the cabinet, payment
  flows, support, and admin workspaces are implemented. The frontend has no
  independent business-data persistence.
- Frontend `v2.4.1` pins the coordinated window with published backend
  `v2.5.1` (`4afdc885cac50cd7fa63efe1dee6af69d3cb5d1f`, patch to `v2.5.0`
  `97d11d2d644f2c9da43f721425354958a1a948cf`), schema head `097`,
  migrations `093`–`097`. Frontend `v2.4.0`/`v2.4.1` consume backend `v2.4.0`
  contracts (`140af8e89d483dad4e728239327ad91a3f3f23e9`) for reset dates,
  branded QR, error numbers, and anti-sharing, and the `b485c89` contracts
  (canonical `card_mir`, cisPay `crypto`, public `display_name`,
  `payment_method_display`) delivered in backend `v2.5.x`. The new
  `400 payment_method_unavailable` (`E2037`) for removed Platega ids is
  unreachable through the frontend UI and needs no frontend change.
  Development backend runs `2.5.1`; the frontend development runtime runs
  `v2.4.1` with passing readiness, version-report, and startup checks. After
  the production `v2.4.1` window, the loading-robustness audit (lazy Turnstile
  script, dismissible `script_unavailable` modal, boot `noscript` hint,
  fade-up fallback reveal) is deployed on development behind `Unreleased`
  and awaits release handoff; the on-demand challenge flow is code-verified
  but not exercised against a live enabled Turnstile backend.
  `Unreleased` also ships admin-configured locale payment-method names and
  the dashboard avatar UI (`photo_url` with an optically centered
  name-initial fallback). Backend `2.5.1` on development provides the
  additive `photo_url` (schema `098`); the page CSP allows both `t.me` and
  the `*.telesco.pe` redirect target. MiniApp live acceptance for the photo
  remains recorded in `BACKEND_SYNC.md`.
  `Unreleased` also maps admin plan `409 duplicate_plan_name` and
  `422 invalid_plan_name` to localized form messages and renames the Moxin
  provider technical id `datagio` to `moxin` end to end; this requires backend
  schema `101` deployed first (DEV is at `101 (head)`).
  Production updates backend first, then frontend in the same window; the
  operator production gate remains recorded in `BACKEND_SYNC.md`.
  `Unreleased` also expands branding into theme (`auto` default / `light` /
  `dark`), background (`off` default / `starfield` / `constellation`), three
  configurable accents, and Geist Sans/Mono/Serif/Pixel or a custom WOFF2
  (CDN filenames `font/geist-{sans,mono,serif,pixel}.woff2`); missing glyphs
  fall back per character to Geist Sans (Serif/Pixel are Latin-only). The default name
  is `VPN PROJECT`; an absent logo renders the first name letter through
  `BrandMark`. The public/additive appearance fields and font upload are
  requested in `BACKEND_SYNC.md`; until that backend ships, the frontend uses
  safe defaults, maps the legacy `TWENTUR VPN` default to `VPN PROJECT`, and
  disables the admin appearance group with a compatibility notice. This
  frontend build is deployed on DEV `vpn-dev.twentur.net` (readiness `200`),
  so the new defaults are live while appearance persistence waits for the
  backend contract.
- Payment methods use canonical backend keys `sbp`, `card_mir`, `crypto`, and
  `stars`; the Moxin provider technical id is `moxin` (renamed from `datagio`
  by backend schema `101`). Public labels come from the admin-configured
  `display_name_ru`/`display_name_en` for the interface locale with
  `display_name` as the canonical fallback, and history/admin labels from
  `payment_method_display`. Do not hardcode method labels in the frontend or
  use the removed `card`, `erip`, `world_card`, `mir_card`, and `ru_card`
  selectable keys. Render invoice amounts in the backend display currency
  (`RUB`/`USD`).
- Backend error numbers are attached to the parsed error detail and forwarded
  by proxies that re-wrap errors through `apiErrorResponse`; payment, support,
  promo, quote, and abuse forms also return `error_number`. Do not display raw
  backend details or credentials in the localized error text.
- Frontend warnings are captured server-side only. Keep
  `src/lib/frontend-log-report.ts` sanitization and only send when
  `INTERNAL_API_KEY` matches backend; never add request bodies, cookies, or
  authorization headers to report lines.
- Multi-image support is runtime-disabled by default. Enable it only after the
  backend migration and both ingress limits are verified; see
  `docs/deployment.md`.
- Real OAuth, provider callbacks, and payment transactions are not proven by
  mocked frontend tests. Their required operator checks and unfinished product
  areas are recorded in `docs/roadmap.md` and `docs/payment-providers.md`.
- Do not infer production deployment from code, a release, or DEV readiness.
  Production deployment and recovery are performed by the operator.

## Documentation References

- `README.md` — purpose, quick start, and primary links.
- `docs/README.md` — complete documentation index.
- `docs/architecture.md` — service boundaries, authentication, stack, and flow.
- `docs/project-structure.md` — current directories and responsibilities.
- `docs/configuration.md` and `docs/security-and-secrets.md` — runtime/build
  values, secret ownership, and handling.
- `docs/api.md`, `docs/api/README.md`, and `docs/api-support-images.md` — proxy
  API catalog and detailed contracts.
- `docs/deployment.md`, `docs/backend-compatibility.md`, and `docs/releases.md`
  — startup, compatible versions, and release handoff.
- `docs/testing.md` and `docs/manual-testing/README.md` — automated and manual
  checks; `docs/operations.md` — service diagnosis.
- `docs/design-system/README.md` — only source of frontend design rules.
- `docs/roadmap.md` — incomplete product work; `CHANGELOG.md` — public release
  history.
