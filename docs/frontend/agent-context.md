# Agent Context

> Контекст сервиса, перенесённый из его AGENT.md в Stage 03. Ссылки на отдельные
> репозитории, их SYNC-файлы и каталоги развёртывания описывают состояние до
> монорепозитория и остаются историческими/переходными; текущая раскладка —
> [структура проекта](../project-structure.md).

Project-specific memory for `ttxvpn-frontend`. Read `docs/frontend/overview.md`
for public navigation, then the relevant owner topic in `docs/frontend/`. Before UI or styling work,
read `docs/frontend/design-system/README.md` and its relevant topic.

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
- Public SEO routes live outside `(cabinet)` and are owned by `app/page.tsx`,
  `pricing`, `features`, `locations`, `how-to-connect`, `guides`,
  `documents`, `terms`, `privacy`, `information`, `about`, `contacts`, and
  `status`. `/faq` and `/news` are auth-only (`proxy.ts` redirects anonymous
  requests to `/login`), emit `noindex, nofollow`, and are excluded from
  public routes, sitemap and landing links. `app/robots.ts` and
  `app/sitemap.ts` own crawl directives. Cabinet/admin layouts emit noindex;
  public shell pages never require a session.
- Landing pricing uses only public backend catalog entries
  (`is_public !== false`, not archived, empty `privilege_ids`), backend
  periods/prices and backend public locations/payment methods; more than 3
  plans use the arrow/drag carousel. Plan CTAs carry only `plan_id`/`period_id`
  through the safe internal `next` to `/subscription/manage`, where they are
  validated against the personal catalog and priced via backend quote with no
  auto-purchase; invalid/unavailable selection falls back to the normal catalog
  and `renew=1` is unchanged. The hero location strip stays one row: static
  when one full list fits (no duplicates/mask/animation), existing marquee on
  overflow, and one manually scrollable row under reduced motion; names stay
  in one screen-reader list and visual duplicates are hidden. Landing copy
  comes from RU/EN locales and branding tokens; `Powered by TWENTUR` is fixed
  and never replaced by the project name.
- Turnstile `always` gating lives in the cabinet layout and login provider, not
  the root layout. Public pages must not redirect to `/turnstile`.
- The public locale remains system-detected (cookie/Accept-Language) without
  `/ru`/`/en` paths; this is a documented SEO limitation in `docs/seo.md`.
- Browser code calls same-origin `/api/**`. Frontend routes add the backend
  Bearer token server-side; browser code never receives it or `INTERNAL_API_KEY`.

## Service Ownership and Boundaries

- `services/backend` owns persistent state, authorization, business rules,
  and the upstream `/api` contract. `services/bot` owns Telegram login-code
  delivery, Stars invoices, payment deep links, and broadcasts.
- This service (`services/frontend`) owns its interface,
  `docs/frontend/design-system/`, and local static
  assets in `public/assets`; project name and optional logo are backend-owned
  settings.
- Related services share the external Docker network `ttxvpn-network`.
  Sibling code, configuration, data, and runtimes are read-only. Coordinate
  required cross-service changes only through designated local contracts.
- `BACKEND_SYNC.md` holds outgoing backend requests; the read-only legacy
  `/opt/ttxvpn-backend/FRONTEND_SYNC.md` holds incoming frontend work; bot
  requests are tracked in `/opt/ttxvpn-backend/BOT_SYNC.md`. These files are
  local-only, excluded from Git, and removed only after the target verifies
  completion. No new cross-repository SYNC files are created for the three
  monorepo services.

## Critical Constraints

- Every `/api/cabinet/**` mutation must reject immediately if its
  `requireSession()` or `requireAdminSession()` guard fails.
- Build and runtime configuration share `scripts/env-config.mjs`. Keep
  `NEXT_PUBLIC_*` values public and build-time; secrets stay runtime-only.
  `docs/configuration.md` and `docs/security-and-secrets.md` own the details.
- `src/lib/api/backend-url.ts` is the sole upstream URL builder and uses `/api`,
  not `/api/v1`. Keep `BackendError.detail` as `unknown` until narrowed, and do
  not set JSON content type for `FormData`.
- Browser traffic and every `/api/**` on the public origin go to this Next.js BFF; the BFF calls the backend server-side via `BACKEND_INTERNAL_URL`. Browser auth lives only under `/api/auth/**`; canonical callbacks are `/api/auth/telegram/callback` and `/api/auth/{provider}/callback`. Payment webhooks and backend API must use a backend host, not the frontend origin; if they share it, use the documented split.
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
  script to the root layout. When the script is unavailable, Mini App auth reads
  the signed `tgWebAppData` launch value from the URL hash or Telegram's stored
  init params and lets the backend validate it. CSP and client request
  boundaries are documented in `docs/architecture.md` and
  `docs/security-and-secrets.md`.
- Turnstile widgets inject `api.js` on demand through
  `src/lib/turnstile-script-loader.ts`; do not preload or mount the script in
  the root layout. A `script_unavailable` challenge modal must stay
  dismissible so the suspended request resolves with the original response.
- Website consent is implied by continuing from the login screen: it shows a
  passive terms/privacy notice and always forwards `terms_accepted=true`. In a
  Telegram Mini App launch consent is also implicit: auto-auth starts
  immediately, no checkbox is shown, and no login-code fallback is mounted. The
  bot keeps its own explicit "Согласен" onboarding button (backend-owned). Login
  init, external init, login-code init, and webapp auth routes still reject
  missing `terms_accepted` with `400 terms_required` before any backend call or
  session cookie; no remembered-consent cookie is used. Read `ttx_ref` only
  after an access token exists; delete it only for final bind outcomes and keep
  it on transient failures.
- Do not define Next.js Server Actions. `src/proxy.ts` rejects POST requests
  carrying `Next-Action` and page-level form-urlencoded/multipart POSTs outside
  `/api/**` with `400`, while keeping API form/multipart routes same-origin and
  preserving the current admin authorization boundary.
- `src/proxy.ts` rewrites `/admin/**` to `/404` with HTTP 404 for authenticated
  users without `admin`; `admin/layout.tsx` repeats the guard. Granular section
  permissions are enforced per path in `src/proxy.ts` via
  `src/lib/admin-section-permissions.ts` and answer `/403` (HTTP 403) without
  clearing the session; admin API denials remain JSON 403. Keep this
  distinction when adding staff roles.

## Current State and Known Gaps

- The monorepo project version is `1.0.0` from the root `VERSION`
  (`package.json`/lockfile hold a checked mirror). The former frontend
  `v2.5.0` line is legacy history and is never compared with `1.x`
  (see [releases](../releases.md)). The frontend has no own database,
  migrations, or new ENV. It ships the redesigned public
  landing (reference layout adapted to branding/theme tokens, public tariff
  carousel, adaptive device FAQ answer, fixed footer `Powered by TWENTUR`,
  `/terms` and `/privacy` canonical documents, authenticated-only FAQ/news),
  local SVG/font assets, configurable branding themes and fonts, Telegram
  code-login and database-only auth providers, canonical `/api/auth/**`
  routes, implicit consent with referral retry, Anore, gifts, squad location
  catalog/order, QR theme support, backup management, and the incoming
  contracts below. `docs/releases.md` owns release identity; `CHANGELOG.md`
  owns public notes.
- Incoming contracts implemented against the backend working tree based on
  `d5905bd` (dirty/unreleased): `FRONTEND-20261214-001` removes local payment
  minima and maps confirmed provider minimum rejection only to
  `payment_amount_below_minimum` with neutral unknown-outcome copy;
  `FRONTEND-20261212-003` shows `stars_refund`/`gift_refund` as positive
  internal balance returns; `FRONTEND-20261212-002` maps
  `409 account_changed_retry` in financial/device/promo flows and
  `409 user_provisioning_in_progress` (plus `account_changed_retry`) on merge
  without claiming the merge occurred; `FRONTEND-20261212-001` removes tariff
  deletion, supports disabling with preserved subscribers, and preserves
  purchased gift duration/devices (including `gift.period_id=null`) with
  reported-only refunds and `gift_refunded`/`payment_refunded` notifications.
  Tasks remain `IMPLEMENTED` in the read-only legacy
  `/opt/ttxvpn-backend/FRONTEND_SYNC.md` pending
  backend commit/release and authenticated live acceptance.
- Stage 04 consumer contracts in the monorepo: RollyPay checkout/top-up/
  shortfall/status/manual check and admin provider settings (`rollypay`,
  methods `sbp`/`card_mir`/`crypto`, display `RollyPay`); nullable
  `gift_hold_status` display (`personal_period`/`gift_paused`) without buyer
  identity or balance; plain campaign start labels (`?start=<label>`, no `c_`)
  with `campaign_label_conflict` messaging while the website `/c/<label>` link
  stays; and the "Сотрудники" staff section with employee CRUD proxy routes and
  granular permission gating across admin controls (`*` grants all, backend
  remains the authorization boundary). Authenticated DEV acceptance for these
  contracts remains pending.
- Payment status handles `refunded` as terminal (localized state, no polling,
  no `/pay/{payment_uuid}` link from refunded history rows). Public labels use
  backend `display_name`/`payment_method_display`; canonical method keys are
  `sbp`, `card_mir`, `yoomoney`, `crypto`, `stars`. Local raw SVG payment
  icons (without background cards) are resolved by
  `src/lib/payment-method-icons.ts`; World Card uses the Visa asset
  (`ASSETS.paymentVisa`). Moxin is `moxin` (not `datagio`); Anore is
  hosted RUB; backend error numbers `E####` stay attached to parsed details.
- Squad location catalog/admin order uses backend schema `111`/`113`:
  `/admin/commerce/locations`, `/api/flags`, grouped `location_groups` with
  flat/legacy fallback. Backup management targets backend `00595bc` (schema
  `114`) via `/api/cabinet/admin/backups/**` with write-only S3/password fields
  and PITR operator guards; old `/admin/tools/s3-storage` redirects to
  Integration.
- Telegram bot-code login shows OAuth when available/reachable, otherwise
  auto-requests code with `/login {CODE}`, expiry rotation, `Retry-After`
  handling, and branded QR cache; Mini App fallback never requests code.
  Bot `2.3.2` accepts only `/start login{CODE}`; custom referral codes
  beginning with `LOGIN` are shadowed until backend prefix reservation.
  Provider credentials are database-only; canonical callback URIs are
  `/api/auth/{provider}/callback`.
- Pending external acceptance: authenticated live tests for S3/Telegram/PITR
  backups, location order/flag CRUD and QR theme modal; live Anore/Moxin/
  cisPay/Platega/2328pay/RollyPay payments and check reasons; live Stars
  reservation flows; staff sessions and role changes; campaign/referral
  conflicts and gift-hold states; live OAuth/code-login confirmation; new
  incoming payment/gift/merge contracts after backend release. Disabled-tariff DEV acceptance is pending a confirmed full SHA of a
  compatible backend release (working-tree changes remain uncommitted on top of
  `d5905bd`). Real payments, provider callbacks, and production ingress are not
  proven by mocked tests.
- Multi-image support remains runtime-disabled until backend migration and
  both ingress limits are verified. Frontend warnings are reported server-side
  only through `src/lib/frontend-log-report.ts` after sanitization and only
  when `INTERNAL_API_KEY` matches backend; never add bodies, cookies, auth
  headers, login codes, poll tokens or secrets. Reachability diagnostics use
  `console.info`; all SSE uses `src/lib/event-stream-relay.ts`.
- Do not infer production deployment from code, a release, or DEV readiness.
  Production deployment and recovery are operator-executed. Production order
  is backend -> bot -> frontend; backend must publish/deploy the release
  containing the incoming contracts before frontend v2.5.0 exposes them.
  Provider consoles and BotFather must use canonical
  `/api/auth/{provider}/callback` URIs.

## Documentation References

- `docs/frontend/overview.md` — purpose, quick start, and primary links
  (moved service README).
- `docs/frontend/README.md` — complete documentation index.
- `docs/architecture.md` — service boundaries, authentication, stack, and flow.
- `docs/project-structure.md` — current directories and responsibilities.
- `docs/seo.md` — public indexing model, robots/sitemap, and search-console checks.
- `docs/frontend/design-system/public-site.md` — public landing/content visual rules.
- `docs/configuration.md` and `docs/security-and-secrets.md` — runtime/build
  values, secret ownership, and handling.
- `docs/api.md`, `docs/api/README.md`, and `docs/api-support-images.md` — proxy
  API catalog and detailed contracts.
- `docs/deployment.md`, `docs/backend-compatibility.md`, and `docs/releases.md`
  — startup, compatible versions, and release handoff.
- `docs/testing.md` and `docs/manual-testing/README.md` — automated and manual
  checks; `docs/operations.md` — service diagnosis.
- `docs/frontend/design-system/README.md` — only source of frontend design rules.
- `docs/roadmap.md` — incomplete product work; `CHANGELOG.md` — public release
  history.
