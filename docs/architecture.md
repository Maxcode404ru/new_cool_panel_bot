# Архитектура

Архитектура монорепозитория TWENTUR VPN: три сервиса в одном репозитории, общая
PostgreSQL и внешние интеграции. Детальные сервисные модели остаются в
[архитектуре backend](backend/architecture.md),
[архитектуре frontend](frontend/architecture.md) и
[архитектуре bot](bot/architecture.md).

## Компоненты

| Компонент | Расположение | Ответственность |
|---|---|---|
| Frontend | `services/frontend` | Публичный сайт, кабинет, админка; stateless Next.js и same-origin BFF |
| Backend API | `services/backend` | Бизнес-правила, `/api`, авторизация, платежи, данные, интеграции |
| Scheduler | `services/backend` (образ backend) | APScheduler, один экземпляр, фоновые задачи |
| Bot | `services/bot` | Telegram-сценарии через backend API, без собственного состояния |
| PostgreSQL | `infrastructure/postgres` (образ и скрипты) | Источник истины для данных сервиса |
| pgBackRest/PITR sidecar | `infrastructure/postgres` | Непрерывная архивация WAL и резервные копии в S3 |
| Redis (Valkey) | сервис `redis` корневого Compose | Вспомогательные счётчики и эфемерные состояния с fallback в PostgreSQL |

## Поток запросов

```text
Браузер / Telegram Mini App
        │ HTTPS
        ▼
Frontend (Next.js BFF) ── server-side /api + Bearer ──► Backend API
Telegram-бот ── X-Internal-Key ────────────────────────► Backend API
Платёжные провайдеры ── webhooks ──────────────────────► Backend API
                                                           │
                                                           ▼
                            PostgreSQL ◄── Scheduler / backup worker
                                                           │
                                                           ▼
                     Remnawave, платёжные API, Telegram Bot API, S3
```

- Браузер не получает backend Bearer token и `INTERNAL_API_KEY`: frontend
  проксирует запросы server-side.
- Бот не обращается к PostgreSQL или Remnawave напрямую.
- Scheduler работает в одном экземпляре и не масштабируется; API-воркеры не
  запускают APScheduler.
- pgBackRest получает расшифрованные S3-настройки от backend по
  `X-PITR-Config-Key`, а не `INTERNAL_API_KEY`.

## Владение данными

- PostgreSQL 18 — единственный durable источник истины: пользователи,
  подписки, платежи, настройки, задачи и состояние синхронизации.
- Frontend не владеет БД, сессиями или постоянным кэшем; его авторизация
  основана на backend-issued HS256 JWT в `HttpOnly` cookie.
- Bot не хранит бизнес-состояние: подписки, платежи, подарки и уведомления
  принадлежат backend.
- Redis — вспомогательный: счётчики rate limit, коды входа Telegram и OIDC
  state при `REDIS_ENABLED=true`, с неизменным fallback в PostgreSQL при любой
  ошибке. Он не является источником истины для платежей или подписок.
- Файлы резервных копий и журналов монтируются в контейнеры backend/scheduler
  как `/app/backups` и `/app/logs` (named volumes), а не хранятся в Git.

## Границы сервисов

- Backend владеет публичным `/api`-контрактом и машинным контрактом маршрутов
  `services/backend/tests/route_contract.json`.
- Frontend владеет своим интерфейсом и дизайн-правилами
  `docs/frontend/design-system/`; он может работать на другом хосте и обязан
  корректно пробрасывать `X-Forwarded-For`/`X-Real-IP`.
- Bot владеет Telegram-представлением и локализацией; все пользовательские
  тексты из `locales/*.json`.
- Общие значения (`JWT_SECRET`, имена сервисов Docker-сети, `ttxvpn-network`)
  пересекают границы: менять их можно только согласованно.

## Инфраструктура

- Один Compose-проект `ttxvpn` на внешней сети `ttxvpn-network`; имена
  контейнеров `ttxvpn-{service}` и идентичность томов PostgreSQL сохраняются.
  Корневой `docker-compose.yml` — единственный авторитетный runtime-манифест,
  а `.env.example` — единственный tracked шаблон; реальный `.env` локален.
- PostgreSQL-образ собирается из `infrastructure/postgres/Dockerfile`; PITR и
  pgBackRest-скрипты находятся там же.
- Тома с ценными данными и внешние сети объявлены явно, поэтому Compose не
  создаёт пустую замену существующим данным; свежая установка использует
  отдельный bootstrap ([запуск и деплой](deployment.md)).
- Production-развёртывание выполняет человек; агент не запускает production
  команды.

## Ограничения текущего этапа

Единая корневая конфигурация проверена на изолированном стенде и 2026-12-17
переключена на действующий DEV (Stage 07). Версия проекта `1.0.0`
подготовлена в исходниках, но не выпущена: нет тега и GitHub Release
(релиз — Stage 10). Stage 09 добавил GitHub Actions CI и приватные
GHCR-кандидатные образы с неизменяемыми digest ([CI/CD](ci-cd.md)); это не
публичный релиз. Схема backend находится на ревизии `128`.
