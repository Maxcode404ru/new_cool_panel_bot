# Обновление со старых версий

Шаги обновления для установок, схема которых ниже `088` (до v2.0.0):
версионные требования v1.14.0–v1.17.1 и однократные шаги для схем ниже `080`.
Полный порядок ручного обновления — в [deployment.md](deployment.md#обновление-и-откат);
совместимость и таблица отката — в [релизах](releases.md).

## Оглавление

- [Обновление до v1.17.1](#обновление-до-v1171)
- [Обновление до v1.17.0 (087)](#обновление-до-v1170-087)
- [Обновление до v1.16.0 (086)](#обновление-до-v1160-086)
- [Обновление до v1.15.0 (085)](#обновление-до-v1150-085)
- [Обновление до v1.14.4](#обновление-до-v1144)
- [Обновление до v1.14.3](#обновление-до-v1143)
- [Обновление до v1.14.2](#обновление-до-v1142)
- [Обновление до v1.14.1](#обновление-до-v1141)
- [Обновление до v1.14.0 (080–084)](#обновление-до-v1140-080084)
- [Обновление до 079: PITR_CONFIG_API_KEY](#обновление-до-079-pitr_config_api_key)
- [Обновление до 077 и 078](#обновление-до-077-и-078)
- [Обновление до Moxin (071)](#обновление-до-moxin-071)
- [Обновление с v1.2.0](#обновление-с-v120)

## Обновление до v1.17.1

Без миграций (head `087`). Порт API на хосте по умолчанию — `53080` вместо
`58080` (`BACKEND_PORT`); порт контейнера `8080` и адреса внутри Docker-сети
(`http://backend:8080` у frontend и bot) не меняются.

- `.env` с явным `BACKEND_PORT=58080` сохраняет прежний порт; для перехода
  замените значение на `53080`.
- Без `BACKEND_PORT` в `.env` контейнер после обновления слушает `53080`:
  upstream host nginx API-домена нужно переключить в том же окне.

Порядок: обновить `BACKEND_PORT`, поменять upstream nginx на
`127.0.0.1:53080` ([пример](examples/nginx-backend.conf.example)), выполнить backend update по [runbook](deployment.md#обновление-и-откат).
Владелец host proxy отдельно выполняет `nginx -t` и `systemctl reload nginx`.
До согласованной смены upstream API-домен может отвечать `502`.

```bash
grep -n '^BACKEND_PORT' .env
sed -i 's/^BACKEND_PORT=58080$/BACKEND_PORT=53080/' .env
ss -ltn | grep -E ':(53080|58080) '
curl http://127.0.0.1:53080/api/health/ready
```

Откат на v1.17.0 — `git checkout v1.17.0`; порт задаёт `.env`, поэтому вместе
с ним верните `BACKEND_PORT` и upstream nginx, если меняли их.

## Обновление до v1.17.0 (087)

Миграция `087` аддитивная: колонки `revision`, `edited_at`, `deleted_at` в
`broadcasts` и таблица `broadcast_deliveries`
([справочник миграций](database-migrations.md#087--доставки-рассылок)); применяется
автоматически, новых переменных `.env` нет. Перед обновлением создайте и
проверьте резервную копию БД. При обновлении с версии ниже v1.16.0 сначала
выполните шаги [v1.16.0](#обновление-до-v1160-086).

Порядок: backend v1.17.0 первым, затем frontend и bot в любом порядке.
Изменения API аддитивные: новые маршруты `PATCH`/`DELETE
/api/admin/broadcasts/{broadcast_id}`, новые поля `edited_at`, `deleted_at`,
`telegram_pending_count` в `BroadcastOut` и `edited_at` в новостях кабинета.
Текущий frontend и bot работают с v1.17.0 без изменений; редактирование и
удаление в админ-панели появятся с релизом frontend (`FRONTEND_SYNC.md`).
`POST /api/admin/broadcasts` теперь отклоняет текст длиннее лимита Telegram
(`422 broadcast_body_too_long`) и `scheduled_at` без часового пояса.

Новая задача scheduler `broadcast_telegram_sync` (каждые 60 с) правит и
удаляет уже отправленные сообщения рассылок ([рассылки](broadcasts.md)).
Изменять и удалять в Telegram можно только рассылки, отправленные после
обновления.

Проверка после обновления, кроме общей:

```bash
docker compose exec backend alembic current
docker compose logs --since 10m scheduler | grep -E 'Broadcast Telegram sync enabled'
```

`alembic current` показывает `087 (head)`.

## Обновление до v1.16.0 (086)

Миграция `086` аддитивная: nullable-поля спора в `payments` и заморозки
подписки в `users`, применяется автоматически; новых переменных `.env` нет.
Перед обновлением создайте и проверьте резервную копию БД. При обновлении с
версии ниже v1.15.0 сначала выполните шаги [v1.15.0](#обновление-до-v1150-085).

Порядок: backend v1.16.0 первым, затем frontend и bot в любом порядке. Новые
поля ответов (`display_name`, `discount_percent`, `current_plan_display_name`,
`subscription_frozen_at`, `subscription_frozen_seconds`, `disk_used_bytes`,
`disk_free_bytes`) и параметр `lang` у `GET /api/me` и
`GET /api/me/subscription` необязательные: frontend v1.13.0 и bot v1.5.0
работают с v1.16.0 без изменений.

`backend` получает read-only bind mount `./README.md`
([файловая система установки](deployment.md#файловая-система-установки)),
поэтому `up -d --build` пересоздаёт контейнер; `README.md` должен быть в
checkout.

Новые задачи scheduler:

- `balance_hold_sweep` (каждую минуту) замораживает действующую подписку при
  `balance < 0` ([споры и заморозка](payment-disputes.md)). Перед обновлением
  проверьте, что таких пользователей нет, иначе их подписки будут
  приостановлены в первую минуту после старта:

  ```bash
  docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT id, telegram_id, balance FROM users WHERE balance < 0 AND subscription_status = '\''active'\'' AND subscription_expires_at > now() ORDER BY id"'
  ```

- `inactive_device_cleanup` (каждый час, первый проход через час после старта)
  удаляет на панели Remnawave устройства без обновления подписки более 30 суток
  у действующих подписок ([устройства](devices.md#автоматическое-удаление)).
  Удалённые устройства и их локальные названия не восстанавливаются.

Проверка после обновления, кроме общей:

```bash
docker compose exec backend alembic current
docker compose logs --since 10m scheduler | grep -E 'Balance hold sweep|Inactive device cleanup'
```

`alembic current` показывает `086 (head)`.

## Обновление до v1.15.0 (085)

Миграция `085` применяется автоматически; новых переменных `.env` нет. Перед
обновлением создайте и проверьте резервную копию БД.

Порядок обновления сервисов в одном окне: backend v1.15.0 → сразу frontend
v1.13.0 → bot с ID `2328pay`. Frontend v1.13.0 работает только с backend
v1.15.0, а frontend до v1.13.0 не может создавать платежи 2328 Pay на новом
backend. Bot до перехода на `2328pay` скрывает способ оплаты 2328 Pay,
остальные способы оплаты работают.

Миграция `085` меняет технический ID провайдера 2328 Pay с `pay2328` на
`2328pay` в платежах, способах оплаты, настройках провайдера и именах
зашифрованных секретов (`2328pay_merchant_id`, `2328pay_api_key`); новых
переменных `.env` нет. Вместе с ID меняются маршруты и коды ошибок:
`/api/me/subscription/purchase/2328pay`, `/api/me/balance/topup/2328pay`,
`/api/payments/2328pay/{create,topup,check/{payment_id}}`, webhook `/api/2328pay`,
`/api/admin/payment-providers/2328pay`, `2328pay_not_configured` и т. п. Это
несовместимое изменение контракта: frontend и bot должны перейти на новые
маршруты и значение `provider=2328pay` в том же окне обновления.

Сохранённый webhook-путь по умолчанию `/api/pay2328` переводится на
`/api/2328pay`; изменённый администратором путь сохраняется. Счета,
выставленные до обновления, отправляют callback на прежний путь и получают
`404`: их статус подтверждает периодическая проверка платежей (по умолчанию
раз в `check_interval_minutes`, 10 минут).

Откат: пока checkout-нута новая версия, остановите `backend` и `scheduler`,
выполните `alembic downgrade 084` — строки и секреты получают прежний ID
`pay2328`, затем переключитесь на старый commit или tag.

## Обновление до v1.14.4

Хотфикс без миграций (head `084`) и без новых переменных `.env`; frontend и bot
не меняются. При обновлении с v1.14.2 выполните также шаги
[v1.14.3](#обновление-до-v1143): проверку `.env` и резервную копию перед
пересозданием `postgres`.

Первый шаг основной синхронизации Remnawave (каждые
`STATS_SYNC_INTERVAL_MINUTES`) удаляет из тарифов squads, которых нет на
панели Remnawave, и запускает обновление пользователей тарифа; тариф, в котором
не осталось бы squads, не меняется
([диагностика](operations.md#squads-тарифа-отсутствуют-в-remnawave)). Новое
событие уведомлений `plan_squads_removed` включено по умолчанию. После
ближайшей синхронизации проверьте:

```bash
docker compose logs --since 2h scheduler | grep -E 'removed squads|keeps squads|Plan-drift'
```

## Обновление до v1.14.3

Хотфикс без миграций (head `084`) и без новых переменных `.env`; frontend и bot
не меняются. Основная синхронизация Remnawave не отправляет PATCH активным
пользователям тарифа, squads которого нет на панели, и пишет одну строку
`ERROR` на тариф ([диагностика](operations.md#squads-тарифа-отсутствуют-в-remnawave)).
Сами squads тарифа исправляются в админ-панели.

Preflight `backend` и `scheduler` останавливает запуск, если в `.env` остался
placeholder `<NAME>` (кроме прежнего `PITR_CONFIG_API_KEY=<REQUIRED_WHEN_PITR_ENABLED>`),
`POSTGRES_PASSWORD` пустой или `ALLOWED_ORIGINS` не содержит HTTP(S) origin.
Проверка до обновления (вывод должен быть пустым):

```bash
grep -n '=<[A-Z0-9_]*>$' .env | cut -d= -f1 | grep -v PITR_CONFIG_API_KEY
grep -c '^POSTGRES_PASSWORD=.\+' .env
```

Вторая команда должна вывести `1`. Образ `ttxvpn/postgres-pitr:18` меняется
(проверка `POSTGRES_PASSWORD` в `pitr-entrypoint.sh`), поэтому `docker compose
up -d --build` пересоздаёт `postgres` и `pgbackrest`: backend и scheduler
кратковременно теряют соединение с БД. Перед обновлением создайте резервную
копию.

## Обновление до v1.14.2

Хотфикс 2328 Pay без миграций (head `084`) и без новых переменных `.env`;
frontend и bot не меняются. Backend принимает ссылки оплаты на `pay.2328.io`.
После обновления создайте платёж 2328 Pay и убедитесь, что открывается
страница оплаты.

## Обновление до v1.14.1

Хотфикс платежей без миграций (head остаётся `084`) и без новых переменных
`.env`; frontend и bot не меняются. После обновления проверьте создание
платежа Moxin (ссылка открывается на `moxin.io`) и 2328 Pay. Если 2328 Pay
отклоняет ответ, строка `2328 Pay invoice creation failed` в WARNING-логе
называет поле и полученное значение
([диагностика](2328pay-integration.md#диагностика-ошибок-создания)).

## Обновление до v1.14.0 (080–084)

Миграции `080`–`084` применяются автоматически; новых переменных `.env` нет.
Перед обновлением создайте и проверьте бэкап БД: `080` переносит изображения
обращений в отдельную таблицу.

- Из `postgres` убран общий `env_file`, поэтому `docker compose up -d`
  пересоздаёт контейнер PostgreSQL: база кратко перезапустится (см.
  [runbook](deployment.md#обновление-и-откат)). Именованные volumes сохраняются.
- `scheduler` и `pgbackrest` получают постоянные имена `ttxvpn-scheduler` и
  `ttxvpn-pgbackrest`; Compose заменяет прежние контейнеры с суффиксом `-1`.
- Для 10 изображений в сообщении поддержки поднимите `client_max_body_size`
  маршрутов сообщений поддержки до `110m` в nginx backend
  ([пример](examples/nginx-backend.conf.example)). До этого frontend держит
  `SUPPORT_MULTI_IMAGE_ENABLED=false`.
- 2328 Pay не включается сам: нужны учётные данные, провайдер и способ оплаты
  `pay2328/crypto` в админ-панели (с миграции `085` — `2328pay/crypto`,
  [интеграция](2328pay-integration.md)).
- Порядок обновления сервисов: backend → frontend v1.12.0 → bot v1.5.0.

## Обновление до 079: PITR_CONFIG_API_KEY

С миграцией `079` `GET /api/system/pitr-config` перестаёт принимать
`INTERNAL_API_KEY`. Перед перезапуском добавьте в `.env` отдельный
`PITR_CONFIG_API_KEY` (не меньше 32 символов, например `openssl rand -hex 32`).
Из окружения `postgres` убран `INTERNAL_API_KEY`: нужен отдельный
согласованный шаг пересоздания PostgreSQL/pgBackRest после остановки писателей
и проверенного backup по runbook. База кратко перезапустится; volumes сохраняют. Без ключа backend и PITR запускаются, но `pgbackrest`
не получает новые S3-настройки и использует последние сохранённые. После
перехода смените S3-ключ резервных копий в админ-панели.

## Обновление до 077 и 078

Миграции применяются автоматически до запуска API, новых переменных нет. После
запуска проверьте `/api/health/ready`, список платёжных провайдеров и
сохранённые настройки сообщества и кампаний. Downgrade `078` удаляет
регистрационные снимки бонусов и клеймы бесплатного community-тарифа
([078](database-migrations.md#078--кампании-и-преимущества-сообщества)).

## Обновление до Moxin (071)

Выполните [runbook обновления](deployment.md#обновление-и-откат), включая
остановку обоих писателей и проверенный backup. Миграция `071`
выполняется до запуска API; scheduler запускается после проверки схемы/API. Проверьте readiness и `GET /api/moxin`; ключи и
способы оплаты автоматически не включаются. Миграция `101` переименует
технический ID провайдера с `datagio` на `moxin`, включая секреты и путь
webhook по умолчанию. Frontend подключается по
[контракту Moxin](moxin-integration.md). Новые переменные `.env` не нужны.

## Обновление с v1.2.0

Перед `git checkout` новой версии:

1. Создайте и проверьте бэкап БД, сохраните копию `.env` вне сервера.
2. Добавьте в `.env` шесть ключей: `APP_ENCRYPTION_KEY_AUTH`,
   `APP_ENCRYPTION_KEY_TELEGRAM`, `APP_ENCRYPTION_KEY_PAYMENTS`,
   `APP_ENCRYPTION_KEY_STORAGE`, `APP_ENCRYPTION_KEY_INTEGRATIONS`,
   `APP_ENCRYPTION_KEY_SESSION`; каждое значение — отдельной командой
   `openssl rand -base64 32`.
3. Не удаляйте переменные предыдущей версии: при первом запуске backend
   переносит их в БД. `JWT_SECRET` обязателен и должен совпадать со значением
   frontend: без него backend не запустится, с другим значением не работает вход
   в кабинет. Сохраните `AUTH_PROVIDER_ENCRYPTION_KEY` (им зашифрованы
   сохранённые OpenID-секреты), `REMNAWAVE_URL`, `REMNAWAVE_API_KEY`,
   `HELEKET_*`, `PLATEGA_*`, `STARS_TO_RUB_RATE`, `GOOGLE_*`, `YANDEX_*`,
   `DISCORD_*`, `NOTIFICATION_CHAT`, `ERROR_CHAT`, `S3_BACKUP_*` и
   `DATABASE_BACKUP_PASSWORD`.
4. Для миграции `065` временно сохраните `PAYMENT_WEBHOOK_BASE_URL`,
   `PAYMENT_CHECK_INTERVAL_MINUTES`, `PAYMENT_CHECK_MAX_HOURS`,
   `PAYMENT_CHECK_COOLDOWN_SECONDS`, `PAYMENT_RECREATE_COOLDOWN_SECONDS`,
   `BALANCE_TOPUP_MAX_AMOUNT` и `REFERRAL_*`. После проверки разделов
   «Коммерция → Настройка платежей» и «Маркетинг → Партнёрская программа» их
   можно удалить.

Backend проверяет ключи шифрования до миграций. При отсутствующем или неверном
ключе в логе появляется `CONFIGURATION ERROR`, backend останавливается, схема
не меняется: исправьте `.env` и повторите запуск.

Далее выполните [единый runbook](deployment.md#обновление-и-откат) для
выбранного tag/SHA с ожидаемыми head/version. Для исторического v1.3.0
учтите его состав сервисов: отдельного scheduler в нём ещё нет.

После запуска:

1. Пройдены проверки head/version/health и свежих логов из runbook; одного
   HTTP 200 недостаточно.
2. В админ-панели проверьте статусы Remnawave, платёжных систем, S3 и OpenID.
3. Задайте токен технического бота: до этого служебные уведомления, отчёты об
   ошибках и бэкапы в Telegram не отправляются, основной бот для них не
   используется.
4. Разверните frontend v1.3.0: он передаёт backend адрес пользователя. Если
   frontend на другом хосте, укажите его исходящий адрес в
   `TRUSTED_PROXY_NETWORKS`.
5. Удаляйте legacy-переменные только после проверки п. 2 и только если откат
   на v1.2.0 больше не нужен. `JWT_SECRET` и `APP_ENCRYPTION_KEY_*` не
   удаляются. Ключи шифрования не меняются без процедуры ротации.
