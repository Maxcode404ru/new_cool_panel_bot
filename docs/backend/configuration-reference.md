# Справочник переменных окружения

Секции и порядок совпадают с `.env.example`. «По умолчанию» — значение
шаблона и runtime-валидации; `<REQUIRED>` заполняется до запуска, «пусто» —
функция отключена. Время `HH:MM` задаётся в UTC. Подготовка `.env`, формат и
базовые параметры — в [конфигурации](configuration.md).

## Оглавление

- [POSTGRESQL](#postgresql)
- [REDIS](#redis)
- [BACKEND](#backend)
- [RUNTIME SECRET ENCRYPTION](#runtime-secret-encryption)
- [CORS](#cors)
- [TELEGRAM BOT](#telegram-bot)
- [REMNAWAVE SYNC](#remnawave-sync)
- [REMNAWAVE PROFILE CLEANUP](#remnawave-profile-cleanup)
- [SUBSCRIPTION ABUSE](#subscription-abuse)
- [CABINET AUTH](#cabinet-auth)
- [MIGRATION AND AUTOPAY](#migration-and-autopay)
- [ADMIN DASHBOARD](#admin-dashboard)
- [BOT BLOCKED DETECTION](#bot-blocked-detection)
- [EXCHANGE RATE](#exchange-rate)
- [NOTIFICATIONS](#notifications)
- [LOG ROTATION](#log-rotation)
- [BACKUP](#backup)
- [WAL AND PITR](#wal-and-pitr)
- [SUPPORT](#support)
- [BROADCAST MEDIA](#broadcast-media)
- [ARCHIVED PLANS](#archived-plans)

### POSTGRESQL

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `POSTGRES_USER` | `ttxvpn` | Пользователь PostgreSQL; входит в `DATABASE_URL` backend и scheduler |
| `POSTGRES_PASSWORD` | `<REQUIRED>` | Пароль PostgreSQL. Применяется при первой инициализации тома; пустое значение или placeholder останавливают `postgres` и preflight |
| `POSTGRES_DB` | `ttxvpn` | Имя базы данных |
| `POSTGRES_PORT` | `5432` | Порт PostgreSQL внутри сети Compose; входит в `DATABASE_URL` |
| `POSTGRES_MAX_CONNECTIONS` | `300` | `max_connections` PostgreSQL; применяется при старте контейнера `postgres` |
| `POSTGRES_SHARED_BUFFERS` | `1GB` | `shared_buffers`; применяется при старте контейнера |
| `POSTGRES_EFFECTIVE_CACHE_SIZE` | `16GB` | Подсказка планировщику о кэше ОС |
| `POSTGRES_WORK_MEM` | `16MB` | `work_mem` для сортировок и хешей |
| `POSTGRES_MAINTENANCE_WORK_MEM` | `256MB` | `maintenance_work_mem` для VACUUM и индексов |
| `POSTGRES_WAL_COMPRESSION` | `lz4` | Сжатие WAL: `off`, `pglz`, `lz4`, `zstd`; снижает объём архива PITR |
| `POSTGRES_MAX_WAL_SIZE` | `4GB` | Предел WAL между чекпойнтами |
| `POSTGRES_CHECKPOINT_TIMEOUT_SECONDS` | `900` | Интервал чекпойнтов, секунды |

Все параметры применяются только при перезапуске контейнера `postgres`.

### REDIS

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `REDIS_ENABLED` | `false` | Использовать Redis (Valkey) для счётчиков rate limit и эфемерных состояний авторизации; при `false` всё идёт через PostgreSQL, как раньше |
| `REDIS_URL` | пусто | `redis://`, `rediss://` или `unix://` для backend; обязателен при `REDIS_ENABLED=true`, иначе preflight останавливает запуск |
| `REDIS_PASSWORD` | пусто | `requirepass` контейнера `redis`; при непустом значении продублируйте его в `REDIS_URL` как `redis://:PASSWORD@ttxvpn-redis:6379/0` |

Redis — вспомогательный слой: платежи, подписки и durable-задачи остаются в
PostgreSQL; при любой ошибке Redis операция возвращается на прежний путь
PostgreSQL (throttled-предупреждение в логе), readiness не зависит. Контейнер
без портов наружу и без персистентности: после перезапуска счётчики начинаются
с нуля, неоконченные коды входа и OIDC-состояния теряются — пользователь
запросит новые.

### BACKEND

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `BACKEND_PORT` | `53080` | Порт на `127.0.0.1` хоста для reverse proxy |
| `INTERNAL_API_KEY` | `<REQUIRED>` | Ключ server-to-server запросов (`X-Internal-Key`); совпадает со значением бота и frontend. Пустое значение, `change_me*` или placeholder останавливают запуск; ключ короче 32 символов только вызывает `SECURITY WARNING` — используйте не меньше 32 символов |
| `BACKEND_WORKERS` | `1` | Количество API-worker Uvicorn |
| `BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS` | `75` | 1–3600; больше `keepalive_timeout` upstream reverse proxy |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `10`, `30` | Постоянные и дополнительные соединения пула на процесс |
| `DB_POOL_TIMEOUT_SECONDS`, `DB_POOL_RECYCLE_SECONDS` | `60`, `600` | Ожидание свободного соединения и возраст соединения до пересоздания, секунды |
| `WORKER_LOCK_POOL_SIZE` | `8` | 2–32; соединения для advisory lock внутри процесса |
| `SHUTDOWN_DRAIN_SECONDS`, `SHUTDOWN_GRACEFUL_TIMEOUT` | `10`, `60` | Пауза на завершение запросов при остановке и предел graceful shutdown Uvicorn, секунды |
| `CLOUDFLARE_PROXY_ENABLED` | `false` | Доверие диапазонам Cloudflare, см. [Cloudflare proxy](configuration.md#cloudflare-proxy-для-backend) |
| `TRUSTED_PROXY_NETWORKS` | частные диапазоны и loopback | IP/CIDR через запятую, от которых принимаются forwarded-заголовки, см. [frontend-прокси](configuration.md#frontend-прокси-и-ip-пользователя) |
| `RATE_LIMIT_SHARED_IP_USERS` | `64` | Множитель лимитов, привязанных к адресу, для общих IP |

### RUNTIME SECRET ENCRYPTION

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `APP_ENCRYPTION_KEY_AUTH`, `APP_ENCRYPTION_KEY_TELEGRAM`, `APP_ENCRYPTION_KEY_PAYMENTS`, `APP_ENCRYPTION_KEY_STORAGE`, `APP_ENCRYPTION_KEY_INTEGRATIONS`, `APP_ENCRYPTION_KEY_SESSION` | `<REQUIRED>` | Ключи AES-256-GCM секретов в БД по категориям: base64 от 32 байт, отдельное значение для каждой переменной ([генерация](configuration.md#генерация-ключей)) |

### CORS

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `ALLOWED_ORIGINS` | `<REQUIRED>` | HTTP(S)-origin frontend через запятую, например `https://cabinet.example.com`. Первый корректный HTTP(S)-origin используется для ссылок документов, первый корректный HTTPS-origin — для branding API и bot-ссылок ([подробнее](api.md#публичный-бренд-проекта)); при смене публичного домена обновите первую запись |

### TELEGRAM BOT

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `BOT_TOKEN` | `<REQUIRED>` | Токен основного бота. Пустое значение, `change_me*` или placeholder останавливают backend и scheduler до миграций. Без рабочего бота не работают вход по коду, Telegram Mini App, сообщения пользователям и проверка блокировки |
| `TECH_BOT_API_URL` | пусто | HTTP(S)-адрес собственного Bot API для технического бота, см. [Local Bot API](configuration.md#local-bot-api) |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | пусто | Идентификаторы приложения Telegram для local Bot API; задаются только вместе |
| `COMPOSE_PROFILES` | пусто | Профили Compose; `local-bot-api` запускает `telegram-bot-api` |

### REMNAWAVE SYNC

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `STATS_SYNC_INTERVAL_MINUTES` | `240` | Интервал основной синхронизации, минуты |
| `REMNAWAVE_HEALTH_CHECK_INTERVAL` | `60` | Интервал проверки доступности панели, секунды |
| `REMNAWAVE_CONNECT_TIMEOUT_SECONDS`, `REMNAWAVE_POOL_TIMEOUT_SECONDS` | `2.0`, `2.0` | Таймауты HTTP-клиента: больше 0, не больше 30 секунд |
| `REMNAWAVE_READ_TIMEOUT_SECONDS`, `REMNAWAVE_WRITE_TIMEOUT_SECONDS` | `8.0`, `5.0` | Таймауты HTTP-клиента: больше 0, не больше 120 секунд |
| `REMNAWAVE_MAX_RETRIES` | `2` | 0–3 повторов GET-запросов |
| `REMNAWAVE_RETRY_BASE_DELAY_SECONDS`, `REMNAWAVE_RETRY_MAX_DELAY_SECONDS` | `0.25`, `5.0` | Базовая (0–10) и предельная (больше 0, не больше 60) задержка повтора, секунды |
| `REMNAWAVE_DEVICES_CACHE_TTL_SECONDS`, `REMNAWAVE_DEVICES_STALE_TTL_SECONDS` | `10`, `300` | Свежесть кэша устройств (0–300) и срок выдачи stale-кэша при сетевой ошибке (0–3600), секунды |
| `REMNAWAVE_DEVICES_CACHE_MAX_ENTRIES` | `2048` | 0–10000 записей кэша устройств |
| `REMNAWAVE_NODE_SYNC_ENABLED`, `REMNAWAVE_NODE_SYNC_INTERVAL_SECONDS` | `true`, `3600` | Синхронизация списка узлов и её интервал, секунды |
| `REMNAWAVE_SESSION_SYNC_ENABLED` | `false` | Синхронизация активных сессий и IP-адресов |
| `REMNAWAVE_IP_JOB_POLL_TIMEOUT_SECONDS`, `REMNAWAVE_SESSION_SYNC_CONCURRENCY` | `60`, `4` | Ожидание результата job ноды, секунды; нод одновременно (1–32) |
| `PLAN_SYNC_INTERVAL_SECONDS`, `PLAN_SYNC_BATCH_SIZE` | `60`, `100` | Интервал проверки изменений тарифов, секунды; пользователей в партии |
| `PLAN_SYNC_MAX_ATTEMPTS`, `PLAN_SYNC_RETRY_DELAY_SECONDS` | `3`, `60` | Повторы после ошибки; базовая задержка удваивается с каждой попыткой |

### REMNAWAVE PROFILE CLEANUP

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `REMNAWAVE_PROFILE_CLEANUP_INTERVAL_SECONDS`, `REMNAWAVE_PROFILE_CLEANUP_BATCH_SIZE` | `30`, `20` | Интервал scheduler-задачи очистки вторичных профилей Remnawave, секунды (1–3600), и заданий за тик (1–200) |
| `REMNAWAVE_PROFILE_CLEANUP_MAX_ATTEMPTS`, `REMNAWAVE_PROFILE_CLEANUP_RETRY_BASE_SECONDS`, `REMNAWAVE_PROFILE_CLEANUP_RETRY_MAX_SECONDS` | `6`, `60`, `3600` | Предел автоматических попыток (1–50), базовая и максимальная экспоненциальная задержка повтора, секунды; после исчерпания задание получает `blocked` и требует операторского разбора |

Эти параметры получает scheduler, где выполняется задача очистки; backend их
не получает. Пустое значение не отключает задачу: используются defaults.

### SUBSCRIPTION ABUSE

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `ABUSE_CHECK_ENABLED` | `true` | Часовая проверка активных подписок на превышение уникальных IP; при `false` задача не регистрируется в scheduler |
| `ABUSE_IP_WINDOW_MINUTES` | `90` | Окно, в котором считаются уникальные IP пользователя, минуты (5–1440) |
| `ABUSE_REFRESH_IP_CACHE` | `true` | Перед проверкой обновлять снимок активных IP из Remnawave; при `false` используется последний снимок |

Проверка сравнивает уникальные IP со строгим превышением действующего лимита
устройств. Состояние и действия описаны в [API](api.md#абьюз-подписок), а
уведомление — в [Telegram-ботах](telegram-bots.md).

### CABINET AUTH

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `OWNER_ID` | `<REQUIRED>` | Числовой Telegram ID владельца. Пустое значение, placeholder или нечисловое значение останавливают backend и scheduler до миграций |
| `OAUTH_REDIRECT_BASE_URL` | пусто | Необязательный bare HTTP(S)-origin для одного builder'а callback'ов. При пустом значении используется первый HTTPS-origin из `ALLOWED_ORIGINS`; итоговый адрес — `<base>/api/auth/<provider>/callback` для Telegram, Google, Yandex, Discord и GitHub. Путь `/api`, query, fragment, credentials и пробелы отклоняются |
| `TELEGRAM_OIDC_STATE_TTL_SECONDS` | `600` | Срок жизни state входа OIDC/OpenID, секунды |
| `JWT_SECRET` | `<REQUIRED>` | Секрет подписи сессий HS256: не короче 32 символов, совпадает с `JWT_SECRET` frontend |
| `JWT_EXPIRE_HOURS` | `168` | Срок JWT по умолчанию, часы |
| `TELEGRAM_LOGIN_CODE_TTL_SECONDS` | `600` | Срок жизни кода входа через бота, секунды |

OAuth client ID/secret Telegram, Google, Yandex, Discord и GitHub в `.env` не
задаются. Они хранятся только в `auth_provider_settings` и вводятся через
`/api/admin/auth-providers`; secret шифруется `APP_ENCRYPTION_KEY_AUTH`.

### MIGRATION AND AUTOPAY

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `MIGRATION_UPLOAD_MAX_MB` | `100` | Максимальный размер загружаемого бэкапа Bedolaga, МБ |
| `AUTOPAY_CHECK_INTERVAL_MINUTES` | `15` | Интервал проверки автосписания, минуты |

### ADMIN DASHBOARD

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `BOT_HEARTBEAT_INTERVAL_SECONDS` | `30` | Интервал heartbeat бота, целое от 5 до 300; бот считается недоступным после трёх пропущенных интервалов. Действующее значение хранится в админ-панели (`GET/PATCH /api/admin/settings/bot`); переменная задаёт его при первом старте, пока администратор не изменил настройку. Первый heartbeat после старта backend открывает readiness; последующая потеря бота readiness не меняет |

### BOT BLOCKED DETECTION

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `BOT_BLOCKED_CHECK_ENABLED` | `true` | Ежедневная проверка пользователей, заблокировавших основного бота |
| `BOT_BLOCKED_CHECK_TIME` | `06:00` | Время запуска, `HH:MM` |
| `BOT_BLOCKED_CHECK_BATCH_SIZE`, `BOT_BLOCKED_CHECK_BATCH_DELAY_SECONDS` | `25`, `1.0` | Пользователей в пакете и пауза между пакетами, секунды |

### EXCHANGE RATE

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `EXCHANGE_RATE_SYNC_ENABLED`, `EXCHANGE_RATE_SYNC_TIME` | `true`, `23:00` | Ежедневное обновление курса USD/RUB и время запуска, `HH:MM` |

### NOTIFICATIONS

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `ERROR_REPORT_INTERVAL_MINUTES` | `5` | Интервал сводки ошибок в чат ошибок, минуты (не меньше 1) |
| `NOTIFY_TIMEZONE` | `Europe/Moscow` | Часовой пояс IANA для времени в служебных сообщениях |

### LOG ROTATION

В Compose путь журналов фиксирован: `/app/logs`. Имена файлов могут задаваться
переменными `LOG_INFO_FILE`, `LOG_WARNING_FILE`, `LOG_ERROR_FILE`,
`LOG_PAYMENT_FILE`, `LOG_FRONTEND_FILE` и `LOG_BOT_FILE`. Архивация выполняется
всегда после 00:00 UTC; конфигурация политики — в панели.

### BACKUP

Расписание БД, хранение, сжатие и интеграции задаются в панели, не в `.env`.
Каталоги `/app/backups` и `/app/logs` размещены в именованных Docker volumes.
Подробнее — в [резервном копировании](backup-and-pitr.md).

### WAL AND PITR

`PITR_ENABLED`, `PITR_CIPHER_PASS`, `PITR_S3_DIR`, `PITR_RETENTION_DAYS`,
`PITR_ARCHIVE_TIMEOUT_SECONDS`, `PITR_QUEUE_MAX_GB`, `PITR_BACKUP_TIME` и
`PITR_CONFIG_API_KEY` описаны в [PITR: настройки](backup-and-pitr.md#pitr-настройки).
При `PITR_ENABLED=false` `PITR_CIPHER_PASS` и `PITR_CONFIG_API_KEY` остаются
пустыми.

### SUPPORT

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `TICKET_IMAGE_MAX_MB` | `10` | Лимит в МБ для загружаемого изображения обращения и для изображения после перекодирования; длинная сторона уменьшается до 4096 px |

### BROADCAST MEDIA

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `BROADCAST_GIF_MAX_MB`, `BROADCAST_VIDEO_MAX_MB` | `15`, `50` | Максимальный размер GIF и видео рассылки, МБ |

### ARCHIVED PLANS

| Переменная | По умолчанию | Назначение и ограничения |
|---|---|---|
| `ARCHIVED_PLAN_DOWNGRADE_CHECK_ENABLED`, `ARCHIVED_PLAN_DOWNGRADE_CHECK_TIME` | `true`, `05:00` | Ежедневная проверка перевода пользователей с архивных тарифов после 30 дней и время запуска, `HH:MM` UTC; получает только scheduler |
