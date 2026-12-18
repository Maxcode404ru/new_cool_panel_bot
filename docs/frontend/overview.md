# Публичный сайт и личный кабинет TTXVPN

> Перенесено из README сервиса в Stage 03. Команды запуска ниже относятся к
> прежнему отдельному развёртыванию сервиса; единый запуск монорепозитория
> описан в [запуске и деплое](../deployment.md). Статус миграции — в
> [README монорепозитория](../../README.md).

Frontend публичного сайта, личного кабинета и панели администратора
VPN-сервиса. Публичный слой содержит лендинг, тарифы, возможности, локации,
инструкции, документы, условия и политику; FAQ и новости открываются только
после входа, а кабинет и админка закрыты от индекса.
Название, логотип, тема, фон, акценты и шрифт настраиваются через backend API
и хранилище (базовая миграция `089`; полный набор оформления поставляется с
backend `v3.0.0`, схема `102+`). По умолчанию проект называется `VPN PROJECT`, логотип
отсутствует, а тема следует устройству. Stateless Next.js-приложение
отображает данные backend и обслуживает same-origin API.

## Оглавление

- [Обзор системы](#обзор-системы)
- [Быстрый старт](#быстрый-старт)
- [Документация](#документация)

## Обзор системы

В браузере и Telegram Mini App доступны подписка, баланс, рефералы и поддержка.
Публичные страницы индексируются поисковыми системами; кабинет и служебные
экраны используют `noindex`, а `/admin/**` дополнительно требует permission
`admin` и без него отвечает 404, не раскрывая административный раздел.

```text
Браузер / Telegram Mini App → HTTPS → Frontend
                                      ↓ server-side /api + Bearer
                                    Backend → данные и интеграции
```

## Быстрый старт

Требуются Docker, Docker Compose и совместимый backend. Порядок согласованного
обновления сервисов указан в [совместимости](backend-compatibility.md#минимальные-версии-frontend).

```bash
install -m 600 .env.example .env
```

Заполните `NEXT_PUBLIC_SITE_URL` и общий с backend `JWT_SECRET` (от 32 символов)
по [конфигурации](configuration.md), затем:

```bash
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
docker compose build frontend
docker compose run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
docker compose up -d --no-build --wait --wait-timeout 120 frontend
docker compose ps frontend
```

Полный запуск и проверка готовности — [docs/deployment.md](deployment.md).

## Документация

Полная карта — [docs/README.md](README.md).

- [Архитектура](architecture.md)
- [Структура проекта](project-structure.md)
- [Публичный SEO-слой](seo.md)
- [Конфигурация](configuration.md)
- [Безопасность и секреты](security-and-secrets.md)
- [Запуск и деплой](deployment.md)
- [API](api.md)
- [Тестирование](testing.md)
- [Эксплуатация и диагностика](operations.md)
- [RoadMap](roadmap.md)
