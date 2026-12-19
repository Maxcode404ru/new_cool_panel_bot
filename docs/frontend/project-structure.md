# Структура проекта

Основные каталоги, точки входа и ответственность файлов проекта.

## Оглавление

- [Дерево](#дерево)
- [Ответственность](#ответственность)

## Дерево

```text
services/frontend/
├── .dockerignore, .gitignore
├── Dockerfile, next.config.mjs
├── package.json, package-lock.json, postcss.config.js, tsconfig.json
├── public/ [project images, patterns, and local static assets]
├── scripts/ [assets.manifest.json, env-config.mjs, validate-env.mjs, indexnow.mjs, release-stats.py]
└── src/
    ├── instrumentation.ts, proxy.ts
    ├── app/
    │   ├── (cabinet)/ [account pages and admin workspaces]
    │   ├── api/ [auth, cabinet, health, information, maintenance, security]
    │   ├── auth/ [provider callbacks]
    │   ├── pricing/, features/, locations/, how-to-connect/, guides/,
    │   ├── terms/, privacy/, documents/, faq/, news/, about/, contacts/, status/
    │   ├── information/, login/, subscription/, turnstile/
    │   ├── robots.ts, sitemap.ts
    │   └── 403/, 404/, 503/, error.tsx, layout.tsx, not-found.tsx, page.tsx
    ├── components/ [background, branding, cabinet, information, layout, pages, public, security, ui]
    ├── hooks/ [browser interaction and data-flow hooks]
    ├── lib/
    │   ├── api/ [typed server-side backend clients]
    │   ├── *.ts [auth, domain, request, rendering, and payment modules]
    │   └── *.test.ts [unit and contract-focused tests]
    ├── locales/ [en.json, ru.json]
    └── types/ [shared declarations]
```

## Ответственность

- `src/app/` — Next App Router: cabinet/admin pages, the indexed public site,
  callbacks, and same-origin API proxy handlers. Public pages live outside
  `(cabinet)` so they do not inherit the cabinet auth/noindex layout.
  `robots.ts` and `sitemap.ts` own crawl directives.
- `src/proxy.ts` — locale/session/permission gates, attribution, short links,
  and trusted request context. `src/instrumentation.ts` — runtime validation,
  shutdown/log behavior, asynchronous version reporting, and the sanitized
  frontend warning reporter.
- `src/lib/api/` — typed server-only backend calls. `backend-url.ts` owns the
  `/api` prefix; `backend-request.ts` and `backend-dispatcher.ts` own transport.
  Other `src/lib/` modules contain domain logic and focused tests.
- `src/components/` — cabinet, admin, shared UI, branding, public-site shell,
  and visual scenes; `src/hooks/` contains reusable browser interactions.
  Public SEO metadata, routes, sitemap, pricing, FAQ and legal-document
  helpers live in `src/lib/seo.ts`, `public-routes.ts`, `public-plans.ts`,
  `public-guides.ts`, `public-documents.ts`, `landing-faq.ts`, `site-url.ts`
  and `markdown-plain-text.ts`; public components include `site-header.tsx`,
  `site-footer.tsx`, `landing-*.tsx`, `legal-document.tsx` and
  `payment-methods-row.tsx`. `faq` and `news` pages are authenticated-only and
  noindex; `/terms` and `/privacy` are public canonical document routes.
- `scripts/env-config.mjs` — shared build/runtime rules; `validate-env.mjs` —
  preflight before server start; `assets.manifest.json` — local public asset
  source used by `src/lib/assets.ts`.
- `Dockerfile` — multi-stage standalone image with an unprivileged runner.
  The frontend service (loopback port, healthcheck, shared backend network)
  is defined in the root `docker-compose.yml`.
- Документация сервиса находится в `docs/frontend/` монорепозитория, память
  проекта — в корневом `AGENT.md`, история релизов — в
  `docs/history/CHANGELOG-frontend.md`. Локальные `*_SYNC.md`-контракты могут
  существовать, но исключены из Git и контекста сборки Docker.
