# Структура проекта

Отдельный `compose.performance.yml` запускает изолированные тесты и нагрузки.
Генератор `backend/scripts/loadtest_dataset.py` и
`backend/scripts/performance_benchmark.py` создают синтетические сценарии;
`backend/scripts/container_resource_sampler.py` читает cgroup-метрики через
Docker CLI. Команды — в [измерениях](capacity-measurements.md#изолированный-стенд).

Раскладка репозитория backend: каталоги, назначение ключевых файлов и где
искать код по слоям. Правила размещения нового кода — в
[дизайн-системе структуры кода](design-system/logging-and-code-layout.md#структура-кода).

## Дерево

```text
ttxvpn-backend/
├── README.md                     навигатор проекта
├── AGENT.md                      контекст для AI-агентов (английский)
├── CHANGELOG.md                  публичная история релизов
├── docker-compose.yml            стек: postgres, backend, scheduler, pgbackrest, telegram-bot-api
├── compose.performance.yml       изолированные Docker-тесты и синтетические нагрузки
├── .env.example                  шаблон bootstrap-конфигурации
├── backend/
│   ├── Dockerfile                python:3.14-slim, postgresql-client-18, пользователь uid 1000
│   ├── .dockerignore             исключает `.env*` и кэши Python из контекста сборки
│   ├── requirements.txt          зависимости Python
│   ├── pytest.ini
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/             миграции 001–090
│   ├── app/
│   │   ├── main.py               FastAPI-приложение, lifespan, middleware
│   │   ├── config.py             Settings (pydantic-settings)
│   │   ├── database.py           async engine и фабрика сессий
│   │   ├── logging_setup.py      формат логов, файловые журналы, редактирование токенов
│   │   ├── api/
│   │   │   ├── deps.py           зависимости авторизации (InternalAuth, CabinetAuth, AdminAuth, ...)
│   │   │   └── v1/               роутеры: admin_*.py, me_*.py, <domain>.py, branding.py, router.py;
│   │   │                         пользователь в админке — admin_users.py, admin_user_subscription.py,
│   │   │                         admin_user_devices.py, общие части — admin_user_common.py;
│   │   │                         users_common.py — схема пользователя бота с названием тарифа;
│   │   │                         me_2328pay.py/payments_2328pay.py — счета 2328 Pay;
│   │   │                         me_cispay.py/payments_cispay.py — cisPay checkout
│   │   ├── middleware/           forwarded_headers.py, maintenance.py, rate_limit.py
│   │   ├── models/               модели SQLAlchemy, включая plan_location.py, project_branding.py и remnawave_sync_stage.py
│   │   ├── schemas/              Pydantic-схемы, включая plan_location.py и cispay.py
│   │   ├── services/             бизнес-логика и интеграции, включая branding.py, plan_locations.py, plan_location_icons.py, plan_icons.py, pay2328.py и cispay.py
│   │   │                         и payment_disputes.py (споры/возвраты Platega и cisPay; заморозка — services/user/subscription_freeze.py)
│   │   │                         system_stats.py — место на файловой системе установки через read-only probe
│   │   │                         plan_labels.py — язык ответа и локализованные названия тарифов
│   │   │                         broadcast.py/broadcast_sync.py — рассылки и синхронизация правок с Telegram;
│   │   │                         telegram_user_messages.py — отправка, правка и удаление сообщений основного бота
│   │   │                         (модули провайдера 2328pay называются pay2328: имя Python-модуля не может начинаться с цифры)
│   │   │                         redis_client.py — общий клиент Redis (Valkey) для эфемерных данных
│   │   │                         ephemeral_retention.py — правила хранения временных данных
│   │   │   ├── user/             жизненный цикл пользователя: accounts, identity, payments, pricing,
│   │   │   │                     privileges, promo, provisioning, referrals, subscriptions, moderation,
│   │   │   │                     checkout (общие проверки и счета оплаты бота и кабинета)
│   │   │   ├── bedolaga_migration/  импорт бэкапа Bedolaga: parser, analyzer, runner, repair, money
│   │   │   └── external_auth/    OpenID: config, state, providers/{google,yandex,discord,github}
│   │   └── tasks/                задачи scheduler; plan_icon_sync.py обновляет иконки каждые 6 часов
│   │                             inactive_device_cleanup.py — неиспользуемые устройства активных подписок
│   │                             balance_hold_sweep.py — заморозка и возобновление подписок по балансу
│   │                             ephemeral_cleanup.py — очистка просроченных состояний авторизации, доставок и уведомлений
│   │                             broadcast_scheduler.py — запуск запланированных рассылок и синхронизация с Telegram
│   ├── scripts/
│   │   ├── start.sh              preflight → Cloudflare IPs → alembic upgrade head → uvicorn
│   │   ├── start-scheduler.sh    preflight → scheduler
│   │   ├── preflight.py          проверка конфигурации и placeholders до миграций
│   │   ├── scheduler.py          процесс APScheduler
│   │   ├── loadtest_dataset.py   синтетический датасет нагрузочного теста
│   │   ├── performance_benchmark.py  сравнение сервисных сценариев до/после
│   │   ├── api_load_probe.py     HTTP/ASGI-нагрузка с фоновыми задачами
│   │   ├── node_response_memory_probe.py  память одной непагинированной JSON-выдачи ноды
│   │   ├── container_resource_sampler.py  cgroup CPU и память контейнеров
│   │   └── telegram_logout_cloud.py  logOut технического бота из облачного Bot API
│   └── tests/                    pytest; route_contract.json, user_service_surface.json;
│                                 test_inactive_device_cleanup.py, test_remnawave_fresh_devices.py — автоудаление и свежесть устройств
│                                 test_platega_disputes.py — повторный Confirmed, споры, chargeback, заморозка подписки
├── postgres/
│   ├── Dockerfile                postgres:18-alpine + pgbackrest, curl, jq
│   ├── .dockerignore             исключает `.env*`, включая вложенные файлы
│   ├── pitr-entrypoint.sh        проверка POSTGRES_PASSWORD, включение архивации при полной конфигурации
│   ├── pitr-env.sh               валидация и опции PGBACKREST_*
│   ├── pitr-runtime-config.sh    получение S3-настроек от backend
│   ├── pitr-scheduler.sh         планировщик sidecar pgbackrest
│   └── pgbackrest-archive-push.sh  archive_command и запись queue_drop
├── backup/                       дампы БД (database/, создаётся при работе) и архивы логов (log/)
├── logs/                         info.log, warning.log, error.log, payment.log
└── docs/
    ├── README.md                 оглавление документации
    ├── design-system/            обязательные правила API, сообщений и логов
    ├── examples/                 nginx-backend.conf.example
    ├── deployment-network.md     сеть деплоя, nginx, DNS Only и Cloudflare
    ├── admin-statistics.md       системные ресурсы и календарные периоды заработка
    └── *.md                      тематические документы
```

`backup/` и `logs/` монтируются в `backend` и `scheduler` как `/app/backup` и
`/app/logs`; в Git хранятся только `.gitkeep`.

## Где искать

| Задача | Место |
|---|---|
| Новый endpoint | `backend/app/api/v1/<audience>_<domain>.py`, регистрация в `router.py`, контракт в `backend/tests/route_contract.json` |
| Бизнес-правило | `backend/app/services/` (пользователь — `services/user/`) |
| Правило оплаты для бота и кабинета | `backend/app/services/user/checkout.py`; роутеры `payments.py` и `me_payments.py` только вызывают его |
| Текущий тариф пользователя | `backend/app/services/renewal_period.py` — `current_plan` |
| Подпись тарифа для клиентов | `backend/app/services/plan_labels.py` ([каталог тарифов](plan-catalog.md)) |
| Споры, возвраты и заморозка подписки | `backend/app/services/payment_disputes.py`, `services/user/subscription_freeze.py`, `tasks/balance_hold_sweep.py` |
| Периодическая задача | `backend/app/tasks/`, регистрация в `tasks/scheduler.py`; выполняется только сервисом `scheduler` |
| Изменение схемы | новая миграция в `backend/alembic/versions/` ([база данных](database.md)) |
| Переменная окружения | `backend/app/config.py`, `.env.example`, [конфигурация](configuration.md) |
| Настройка из админ-панели | модель в `models/`, сервис настроек, `admin_*.py` ([административные настройки](admin-settings.md)) |
| PITR | `postgres/`, `tasks/pitr_monitor.py` ([резервное копирование](backup-and-pitr.md)) |
