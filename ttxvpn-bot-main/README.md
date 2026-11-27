# Telegram-бот Prisma

Telegram-бот Prisma VPN для пользовательских сценариев: регистрации,
профиля, подписки, оплаты, пополнения баланса, рефералов и поддержки. Бот —
тонкий клиент backend API: он не хранит бизнес-состояние и не отправляет
технические уведомления в Telegram. Пользовательские команды и кнопки работают
только в личном чате с ботом.

## Оглавление

- [Обзор системы](#обзор-системы)
- [Быстрый старт](#быстрый-старт)
- [Документация](#документация)

## Обзор системы

Бот принимает апдейты Telegram через long polling, показывает
локализованные (RU/EN) экраны и выполняет все действия через backend:
подписки, платежи Telegram Stars, Platega, Heleket, Moxin, 2328 Pay и cisPay,
промокоды, предложения со скидкой и разовым бесплатным тарифом за подписку на
Telegram-сообщество, кампанийные ссылки, устройства, технические работы и
отчёты об ошибках.

```text
Пользователь Telegram
        ↓
Bot (aiogram, long polling)
        ↓ X-Internal-Key
Backend API
        ↓
PostgreSQL / Remnawave / платёжные системы
```

## Быстрый старт

```bash
cp .env.example .env
chmod 600 .env
```

Заполните в `.env` `BOT_TOKEN`, `BOT_USERNAME`, `INTERNAL_API_KEY` и
`WEB_APP_URL` (публичный HTTPS URL кабинета). Backend должен быть запущен,
доступен по `BACKEND_URL` и принимать тот же `INTERNAL_API_KEY`. Если backend
работает на этом же Docker-хосте, подключите его к сети `ttxvpn-network` под
именем `backend`. Для удалённого backend используйте HTTPS; требования к
совместимости версий собраны в [руководстве по деплою](docs/deployment.md).

Перед стартом создайте сеть, соберите образ и проверьте настройки. Проверка
конфигурации не запускает polling:

```bash
set -e
if ! docker network inspect ttxvpn-network >/dev/null 2>&1; then
  docker network create ttxvpn-network
fi
docker compose config --quiet
docker compose build bot
docker compose run --rm --no-deps --entrypoint python bot -m config
docker compose up -d
docker compose ps
docker compose logs --tail=100 bot
```

`docker compose ps` должен показывать работающий `bot`; в логах ожидаются
сообщения запуска и polling guard. Для одного `BOT_TOKEN` должен работать
только один экземпляр бота.

## Документация

Полная карта документации — [docs/README.md](docs/README.md).

- [Архитектура](docs/architecture.md)
- [Структура проекта](docs/project-structure.md)
- [Конфигурация](docs/configuration.md)
- [Безопасность и секреты](docs/security-and-secrets.md)
- [Запуск и деплой](docs/deployment.md)
- [API](docs/api.md)
- [Тестирование](docs/testing.md)
- [Эксплуатация и диагностика](docs/operations.md)
