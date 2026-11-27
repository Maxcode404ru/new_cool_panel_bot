# Prisma VPN Backend

Backend проекта Prisma VPN: API личного кабинета, административной панели и
Telegram-бота, пользователи, подписки, платежи и синхронизация с панелью
Remnawave. PostgreSQL — источник истины для всех этих данных.

## Оглавление

- [Обзор системы](#обзор-системы)
- [Быстрый старт](#быстрый-старт)
- [Документация](#документация)

## Обзор системы

Backend принимает запросы кабинета через серверный proxy frontend, запросы
Telegram-бота по внутреннему ключу и webhook-и платёжных систем. Периодическую
работу выполняет отдельный сервис `scheduler` в одном экземпляре. Основной
Telegram-бот общается с пользователями, технический бот отправляет служебные
сообщения, бэкапы и тревоги.

```text
Браузер / Telegram Mini App ──► Frontend proxy ──┐
Telegram-бот ──X-Internal-Key────────────────────┼──► nginx ──► Backend API ──► PostgreSQL
Платёжные системы ──webhooks─────────────────────┘                  │             ▲
                                                                     │             │ WAL / pg_dump
Scheduler (один экземпляр) ─────────────────────────────────────────┤        pgBackRest ──► S3
                                                                     ▼
                                     Remnawave, платёжные API, Telegram Bot API, S3
```

## Быстрый старт

Требования: Docker 24+ и Docker Compose v2.

```bash
git clone https://github.com/MXLXTXFF/ttxvpn-backend.git /opt/ttxvpn-backend
cd /opt/ttxvpn-backend
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
cp .env.example .env
```

Перед запуском замените в `.env` все значения `<REQUIRED>`: `POSTGRES_PASSWORD`,
`INTERNAL_API_KEY`, шесть `APP_ENCRYPTION_KEY_*` (каждый —
`openssl rand -base64 32`), `ALLOWED_ORIGINS` и `JWT_SECRET` (не короче 32
символов, совпадает с frontend). Пока в `.env` остаётся `<REQUIRED>`, контейнеры
`postgres`, `backend` и `scheduler` не запускаются. Назначение всех переменных —
[docs/configuration.md](docs/configuration.md) и [справочник переменных](docs/configuration-reference.md). Проверка
(вывод должен быть пустым) и запуск:

```bash
grep -n '=<[A-Z0-9_]*>$' .env | cut -d= -f1
docker compose up --build -d
docker compose ps
curl http://127.0.0.1:53080/api/health/ready
```

Полный порядок запуска и деплоя — [docs/deployment.md](docs/deployment.md).

## Документация

Полная карта документации — [docs/README.md](docs/README.md).

- [Архитектура](docs/architecture.md)
- [Структура проекта](docs/project-structure.md)
- [Конфигурация](docs/configuration.md)
- [Безопасность и секреты](docs/security-and-secrets.md)
- [Запуск и деплой](docs/deployment.md)
- [API](docs/api.md)
- [База данных и миграции](docs/database.md)
- [Тестирование в изолированном compose.performance.yml](docs/testing.md)
- [Эксплуатация и диагностика](docs/operations.md)
- [RoadMap](docs/roadmap.md)
- [CHANGELOG](CHANGELOG.md)
