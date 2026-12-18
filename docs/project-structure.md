# Структура проекта

Фактическое дерево монорепозитория TWENTUR VPN после Stage 03 и назначение его
каталогов. Детальные сервисные деревья с описанием модулей остаются в
[backend](backend/project-structure.md),
[frontend](frontend/project-structure.md) и
[bot](bot/project-structure.md).

## Корень

```text
/opt/ttxvpn/
├── AGENT.md                    память проекта для агентов (английский, до 300 строк)
├── README.md                   навигация верхнего уровня и статус миграции
├── CHANGELOG.md                единый журнал изменений с указателями на историю сервисов
├── VERSION                     единственный источник версии проекта (1.0.0)
├── .env.example                единый tracked шаблон конфигурации запуска
├── docker-compose.yml          единственный авторитетный runtime-манифест стека
├── compose.test.yml            тестовый overlay изолированного запуска (обе сети internal)
├── .gitleaks.toml              secret scan: default-правила + два подтверждённых исторических false positive
├── .github/workflows/ci.yml     единственный CI-only workflow (проверки, GHCR, manifest)
├── .gitignore                  локальные env, планы, SYNC, кэши и артефакты сборки
├── docs/                       общая и сервисная документация (см. ниже)
├── infrastructure/
│   └── postgres/               PostgreSQL 18 + pgBackRest/PITR образ и скрипты
├── services/
│   ├── backend/                FastAPI API, scheduler, миграции, тесты
│   ├── bot/                    Telegram-бот (aiogram)
│   └── frontend/               Next.js сайт, кабинет, админка, BFF
├── scripts/
│   ├── deployment/             manifest, ручной DEV CLI, image smoke
│   ├── env/                    перенос и проверка корневой конфигурации, fail-closed тестовый стек
│   ├── history/                read-only проверка карт истории
│   ├── release/                синхронизация и проверка версии из VERSION
│   └── security/               статическая проверка pinning/permissions workflow
└── .git/                       SHA-256 Git-метаданные; migration-backup/ и migration-work/ локальны
```

`scripts/history/verify-sha256-map.py` проверяет карты происхождения,
`scripts/env/merge-root-env.py` собирает защищённый корневой `.env` без вывода
значений, `scripts/env/check-compose-env.py` сверяет шаблон и allowlists
Compose, `scripts/release/version.py` синхронизирует версии сервисов из
корневого `VERSION`. `goal-plan.md` и реальный `.env` — временные локальные
файлы, они исключены из Git и здесь не показаны как отслеживаемые.

## services/backend

```text
services/backend/
├── Dockerfile                  python:3.14-slim, postgresql-client-18, uid 1000
├── .dockerignore               исключает .env*, SYNC, локальные планы, backup/logs
├── requirements.txt            Python-зависимости (точные версии)
├── pytest.ini
├── alembic.ini                 script_location = alembic, prepend_sys_path = .
├── alembic/                    конфигурация и неизменяемая цепь миграций 001–128
├── app/                        FastAPI-приложение, модели, схемы, сервисы, задачи
├── scripts/                    preflight, запуск, планировщик, нагрузочные инструменты
├── tests/                      pytest, route_contract.json, user_service_surface.json
├── compose.backup-test.yml     overlay проверки backup/restore на одноразовых ресурсах
├── compose.performance.yml     стенд изолированных тестов/нагрузок
└── .gitignore
```

## services/frontend

```text
services/frontend/
├── Dockerfile                  многостадийная сборка Next.js standalone
├── .dockerignore
├── package.json, package-lock.json   версия проекта 1.0.0 из корневого VERSION (прежняя линия 2.x — legacy)
├── next.config.mjs             CSP/заголовки, standalone, proxy body size
├── postcss.config.js, tsconfig.json
├── public/                     статические ассеты
├── scripts/                    env-config, validate-env, indexnow, release stats
├── src/                        App Router, компоненты, lib, API-маршруты BFF
└── .gitignore
```

## services/bot

```text
services/bot/
├── Dockerfile                  runtime и test stages, uid 1000
├── .dockerignore
├── main.py, config.py, version.py
├── handlers/, keyboards/, locales/, middlewares/, services/, utils/
├── tests/                      pytest с mock backend/Telegram
├── scripts/                    release stats
├── requirements.txt, requirements-dev.txt, pytest.ini
└── .gitignore
```

## infrastructure/postgres

```text
infrastructure/postgres/
├── Dockerfile                  postgres:18-alpine + pgbackrest, curl, jq
├── .dockerignore
├── pitr-entrypoint.sh           entrypoint с включением WAL-архивации
├── pitr-env.sh                 валидация и опции PGBACKREST_*
├── pitr-runtime-config.sh       получение S3-настроек от backend
├── pitr-scheduler.sh           планировщик sidecar pgbackrest
└── pgbackrest-archive-push.sh   archive_command и запись queue_drop
```

## docs

```text
docs/
├── README.md                   карта документации
├── architecture.md             общая архитектура монорепозитория
├── ci-cd.md                    CI-only, GHCR, manifest и ручной DEV CLI
├── roadmap.md                  отложенные межпроектные и инфраструктурные работы
├── project-structure.md        этот файл
├── backend/                    документация backend + agent-context.md + overview.md
├── bot/                        документация bot + agent-context.md + overview.md
├── frontend/                   документация frontend + agent-context.md + overview.md
├── design-system/README.md     индекс трёх дизайн-систем и владельцев
└── history/                    карта импорта и исторические CHANGELOG сервисов
```

Каждый сервисный раздел начинается с собственного `README.md`-индекса.
`docs/history/commit-mapping.jsonl` — проверяемая карта Original SHA →
Imported SHA (1194 записи), описанная в [истории миграции](history/README.md).

## Локальные (не отслеживаемые) данные

- `.git/migration-backup/` — бандлы исходных репозиториев, недостижимые
  объекты, SHA256SUMS; ограниченные права доступа, не публикуется.
- `.git/migration-work/` — инструменты и доказательства импорта Stage 02 и
  локальная карта перемещений Stage 03; не публикуется.
- `goal-plan.md` и `*_SYNC.md` — временная координация, исключены из Git.
