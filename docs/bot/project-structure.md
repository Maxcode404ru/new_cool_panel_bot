# Структура проекта

Дерево репозитория и ответственность каталогов и модулей. Межсервисные границы
описаны в [архитектуре](architecture.md).

## Дерево

```text
services/bot/
├── Dockerfile
├── .dockerignore
├── .gitignore
├── config.py
├── main.py
├── version.py
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
├── handlers/
│   ├── __init__.py
│   ├── abuse.py
│   ├── community_offer.py
│   ├── login.py
│   ├── menu.py
│   ├── promo.py
│   ├── reply_menu.py
│   ├── settings.py
│   ├── start.py
│   ├── stars_flow.py
│   ├── support.py
│   └── payment/
│       ├── __init__.py
│       ├── common.py
│       ├── devices.py
│       ├── gifts.py
│       ├── providers.py
│       ├── stars.py
│       └── topup.py
├── keyboards/
│   ├── __init__.py
│   ├── inline.py
│   └── reply.py
├── locales/
│   ├── emoji.json
│   ├── en.json
│   └── ru.json
├── middlewares/
│   ├── __init__.py
│   ├── bot_unblock.py
│   ├── i18n.py
│   ├── private_chat.py
│   └── throttling.py
├── scripts/
│   └── release_stats.py
├── services/
│   ├── __init__.py
│   ├── api.py
│   ├── backend_health.py
│   ├── payment_methods.py
│   ├── runtime_config.py
│   ├── stars_receipts.py
│   └── telegram_session.py
├── tests/
│   ├── conftest.py
│   ├── test_private_chat.py
│   ├── test_plan_catalog_pagination.py
│   └── test_*.py
└── utils/
    ├── __init__.py
    ├── emoji.py
    ├── documents.py
    ├── error_log.py
    ├── helpers.py
    ├── logging_format.py
    ├── plan_catalog.py
    └── stars_payload.py
```

Корневой `.env` (и его локальные варианты) и `*_SYNC.md` не отслеживаются Git
и не попадают в Docker-образ: контекст сборки ограничен `services/bot`, а
`.dockerignore` исключает такие файлы. Документация сервиса находится в
`docs/bot/` монорепозитория, память проекта — в корневом `AGENT.md`, история
релизов — в `docs/history/CHANGELOG-bot.md`.

## Корневые файлы

- `main.py` — запуск long polling, регистрация middleware и роутеров,
  фоновые heartbeat и передача версии.
- `config.py` — настройки процесса из `.env` ([конфигурация](configuration.md)).
- `version.py` — версия релиза, которую бот сообщает backend.
- `Dockerfile` — стадии `runtime` (непривилегированный пользователь `bot`) и
  `test` с зависимостями из `requirements-dev.txt`.

## Каталоги

- `handlers/` — пользовательские сценарии: регистрация и согласие, меню и
  профиль, промокоды и предложение сообщества, настройки, поддержка,
  fallback-вход в кабинет и legacy-приватные действия владельца по оповещениям
  об абьюзе.
- `handlers/payment/` — оплата по сценариям: `providers.py` (подписка через
  баланс, Heleket, Platega, Moxin, 2328 Pay, cisPay, Anore, RollyPay и ручная
  проверка платежа),
  `topup.py` (пополнение баланса), `stars.py` (Telegram Stars), `gifts.py`
  (каталог, подтверждение и оплата подарка), `devices.py`
  (дополнительные устройства), `common.py` (общие состояния, строки сумм,
  сообщения счетов и ошибок).
- `handlers/stars_flow.py` — общий резерв Stars, payload и отправка счетов для
  платёжных сценариев и deep link `/start`; вынесен из пакета `payment`, чтобы
  `start.py` не создавал циклический импорт.
- `keyboards/` — inline- и reply-клавиатуры; формат callback-данных задан в
  `inline.py`.
- `locales/` — RU/EN-тексты и карта custom emoji.
- `middlewares/` — личный чат для пользовательских сценариев, язык пользователя,
  throttling и сброс признака блокировки бота.
- `services/api.py` — единственный HTTP-клиент backend и карта ошибок, явные
  таймауты, общий учёт сбоев и пересоздание сессии;
  `services/backend_health.py` — общее состояние доступности backend;
  `services/telegram_session.py` — ограниченный повтор доставки Telegram;
  `services/payment_methods.py` — разбор каталога способов оплаты, canonical
  `display_name`, MIR-only Platega id, ключи cisPay (`sbp`/`card_mir`/`crypto`),
  Anore (`sbp`/`card_mir`/`yoomoney`/`crypto`) и RollyPay
  (`sbp`/`card_mir`/`crypto`);
  `services/runtime_config.py` — валидация и кэш настроек из backend;
  `services/stars_receipts.py` — файловый spool и повторная доставка уже
  списанных квитанций Stars.
- `utils/` — гейты доступа и технических работ, форматирование (включая
  подписи тарифов, каталог Rich Messages и приостановленную подписку), emoji,
  компактный payload оплаты Stars, общий рендер ссылок на документы backend,
  буфер отчётов об ошибках и UTC-форматтер логов.
- `scripts/release_stats.py` — read-only статистика immutable Git-диапазона
  для [технической релизной передачи](release-management.md).
- `tests/` — тесты поведения, включая ограничение пользовательских сценариев
  личными чатами ([тестирование](testing.md)).
