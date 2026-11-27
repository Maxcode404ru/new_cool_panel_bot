# Фронтенд личного кабинета Prisma

Frontend личного кабинета и панели администратора VPN-сервиса. Название,
логотип, тема, фон, акценты и шрифт настраиваются через backend API и
хранилище (базовая миграция `089`; аддитивное оформление запрошено в
`BACKEND_SYNC.md`). По умолчанию проект называется `Prisma VPN`, логотип
отсутствует, а тема следует устройству. Stateless Next.js-приложение
отображает данные backend и обслуживает same-origin API.

## Оглавление

- [Обзор системы](#обзор-системы)
- [Быстрый старт](#быстрый-старт)
- [Документация](#документация)

## Обзор системы

В браузере и Telegram Mini App доступны подписка, баланс, рефералы и поддержка.
Панель `/admin/**` доступна по подтверждённому permission `admin`; без него
маршрут отвечает 404 и не раскрывает административный раздел.

```text
Браузер / Telegram Mini App → HTTPS → Frontend
                                      ↓ server-side /api + Bearer
                                    Backend → данные и интеграции
```

## Быстрый старт

Требуются Docker, Docker Compose и совместимый backend. Порядок согласованного
обновления сервисов указан в [совместимости](docs/backend-compatibility.md#минимальные-версии-frontend).

```bash
cp .env.example .env
```

Заполните `NEXT_PUBLIC_SITE_URL` и общий с backend `JWT_SECRET` (от 32 символов)
по [конфигурации](docs/configuration.md), затем:

```bash
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
docker compose build frontend
docker compose run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
docker compose up -d --no-build --wait --wait-timeout 120 frontend
docker compose ps frontend
```

Полный запуск и проверка готовности — [docs/deployment.md](docs/deployment.md).

## Документация

Полная карта — [docs/README.md](docs/README.md).

- [Архитектура](docs/architecture.md)
- [Структура проекта](docs/project-structure.md)
- [Конфигурация](docs/configuration.md)
- [Безопасность и секреты](docs/security-and-secrets.md)
- [Запуск и деплой](docs/deployment.md)
- [API](docs/api.md)
- [Тестирование](docs/testing.md)
- [Эксплуатация и диагностика](docs/operations.md)
- [RoadMap](docs/roadmap.md)
