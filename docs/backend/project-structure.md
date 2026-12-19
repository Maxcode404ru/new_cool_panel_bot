# Структура проекта

Отдельный `compose.performance.yml` запускает изолированные тесты и нагрузки.
Генератор `services/backend/scripts/loadtest_dataset.py` и
`services/backend/scripts/performance_benchmark.py` создают синтетические сценарии;
`services/backend/scripts/container_resource_sampler.py` читает cgroup-метрики через
Docker CLI. Команды — в [измерениях](capacity-measurements.md#изолированный-стенд).

Раскладка сервиса backend в монорепозитории: каталоги, назначение ключевых
файлов и где искать код по слоям. Правила размещения нового кода — в
[дизайн-системе структуры кода](design-system/logging-and-code-layout.md#структура-кода).

## Дерево

```text
services/backend/                 корень сервиса backend в монорепозитории
├── Dockerfile                python:3.14-slim, postgresql-client-18, пользователь uid 1000
├── .dockerignore             исключает `.env*` и кэши Python из контекста сборки
├── requirements.txt          зависимости Python
├── pytest.ini
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/             миграции 001–128
├── app/
│   ├── main.py               FastAPI-приложение, lifespan, middleware
│   ├── config.py             Settings (pydantic-settings)
│   ├── database.py           async engine и фабрика сессий
│   ├── logging_setup.py      формат логов, файловые журналы, редактирование токенов
│   ├── assets/flags/         локальные SVG-флаги и catalog.json по ISO-коду
│   ├── api/
│   │   ├── deps.py           зависимости авторизации (InternalAuth, CabinetAuth, AdminAuth, ...)
│   │   └── v1/               роутеры: admin_*.py, me_*.py, <domain>.py, branding.py, router.py;
│   │                         пользователь в админке — admin_users.py, admin_user_subscription.py,
│   │                         admin_user_devices.py, общие части — admin_user_common.py;
│   │                         users_common.py — схема пользователя бота с названием тарифа;
│   │                         me_2328pay.py/payments_2328pay.py — счета 2328 Pay;
│   │                         me_anore.py/payments_anore.py — Anore checkout;
│   │                         me_rollypay.py/payments_rollypay.py — RollyPay checkout;
│   │                         me_cispay.py/payments_cispay.py — cisPay checkout;
│   │                         admin_employees.py — сотрудники и роли админ-панели
│   ├── middleware/           forwarded_headers.py, maintenance.py, rate_limit.py
│   ├── models/               модели SQLAlchemy, включая squad_location.py, squad_display_order.py, project_branding.py, admin_employee.py и remnawave_sync_stage.py
│   ├── schemas/              Pydantic-схемы, включая plan_location.py, cispay.py, anore.py и rollypay.py
│   ├── services/             бизнес-логика и интеграции, включая branding.py, flags.py, plan_locations.py, squad_order.py, plan_icons.py, pay2328.py, cispay.py, anore.py и rollypay.py
│   │                         а также admin_permissions.py (роли/права и правила маршрутов админки)
│   │                         и remnawave_profiles.py (снимок, регистрация и восстановление профилей Remnawave)
│   │                         и payment_disputes.py (споры/возвраты Platega, cisPay и RollyPay; заморозка — services/user/subscription_freeze.py)
│   │                         system_stats.py — место на файловой системе установки через read-only probe
│   │                         plan_labels.py — язык ответа и локализованные названия тарифов
│   │                         broadcast.py/broadcast_sync.py — рассылки и синхронизация правок с Telegram;
│   │                         telegram_user_messages.py — отправка, правка и удаление сообщений основного бота
│   │                         (модули провайдера 2328pay называются pay2328: имя Python-модуля не может начинаться с цифры)
│   │                         redis_client.py — общий клиент Redis (Valkey) для эфемерных данных
│   │                         ephemeral_retention.py — правила хранения временных данных
│   │   ├── user/             жизненный цикл пользователя: accounts, identity, payments, pricing,
│   │   │                     privileges, promo, provisioning, referrals, subscriptions, moderation,
│   │   │                     checkout (общие проверки и счета оплаты бота и кабинета)
│   │   ├── bedolaga_migration/  импорт бэкапа Bedolaga: parser, analyzer, runner, repair, money
│   │   └── external_auth/    OpenID: config, state, providers/{google,yandex,discord,github}
│   └── tasks/                задачи scheduler; plan_icon_sync.py обновляет иконки каждые 6 часов
│                             inactive_device_cleanup.py — неиспользуемые устройства активных подписок
│                             subscription_expiry_notifications.py — напоминания за 5/3/1 день до окончания тарифа
│                             balance_hold_sweep.py — заморозка и возобновление подписок по балансу
│                             ephemeral_cleanup.py — очистка просроченных состояний авторизации, доставок и уведомлений
│                             broadcast_scheduler.py — запуск запланированных рассылок и синхронизация с Telegram
├── scripts/
│   ├── start.sh              preflight → Cloudflare IPs → alembic upgrade head → uvicorn
│   ├── start-scheduler.sh    preflight → scheduler
│   ├── preflight.py          проверка конфигурации и placeholders до миграций
│   ├── scheduler.py          процесс APScheduler
│   ├── loadtest_dataset.py   синтетический датасет нагрузочного теста
│   ├── performance_benchmark.py  сравнение сервисных сценариев до/после
│   ├── api_load_probe.py     HTTP/ASGI-нагрузка с фоновыми задачами
│   ├── node_response_memory_probe.py  память одной непагинированной JSON-выдачи ноды
│   ├── container_resource_sampler.py  cgroup CPU и память контейнеров
│   └── telegram_logout_cloud.py  logOut технического бота из облачного Bot API
├── tests/                    pytest; route_contract.json, user_service_surface.json;
                              test_inactive_device_cleanup.py, test_remnawave_fresh_devices.py — автоудаление и свежесть устройств
                              test_platega_disputes.py — повторный Confirmed, споры, chargeback, заморозка подписки;
                              test_admin_employees.py, test_campaign_referral_links.py, test_remnawave_profile_lifecycle.py —
                              роли и права, конфликты ссылок кампаний/рефералов, жизненный цикл профилей Remnawave
├── compose.backup-test.yml       overlay проверки backup/restore на одноразовых ресурсах
├── compose.performance.yml       изолированные Docker-тесты и синтетические нагрузки
└── .gitignore
```

PostgreSQL и PITR/pgBackRest-скрипты находятся в `infrastructure/postgres/`
(`Dockerfile`, `pitr-*.sh`, `pgbackrest-archive-push.sh`, `.dockerignore`).
Документация сервиса — в `docs/backend/` (этот файл), публичная история
релизов — в `docs/history/CHANGELOG-backend.md`.

Именованные Docker volumes резервных копий и журналов монтируются в `backend`
и `scheduler` как `/app/backups` и `/app/logs`. Старые каталоги проекта не
переносятся автоматически и сохраняются без изменений.

## Где искать

| Задача | Место |
|---|---|
| Новый endpoint | `services/backend/app/api/v1/<audience>_<domain>.py`, регистрация в `router.py`, контракт в `services/backend/tests/route_contract.json` |
| Бизнес-правило | `services/backend/app/services/` (пользователь — `services/user/`) |
| Правило оплаты для бота и кабинета | `services/backend/app/services/user/checkout.py`; роутеры `payments.py` и `me_payments.py` только вызывают его |
| Текущий тариф пользователя | `services/backend/app/services/renewal_period.py` — `current_plan` |
| Подпись тарифа для клиентов | `services/backend/app/services/plan_labels.py` ([каталог тарифов](plan-catalog.md)) |
| Споры, возвраты и заморозка подписки | `services/backend/app/services/payment_disputes.py`, `services/user/subscription_freeze.py`, `tasks/balance_hold_sweep.py` |
| Сотрудники и права админ-панели | `services/backend/app/services/admin_permissions.py`, `api/v1/admin_employees.py`, `models/admin_employee.py` ([сотрудники и роли](staff-roles.md)) |
| Профили Remnawave, бэкап и восстановление | `services/backend/app/services/remnawave_profiles.py`, `services/user/provisioning.py`, `tasks/remnawave_sync.py`, `tasks/backup_worker.py` ([профили Remnawave](remnawave-profiles.md)) |
| Периодическая задача | `services/backend/app/tasks/`, регистрация в `tasks/scheduler.py`; выполняется только сервисом `scheduler` |
| Изменение схемы | новая миграция в `services/backend/alembic/versions/` ([база данных](database.md)) |
| Переменная окружения | `services/backend/app/config.py`, корневой `.env.example`, [конфигурация](configuration.md) |
| Настройка из админ-панели | модель в `models/`, сервис настроек, `admin_*.py` ([административные настройки](admin-settings.md)) |
| PITR | `infrastructure/postgres/`, `tasks/pitr_monitor.py` ([резервное копирование](backup-and-pitr.md)) |
