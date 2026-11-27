# Структура проекта

Основные каталоги, точки входа и ответственность файлов проекта.

## Оглавление

- [Дерево](#дерево)
- [Ответственность](#ответственность)

## Дерево

```text
ttxvpn-frontend/
├── .dockerignore, .env.example, .gitignore, AGENT.md, CHANGELOG.md
├── Dockerfile, README.md, docker-compose.yml, next.config.mjs
├── package.json, package-lock.json, postcss.config.js, tsconfig.json
├── docs/
│   ├── README.md, admin-settings.md, admin-statistics.md, api-health.md, api-support-images.md, api.md, architecture.md, backend-compatibility.md, broadcasts.md, community-discounts.md, configuration.md, deployment.md, operations.md, payment-disputes.md, payment-providers.md, plans.md, project-structure.md, releases.md, roadmap.md, security-and-secrets.md, testing.md
│   ├── api/ [README.md, administration.md, payments.md]
│   ├── design-system/ [README.md and interface topics]
│   ├── manual-testing/ [README.md, cabinet.md, admin.md, payments-and-auth.md]
│   └── examples/ [nginx-frontend.conf.example]
├── public/ [project images, patterns, and local static assets]
├── scripts/ [assets.manifest.json, env-config.mjs, validate-env.mjs, release-stats.py]
└── src/
    ├── instrumentation.ts, proxy.ts
    ├── app/
    │   ├── (cabinet)/ [account pages and admin workspaces]
    │   ├── api/ [auth, cabinet, health, information, maintenance, security]
    │   ├── auth/ [provider callbacks]
    │   ├── information/, login/, subscription/, turnstile/
    │   └── 403/, 404/, 503/, error.tsx, layout.tsx, not-found.tsx
    ├── components/ [background, branding, cabinet, information, layout, pages, security, ui]
    ├── hooks/ [browser interaction and data-flow hooks]
    ├── lib/
    │   ├── api/ [typed server-side backend clients]
    │   ├── *.ts [auth, domain, request, rendering, and payment modules]
    │   └── *.test.ts [unit and contract-focused tests]
    ├── locales/ [en.json, ru.json]
    └── types/ [shared declarations]
```

## Ответственность

- `src/app/` — Next App Router: cabinet/admin pages, public pages, callbacks,
  and same-origin API proxy handlers.
- `src/proxy.ts` — locale/session/permission gates, attribution, short links,
  and trusted request context. `src/instrumentation.ts` — runtime validation,
  shutdown/log behavior, asynchronous version reporting, and the sanitized
  frontend warning reporter.
- `src/lib/api/` — typed server-only backend calls. `backend-url.ts` owns the
  `/api` prefix; `backend-request.ts` and `backend-dispatcher.ts` own transport.
  Other `src/lib/` modules contain domain logic and focused tests.
- `src/components/` — cabinet, admin, shared UI, branding, and visual scenes;
  `src/hooks/` contains reusable browser interactions.
- `scripts/env-config.mjs` — shared build/runtime rules; `validate-env.mjs` —
  preflight before server start; `assets.manifest.json` — CDN asset source.
- `Dockerfile` — multi-stage standalone image with an unprivileged runner;
  `docker-compose.yml` — frontend service, loopback port, healthcheck, and
  shared backend network.
- `docs/` owns public project guidance; `AGENT.md` is concise agent memory,
  while `CHANGELOG.md` owns public release history. Local `*_SYNC.md` contracts
  may exist but are excluded from Git and the Docker build context.
