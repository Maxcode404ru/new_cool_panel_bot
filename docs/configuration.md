# Конфигурация

Единая конфигурация запуска монорепозитория: один локальный корневой `.env`,
один отслеживаемый `.env.example` и явные списки переменных для каждого
контейнера. Назначение и ограничения отдельных параметров сервисов остаются в
[справочнике backend](backend/configuration-reference.md),
[конфигурации frontend](frontend/configuration.md) и
[конфигурации bot](bot/configuration.md).

## Оглавление

- [Файлы и права](#файлы-и-права)
- [Формат и порядок](#формат-и-порядок)
- [Пароль PostgreSQL и DSN](#пароль-postgresql-и-dsn)
- [Карта потребителей](#карта-потребителей)
- [Обязательные и необязательные](#обязательные-и-необязательные)
- [Build-time и runtime](#build-time-и-runtime)
- [Версия проекта](#версия-проекта)
- [Legacy-параметры](#legacy-параметры)
- [Перенос действующей конфигурации](#перенос-действующей-конфигурации)
- [Проверка](#проверка)
- [Текущий статус](#текущий-статус)

## Файлы и права

| Файл | Отслеживание | Назначение |
|---|---|---|
| `.env` | нет (`.gitignore`) | Реальные значения текущего окружения; права `0600`, владелец оператор |
| `.env.example` | да | Нейтральный шаблон: имена, секции, безопасные значения и `<REQUIRED>` |

Корневой `.env` читает только Compose для интерполяции; в контейнеры значения
попадают через явные `environment`-списки. Файл не монтируется в контейнеры и
не входит ни в один build context (`services/*`, `infrastructure/postgres`).
Старый `.env` frontend имел режим `0644`; это исходное состояние
read-only-каталога, оно не менялось. Новый корневой файл создаётся с `0600`.

## Формат и порядок

- Только заголовки секций `### SECTION ###`, строки `NAME=value` и пустые строки
  между секциями; пояснения живут в документации.
- `.env` и `.env.example` содержат одинаковые секции и имена в одинаковом
  порядке.
- `<REQUIRED>` заменяется до запуска; пустое значение допустимо только для
  необязательного параметра, отключающего свою функцию.
- Значения не исполняются как shell и не экспортируются в окружение команд.
  Скрипт переноса копирует правую часть строки дословно, поэтому quoting,
  экранированные `$`, `#`, пробелы и пустые значения сохраняют семантику
  Compose. Сложное значение, которое нельзя безопасно выразить в env,
  передаётся файлом.

## Пароль PostgreSQL и DSN

Compose собирает `DATABASE_URL` как
`postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:${POSTGRES_PORT}/${POSTGRES_DB}`.
Пароль подставляется в URL дословно, поэтому зарезервированные символы URL
(`@`, `:`, `/`, `?`, `#`, `%`, `+`, пробел) в будущем пароле могут исказить
разбор DSN. Действующие credentials и их семантику не меняем; при будущей
ротации выбирайте безопасный алфавит или подтверждённое проверкой
подключения URL-кодирование. Значение пароля никогда не выводится.

## Карта потребителей

Корневой `.env` обслуживает весь стек, но каждый контейнер получает только
свои переменные. Полный список проверяется скриптом
`scripts/env/check-compose-env.py`.

| Сервис | Получает |
|---|---|
| `postgres` (`ttxvpn-database`) | `POSTGRES_*`, параметры PostgreSQL, `PITR_*` для WAL-архивации; не получает JWT, internal key, bot token, ключи шифрования |
| `backend` | общее ядро backend и API-специфичные параметры: preflight-секреты, пул БД, worker-настройки, OIDC/JWT, лимиты загрузок, `PITR_CONFIG_API_KEY` |
| `scheduler` | общее ядро backend и scheduler-специфичные параметры: синхронизации Remnawave/тарифов/курса, autopay, cleanup-задачи, legacy backup-настройки |
| `redis` (`ttxvpn-redis`) | только `REDIS_PASSWORD` |
| `pgbackrest` | реквизиты PITR, `POSTGRES_USER`/`POSTGRES_DB`, `BACKEND_URL`, `PITR_CONFIG_API_KEY` |
| `frontend` | `FRONTEND_PORT`, `NEXT_*`, `DISABLE_CSP`, `BACKEND_INTERNAL_URL`, `INTERNAL_API_KEY`, `JWT_SECRET`, `SUPPORT_MULTI_IMAGE_ENABLED` |
| `bot` | `BOT_TOKEN`, `BOT_USERNAME`, `BACKEND_URL`, `INTERNAL_API_KEY` |
| `telegram-bot-api` (профиль `local-bot-api`) | `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_LOCAL` |

Общие контракты: `INTERNAL_API_KEY` (backend, scheduler, frontend, bot),
`JWT_SECRET` (backend, scheduler, frontend), `BOT_TOKEN` (backend, scheduler,
bot). Значения этих пар/троек должны совпадать. `BACKEND_URL` (bot) и
`BACKEND_INTERNAL_URL` (frontend) остаются разными переменными с одинаковым
локальным адресом `http://backend:8080`.

Backend и scheduler используют один образ и один код, поэтому их списки
пересекаются в общем ядре (preflight проверяет одни и те же обязательные
ключи в обоих процессах), но различаются: API-настройки не передаются
scheduler, а scheduler-задачи, autopay, cleanup и legacy backup-параметры не
передаются backend. Исключения и владелец каждой переменной фиксируются в
списках Compose и проверяются тестом покрытия.

## Обязательные и необязательные

`<REQUIRED>` в шаблоне: `POSTGRES_PASSWORD`, `INTERNAL_API_KEY`, шесть
`APP_ENCRYPTION_KEY_*`, `ALLOWED_ORIGINS`, `BOT_TOKEN`, `OWNER_ID`,
`JWT_SECRET`, `NEXT_PUBLIC_SITE_URL`, `BOT_USERNAME`. Остальные параметры имеют
безопасное значение по умолчанию из runtime-валидации или Compose; пустое
значение отключает соответствующую необязательную функцию (PITR, Redis,
local Bot API, S3/уведомления из БД).

Настройки, управляемые в БД (платёжные реквизиты, S3, Remnawave, OAuth
providers, Turnstile, чаты уведомлений, тарифы), не становятся env-overrides
в этом шаблоне.

## Build-time и runtime

Frontend встраивает в сборку только публичные значения: `NEXT_PUBLIC_SITE_URL`,
`NEXT_PUBLIC_BOT_USERNAME`, `NEXT_TELEMETRY_DISABLED`, `DISABLE_CSP`. Их
изменение требует пересборки образа; секретов среди них нет. Остальные
значения читаются при запуске. Передача build/runtime-конфигурации в GHCR
относится к Stage 09.

## Версия проекта

Версия проекта — не переменная окружения: единственный источник
`VERSION` в корне репозитория, зеркала обновляет и проверяет
`scripts/release/version.py` ([релизы](releases.md)). Значение `APP_VERSION`
из старого `.env` или окружения контейнера игнорируется: backend читает
версию установленного кода.

## Legacy-параметры

`LOG_ROTATION_TIME`, `DATABASE_BACKUP_TIME` и `LOG_BACKUP_DIR` сохраняются в
`.env` для совместимости, но текущий код их не читает. Настройки ротации
`LOG_ROTATION_KEEP_DAYS`, `LOG_ROTATION_COMPRESS`,
`LOG_ROTATION_SEND_TELEGRAM` и `LOG_ROTATION_CHAT_ID` получает только
`scheduler`; `LOG_ROTATION_ENABLED`, `LOG_DIR` и `LOG_BACKUP_DIR` фиксируются
Compose (`true`, `/app/logs`, `/app/logs/archive`). Политика резервного
копирования задаётся в админ-панели; отдельной панели управления ротацией
журналов нет.

## Перенос действующей конфигурации

Команды этого раздела относятся к одноразовому переносу, выполненному при
cutover Stage 07: старые сервисные `.env` читались как источники. Повторно на
действующем DEV их не выполняйте.

Скрипт `scripts/env/merge-root-env.py` собирает корневой `.env` из исходных
сервисных файлов, не печатая значений. Его тесты на синтетических данных:
`python3 scripts/env/test_merge_root_env.py`.

```bash
python3 scripts/env/merge-root-env.py --template .env.example \
  --source /opt/ttxvpn-backend/.env --source /opt/ttxvpn-frontend/.env \
  --source /opt/ttxvpn-bot/.env --output .env --dry-run
python3 scripts/env/merge-root-env.py --template .env.example \
  --source /opt/ttxvpn-backend/.env --source /opt/ttxvpn-frontend/.env \
  --source /opt/ttxvpn-bot/.env --output .env
python3 scripts/env/merge-root-env.py --template .env.example \
  --source /opt/ttxvpn-backend/.env --source /opt/ttxvpn-frontend/.env \
  --source /opt/ttxvpn-bot/.env --output .env --check
```

Правила: атомарная запись через временный файл в том же каталоге, `umask 077`,
итоговые права `0600`; существующий файл не перезаписывается без `--force`, а с
`--force` сначала создаётся защищённая копия `.env.backup-<UTC>` с правами
`0600`. Одинаковые имена с разными значениями в источниках останавливают
перенос: конфликт решает владелец, а не скрипт. Отсутствующее в источниках
обязательное значение также останавливает перенос.

## Проверка

Статические проверки безопасны в любом окружении:

```bash
python3 scripts/env/check-compose-env.py
python3 scripts/env/test_merge_root_env.py
docker compose config --quiet
docker compose config --services
```

Команды `run` ниже проверяют уже установленный стек и используют образ
`ttxvpn-backend:latest`; на текущем хосте это действующий DEV-образ. Выполняйте
их на действующем DEV только как read-only проверки либо на изолированном
стенде:

```bash
docker compose --env-file .env run --rm --no-deps backend python -m scripts.preflight
docker compose --env-file .env run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
docker compose --env-file .env run --rm --no-deps --entrypoint python bot -m config
```

`config --quiet` не выводит значений. Не используйте полный
`docker compose config` с рабочим `.env`: он раскрывает секреты.

## Текущий статус

Корневой `.env` собран из действующих DEV-значений без ротации секретов.
Учётные данные CI/CD и pull-based деплоя не являются переменными `.env`: они
хранятся только на хосте/в GitHub и описаны в [CI/CD](ci-cd.md).
Действующий DEV переключён на монорепозиторий 2026-12-17 (Stage 07), поэтому
корневой Compose с рабочим `.env` управляет текущим DEV. Не перезапускайте и
не пересоздавайте его сервисы без runbook; для тестов используйте только
изолированный overlay с синтетическим окружением.
