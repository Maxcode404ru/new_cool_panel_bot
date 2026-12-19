# TWENTUR VPN Backend

> Перенесено из README сервиса в Stage 03. Команды запуска ниже относятся к
> прежнему отдельному развёртыванию сервиса; единый запуск монорепозитория
> описан в [запуске и деплое](../deployment.md). Статус миграции — в
> [README монорепозитория](../../README.md).

Backend проекта TWENTUR VPN: API личного кабинета, административной панели и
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
cd /opt/ttxvpn
python3 scripts/release/version.py --check
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
install -m 600 .env.example .env
```

Перед запуском замените в `.env` все значения `<REQUIRED>`: `POSTGRES_PASSWORD`,
`INTERNAL_API_KEY`, `BOT_TOKEN`, `OWNER_ID`, шесть `APP_ENCRYPTION_KEY_*`
(каждый — `openssl rand -base64 32`), `ALLOWED_ORIGINS` и `JWT_SECRET` (не
короче 32 символов, совпадает с frontend). Пока в `.env` остаётся `<REQUIRED>`,
контейнеры `postgres`, `backend` и `scheduler` не запускаются. OAuth
client ID/secret задаются только в `/api/admin/auth-providers`, не в `.env`.
Назначение всех переменных —
[docs/configuration.md](configuration.md) и [справочник переменных](configuration-reference.md). Проверка
(вывод должен быть пустым) и запуск:

```bash
grep -n '=<[A-Z0-9_]*>$' .env | cut -d= -f1
docker compose up --build -d
docker compose ps
curl http://127.0.0.1:53080/api/health/ready
```

Первый ответ readiness может быть `503 bot_heartbeat_pending`: это ожидание
первого heartbeat бота после старта, обычно до 30 секунд.

Полный порядок запуска и деплоя — [docs/deployment.md](deployment.md).

## Документация

Полная карта документации — [docs/README.md](README.md).

- [Архитектура](architecture.md)
- [Структура проекта](project-structure.md)
- [Конфигурация](configuration.md)
- [Безопасность и секреты](security-and-secrets.md)
- [Запуск и деплой](deployment.md)
- [API](api.md)
- [База данных и миграции](database.md)
- [Тестирование в изолированном compose.performance.yml](testing.md)
- [Эксплуатация и диагностика](operations.md)
- [RoadMap](roadmap.md)
- [CHANGELOG](../history/CHANGELOG-backend.md)
