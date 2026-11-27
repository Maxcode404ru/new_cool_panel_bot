# Структура проекта

Дерево репозитория и ответственность каталогов и модулей. Межсервисные границы
описаны в [архитектуре](architecture.md).

## Дерево

```text
ttxvpn-bot/
├── README.md
├── AGENT.md
├── CHANGELOG.md
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .env.example
├── .gitignore
├── config.py
├── main.py
├── version.py
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
├── docs/
│   ├── README.md
│   ├── api.md
│   ├── architecture.md
│   ├── configuration.md
│   ├── design-system/
│   │   ├── README.md
│   │   ├── logging.md
│   │   ├── telegram-catalog.md
│   │   └── telegram-subscription.md
│   ├── deployment.md
│   ├── operations.md
│   ├── production-update.md
│   ├── project-structure.md
│   ├── release-management.md
│   ├── security-and-secrets.md
│   └── testing.md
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
│   ├── support.py
│   └── payment/
│       ├── __init__.py
│       ├── common.py
│       ├── devices.py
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
│   ├── spam_guard.py
│   └── throttling.py
├── scripts/
│   └── release_stats.py
├── services/
│   ├── __init__.py
│   ├── api.py
│   ├── captcha.py
│   └── payment_methods.py
├── tests/
│   ├── conftest.py
│   ├── test_private_chat.py
│   ├── test_plan_catalog_pagination.py
│   └── test_*.py
└── utils/
    ├── __init__.py
    ├── emoji.py
    ├── error_log.py
    ├── helpers.py
    ├── logging_format.py
    ├── plan_catalog.py
    └── stars_payload.py
```

Локальные файлы `.env`, `.env.*` (кроме `.env.example`) и `*_SYNC.md`
не отслеживаются Git и не попадают в Docker-образ.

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
  fallback-вход в кабинет и owner-действия по оповещениям об абьюзе.
- `handlers/payment/` — оплата по сценариям: `providers.py` (подписка через
  баланс, Heleket, Platega, Moxin, 2328 Pay, cisPay и ручная проверка платежа),
  `topup.py` (пополнение баланса), `stars.py` (Telegram Stars), `devices.py`
  (дополнительные устройства), `common.py` (общие состояния, строки сумм,
  сообщения счетов и ошибок).
- `keyboards/` — inline- и reply-клавиатуры; формат callback-данных задан в
  `inline.py`.
- `locales/` — RU/EN-тексты и карта custom emoji.
- `middlewares/` — личный чат для пользовательских сценариев, язык пользователя,
  throttling, анти-спам капча и сброс признака блокировки бота.
- `services/api.py` — единственный HTTP-клиент backend и карта ошибок;
  `services/payment_methods.py` — разбор каталога способов оплаты, canonical
  `display_name`, MIR-only Platega id и ключи cisPay (`sbp`/`card_mir`/`crypto`);
  `services/captcha.py` — состояние капчи.
- `utils/` — гейты доступа и технических работ, форматирование (включая
  подписи тарифов, каталог Rich Messages и приостановленную подписку), emoji,
  компактный payload оплаты Stars, буфер отчётов об ошибках и UTC-форматтер логов.
- `scripts/release_stats.py` — read-only статистика immutable Git-диапазона
  для [технической релизной передачи](release-management.md).
- `tests/` — тесты поведения, включая ограничение пользовательских сценариев
  личными чатами ([тестирование](testing.md)).
