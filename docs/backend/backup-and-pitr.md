# Резервное копирование и PITR

Два независимых слоя защиты данных PostgreSQL: ежедневный логический дамп
(`pg_dump`) и непрерывный архив журнала через pgBackRest (PITR). Документ
описывает устройство, настройки, мониторинг, принятые риски и процедуры
восстановления. Отправка файлов в Telegram — в [Telegram-ботах](telegram-bots.md).

## Оглавление

- [Слои резервирования](#слои-резервирования)
- [Ежедневный дамп](#ежедневный-дамп)
- [PITR: устройство](#pitr-устройство)
- [PITR: настройки](#pitr-настройки)
- [Мониторинг PITR](#мониторинг-pitr)
- [Решения и принятые риски](#решения-и-принятые-риски)
- [Замеры и расчёт объёма](#замеры-и-расчёт-объёма)
- [Timeweb S3](#timeweb-s3)
- [Диагностика загрузки S3](#диагностика-загрузки-s3)
- [Первое включение PITR](#первое-включение-pitr)
- [Эксплуатационные команды](#эксплуатационные-команды)
- [Восстановление на момент времени](#восстановление-на-момент-времени)
- [Восстановление из дампа](#восстановление-из-дампа)
- [Выключение PITR](#выключение-pitr)

## Слои резервирования

| Слой | Содержимое | Назначение |
|---|---|---|
| Архив восстановления | Дамп PostgreSQL, глобальные объекты, текущие логи, исходники backend и файлы запуска | Восстановление backend на момент создания |
| Архив логов | Закрытые журналы за день | Диагностика и история |
| PITR | Полная копия и архив WAL через pgBackRest | Восстановление на момент внутри окна PITR |

## Ежедневный дамп

Резервирование БД и логов всегда включено. Scheduler проверяет очередь каждые
30 секунд; архив логов создаётся после 00:00 UTC, архив БД — после настроенного
времени, по умолчанию 04:00 UTC. Ручной архив БД содержит записи текущего дня
с полуночи UTC. При поздней ротации архив логов может включать записи нового
дня; они также сохраняются в активном журнале для следующего ручного архива.
Неудачное плановое задание повторяется через 15 минут; после смены суток
повторяется последняя неудачная копия, если её не покрыла более новая успешная.
При включённой Telegram-интеграции первая ошибка отправляется текстом.

Перед `pg_dump` scheduler выгружает в PostgreSQL актуальные основные данные
профилей Remnawave (включая путь подписки `shortUuid`/`subscriptionUrl` и
credentials протоколов), чтобы архив содержал всё необходимое для воссоздания
профиля без смены ссылки подписки и ключей подключения. Это best-effort шаг:
при недоступности панели архив всё равно создаётся, а результат фиксируется в
`delivery_results.remnawave_sync` (`ok`/`error`) задания. Подробности — в
[профилях Remnawave](remnawave-profiles.md).

Архив БД `recovery_*.7z` включает `pg_dump` в custom-формате, глобальные
объекты `pg_dumpall`, логи, backend и файлы запуска с документацией. Он всегда
шифруется 7z AES-256 с шифрованием заголовков. До настройки пароля такой архив
не создаётся, задание получает `backup_password_required`. Архивы логов до
настройки пароля создаются как `.tar.gz`; после настройки — как `.7z`.
До настройки пароля архивы логов остаются локальными: в S3 и Telegram файл не
отправляется, а включённое Telegram-уведомление сообщает о причине.
Пароль и оригинальный `.env` сохраняйте отдельно от сервера: архив **не содержит**
`.env` и его ключи; без них сохранённые в БД секреты могут быть недоступны.
Манифест содержит версию Python и установленных пакетов; образы Docker и сами
пакеты в архив не входят и для пересборки требуют доступных источников.
Сохраняйте и прежние пароли, если они менялись: существующие архивы не
перешифровываются.

Backend и scheduler используют общие Docker volumes: `/app/backups` и
`/app/logs`; старые каталоги проекта не перемещаются и не удаляются.
Временные незашифрованные данные сборки хранятся в tmpfs scheduler. Срок
хранения локальных копий по умолчанию 3 дня; `0` означает бессрочно. Для
каждого S3 задаются отдельные срок и включение отправки. Существующее
S3-подключение переносится с бессрочным хранением. Автоматическая очистка S3
затрагивает только новый префикс конкретной установки; старые распознанные
архивы можно просмотреть и удалить вручную.
Идентификатор установки хранится в БД и восстанавливается из архива. Не
запускайте исходный и восстановленный scheduler одновременно с одними S3:
они будут управлять одним пространством архивов и политикой хранения.

Миграция `114` добавляет настройки, назначения и задания резервирования.
Её downgrade удаляет эти таблицы и их политику, включая настройки нескольких
S3, но не удаляет файлы или значения в `application_secrets`. Перед откатом
оператор сохраняет и проверяет резервную копию БД и необходимые настройки;
старый код понимает только прежнее одиночное S3-подключение. Проверенный
порядок отката описан в [обновлении](deployment.md#обновление-и-откат).

Пароль, сжатие, время БД, политику хранения, Telegram и S3 настраивают в панели.
Telegram использует технического бота; результаты S3 и Telegram сохраняются в
задании. При ошибке удалённой доставки локальная копия остаётся доступной.
Файлы, отправленные частями, собираются и проверяются по SHA-256 согласно
[инструкции Telegram](telegram-bots.md#отправка-больших-файлов).

## PITR: устройство

```text
backend ── GET /api/system/pitr-config (X-PITR-Config-Key) ◄── pgbackrest
   │                                                             │ pitr.env (volume pitr_config)
   │ SQL: pg_stat_archiver, pitr_status                          ▼
postgres ── archive_command: pgbackrest-archive-push.sh ──► Timeweb S3 /<PITR_S3_DIR>
   ▲  socket /var/run/postgresql (volume postgres_socket)        ▲
   └──────── pgbackrest (uid 70, PGDATA ro): backup / check / verify
```

**postgres** — образ `ttxvpn/ttxvpn-database:18` из `infrastructure/postgres/Dockerfile`
(`postgres:18-alpine` + `pgbackrest`, `curl`, `jq`), entrypoint
`pitr-entrypoint.sh`:

- при `PITR_ENABLED=true` и полной конфигурации добавляет
  `-c archive_mode=on`, `-c archive_command=pgbackrest-archive-push.sh %p`,
  `-c archive_timeout=<PITR_ARCHIVE_TIMEOUT_SECONDS>`;
- при `PITR_ENABLED=true` и неполной конфигурации (нет `PITR_CIPHER_PASS` или
  S3-настроек от backend) пишет `CONFIGURATION ERROR: ... PostgreSQL starts
  WITHOUT WAL archiving` и запускает PostgreSQL без архивации. Отказ базы был бы
  аварией для всех, а монитор сообщит о проблеме (правило R3);
- при `PITR_ENABLED=false` — обычный запуск.

S3-настройки PostgreSQL читает из `/var/run/pitr/pitr.env` (volume
`pitr_config`, только чтение) **только при старте**.

**pgbackrest** — образ `ttxvpn/ttxvpn-pgbackrest:18` из того же Dockerfile,
`user: "70:70"`, `init: true`, том данных только
на чтение, сокет через общий том. Скрипт `pitr-scheduler.sh`:

1. Ждёт `pg_isready` и появления таблицы `pitr_status`.
2. При `PITR_ENABLED=false` только пишет heartbeat раз в 10 минут.
3. Иначе каждые 20 с запрашивает S3-настройки у backend
   (`pitr-runtime-config.sh` → `GET /api/system/pitr-config`) и сохраняет их в
   `pitr.env` с правами `600`. Пока конфигурация неполная, пишет неуспешный
   heartbeat «Ожидание корректных S3-настроек из backend» и ждёт; при недоступном
   backend продолжает работать с последним сохранённым `pitr.env`.
4. Инициализация: пишет `PITR: repository s3://..., daily full backup at HH:MM
   UTC`, выполняет `stanza-create` и `check`; если копий нет или после последней
   успешной копии был выброс журнала — сразу `backup --type=full`. Если `check`
   не прошёл (архивация ещё не включена), повторяет через 300 с.
5. Раз в 10 минут — heartbeat; если есть невосполненный выброс журнала,
   выполняет `check` и внеочередную полную копию.
6. Ежедневно в `PITR_BACKUP_TIME` (UTC) — `backup --type=full` (expire
   запускается автоматически), затем `check` и `verify`.
7. Результат каждого шага пишет через `psql` в `pitr_status`; сообщения
   передаются переменными psql (`:'msg'`), без склейки SQL.

**`pgbackrest-archive-push.sh`** выполняет `pgbackrest archive-push`, пересылает
вывод в лог PostgreSQL, сохраняет код возврата и при строке `dropped WAL file`
записывает событие `queue_drop`. Имя содержит `pgbackrest`, потому что `check` и
`backup` проверяют, что `archive_command` вызывает pgBackRest.

**backend** отдаёт sidecar расшифрованные S3-реквизиты
(`GET /api/system/pitr-config`) только по `X-PITR-Config-Key`; `X-Internal-Key`
не подходит, отсутствующий или неверный ключ отвечает `403`. Endpoint
предназначен только для sidecar, не для frontend или bot. Backend раз в 5 минут
проверяет PITR задачей scheduler `pitr_monitor`. Endpoint отвечает
`configured=true` только при выборе S3-хранилища для PITR и заполненных URL,
bucket, region, access и secret key.

Таблица `pitr_status` (миграция `060`): `kind` (PK: `heartbeat`, `stanza`,
`backup`, `check`, `verify`, `monitor`, `queue_drop`), `ok`, `started_at`,
`finished_at`, `message` (до 2000 символов, без секретов), `details` (JSONB),
`updated_at`. Строка `monitor` хранит состояние тревог.

Почему планировщик — отдельный контейнер: фоновый процесс внутри контейнера
PostgreSQL после `exec` стал бы дочерним процессом postmaster, а его неожиданное
завершение PostgreSQL воспринимает как сбой и может перезапустить все сессии.
Кроме того, `crond` пришлось бы запускать под root, а `su-exec` в
`postgres:18-alpine` нет. Почему статус в таблице, а не в файле на общем томе:
права на именованный том задаёт контейнер, смонтировавший его первым, и при
разных uid (70 и 1000) результат недетерминирован.

## PITR: настройки

Переменные `.env` (описание всех переменных — в [конфигурации](configuration.md)):

| Переменная | По умолчанию | Правила |
|---|---|---|
| `PITR_ENABLED` | `false` | Единственный выключатель. Изменение перезапускает PostgreSQL при следующем `docker compose up -d` |
| `PITR_CIPHER_PASS` | пусто | Обязателен при включении; `openssl rand -base64 48`. Не меняется после `stanza-create` (только новым репозиторием); хранить вне сервера — без него архив нечитаем |
| `PITR_S3_DIR` | `ttxvpn-pitr` | `[A-Za-z0-9._-]+`; не должен начинаться с префикса дампов (`ttxvpn-backup`) |
| `PITR_RETENTION_DAYS` | `1` | 1–30; `1` = окно 24 часа |
| `PITR_ARCHIVE_TIMEOUT_SECONDS` | `60` | 30–3600; максимум потерянных данных при аварии |
| `PITR_QUEUE_MAX_GB` | `100` | 1–10000 ГиБ локальной очереди; при превышении журнал выбрасывается, база продолжает работать |
| `PITR_BACKUP_TIME` | `02:00` | `HH:MM` UTC; раньше времени архива БД по умолчанию |
| `PITR_CONFIG_API_KEY` | пусто | Не меньше 32 символов; общий только для `backend` и `pgbackrest`. Пусто — endpoint отключён, backend пишет предупреждение |

S3 URL, bucket, region, access и secret key задаются в админ-панели. Для Timeweb
нужен регион `ru-1`.

Хранилище для PITR выбирается отдельно от флага отправки обычных архивов. Пока
`PITR_ENABLED=true`, API запрещает смену выбранного хранилища и его реквизитов.
Для переноса оператор проверяет восстановимость старого репозитория и сохраняет
его и `PITR_CIPHER_PASS`, планирует окно без PITR, отключает PITR и перезапускает
PostgreSQL по процедуре ниже. Затем настраивает и выбирает новое хранилище,
задаёт отдельный `PITR_S3_DIR`, включает PITR и выполняет первое включение,
включая новую полную копию, `check` и `verify`. Старый репозиторий не удаляется
автоматически. Возобновление WAL-архивации и успешная копия должны быть
подтверждены до завершения окна; настройки без проверки этого не доказывают.

Соответствие опциям pgBackRest (`infrastructure/postgres/pitr-env.sh`, общий для entrypoint,
обёртки и планировщика):

```text
PGBACKREST_STANZA=ttxvpn
PGBACKREST_PG1_PATH=${PGDATA:-/var/lib/postgresql/18/docker}
PGBACKREST_PG1_SOCKET_PATH=/var/run/postgresql
PGBACKREST_PG1_USER=$POSTGRES_USER
PGBACKREST_PG1_DATABASE=$POSTGRES_DB
PGBACKREST_REPO1_TYPE=s3
PGBACKREST_REPO1_S3_ENDPOINT=<host из S3 URL>
PGBACKREST_REPO1_STORAGE_PORT=<порт из S3 URL или 443>
PGBACKREST_REPO1_S3_BUCKET / _REGION / _KEY / _KEY_SECRET=<из админ-панели>
PGBACKREST_REPO1_S3_URI_STYLE=path
PGBACKREST_REPO1_PATH=/$PITR_S3_DIR
PGBACKREST_REPO1_CIPHER_TYPE=aes-256-cbc
PGBACKREST_REPO1_CIPHER_PASS=$PITR_CIPHER_PASS
PGBACKREST_REPO1_RETENTION_FULL_TYPE=time
PGBACKREST_REPO1_RETENTION_FULL=$PITR_RETENTION_DAYS
PGBACKREST_ARCHIVE_PUSH_QUEUE_MAX=PITR_QUEUE_MAX_GB × 1024³ байт
PGBACKREST_COMPRESS_TYPE=gz
PGBACKREST_LOG_LEVEL_CONSOLE=info
PGBACKREST_LOG_LEVEL_FILE=off
PGBACKREST_LOCK_PATH=/tmp/pgbackrest
```

Свойства pgBackRest, на которые опирается схема:

- Сборка Alpine содержит `pgbackrest` 2.60.1 (PostgreSQL 18 поддерживается с 2.55);
  сжатие `zst` в ней нет, используется `gz`. После пересборки образа проверяйте
  `pgbackrest version`: Alpine может подтянуть другую версию.
- Роли `postgres` в базе нет (суперпользователь создан из `POSTGRES_USER`),
  поэтому `pg1-user` и `pg1-database` задаются явно.
- `repo-retention-full-type=time`: полная копия старше окна удаляется, только
  если есть другая копия не младше окна — окно гарантировано.
- S3-репозиторий работает только по TLS (порт по умолчанию 443);
  `repo1-storage-verify-tls=n` отключает лишь проверку сертификата.
- При достижении `archive-push-queue-max` pgBackRest сообщает PostgreSQL об
  успешной архивации и выбрасывает сегмент. `last_archived_time` продолжает
  расти, поэтому правила R1/R2 гаснут, а `verify` пропуск не видит (проверено на
  DEV: `status: ok, missing: 0`). Выброс обнаруживает только обёртка
  `archive_command` → `queue_drop` → правило R7.

## Мониторинг PITR

Задача scheduler `pitr_monitor` раз в 5 минут, только при `PITR_ENABLED=true`.
Тревоги уходят техническим ботом в действующий чат ошибок **независимо от
переключателей событий** в админ-панели.

| Правило | Условие | Смысл |
|---|---|---|
| R1 | `pg_stat_archiver.failed_count` вырос и `last_failed_time > last_archived_time` | Журнал не отправляется |
| R2 | С `last_archived_time` прошло больше `max(10 мин, 5 × PITR_ARCHIVE_TIMEOUT_SECONDS)` | Журнал давно не архивировался |
| R3 | `archive_mode` = `off` | PITR включён, но архивация выключена: неполная конфигурация или postgres не перезапущен |
| R4 | Нет успешного `backup` за 26 часов (2 часа после первого запуска) | Нет свежей полной копии |
| R5 | Последний `stanza`, `backup`, `check` или `verify` неуспешен | Текст ошибки без секретов |
| R6 | `heartbeat` старше 30 минут | Планировщик `pgbackrest` не работает |
| R7 | `queue_drop` новее начала последней успешной полной копии | Часть журнала выброшена; восстановление после этого момента — только из новой копии |

Активная тревога повторяется не чаще раза в 6 часов; после устранения приходит
сообщение «✅ …». Состояние тревог (активные, время отправки, последний
`failed_count`) хранится в `pitr_status` (`kind='monitor'`).

## Решения и принятые риски

Решения владельца от 2026-09-13:

- Ежедневный дамп остаётся независимым слоем.
- Архив — тот же бакет, что у дампов, папка `ttxvpn-pitr`; окно по умолчанию
  24 часа; журнал раз в 60 с (потеря при аварии не больше ~1 минуты); очередь
  100 ГБ; шифрование `aes-256-cbc` отдельным `PITR_CIPHER_PASS` (не паролем
  дампа).
- Проверка — ежедневные `check` и `verify`, в чат только при проблемах.

| Риск | Чем закрыт |
|---|---|
| Регулярные PITR restore drills не проводятся (решение владельца) | Ежедневный `verify`; процедура проверена на DEV. Первый реальный PITR restore может произойти во время аварии |
| Backend полностью недоступен → тревоги нет (бот больше не пишет в чат ошибок напрямую) | Принято; пользователи бота видят «сервис временно недоступен» |
| Выброс журнала при переполнении очереди | R1/R2 во время сбоя, R7 до новой копии, внеочередная копия при доступном хранилище |
| Потеря `PITR_CIPHER_PASS` | Хранение вне сервера |
| Собственный Bot API упал → молчат все технические сообщения | Необязателен; облачный режим по умолчанию |
| Условия Timeweb не задокументированы (минимальный срок хранения, плата за запросы, поведение при заполнении бакета) | Объём ~150 МБ; R1/R2 при отказе записи |
| Нестабильный канал между хостингом и Timeweb (известны ночные таймауты `s3.twcstorage.ru`) | Очередь на ~4,4 суток; R1/R2 |
| Изменение `archive_mode` требует перезапуска PostgreSQL | Только в ночное окно |

Перед обновлением логический дамп проверяется отдельным изолированным restore
по [runbook](deployment.md#обновление-и-откат). Это
проверка конкретного дампа, а не проверка восстановления цепочки PITR/WAL.

## Замеры и расчёт объёма

Замеры 2026-09-13:

| Что | Где | Результат |
|---|---|---|
| Размер базы | production | 25 МБ |
| Журнал за 15 минут | production | 409 кБ (≈ 38 МБ/сутки до сжатия) |
| Свободно на диске | production | 6,6 ТБ |
| Сегмент за 60 с | DEV | 3 240 байт данных, остальное нули; gzip → 17,8 КБ |
| Сегмент за 300 с | DEV | 173 КБ данных; gzip → 47 КБ |
| Журнал на API-запрос | DEV | ≈ 182 байта (счётчики rate limit) |
| Дамп при 100 000 пользователей и 250 000 платежей | DEV, синтетика | 74 МБ → 7,5 МБ gzip -9 |

- На диске каждый файл журнала занимает полные 16 МБ и сжимается только при
  отправке: при отправке раз в минуту 100 ГБ очереди ≈ 6 400 минут ≈ 4,4 суток
  недоступности S3.
- Объём в S3 при окне 24 часа: ~40 МБ сжатого журнала в сутки × ~2 суток + 2
  полные копии ≈ 100–150 МБ.
- В лимит Telegram упирается не число пользователей, а файлы в базе:
  `media_assets.data` (GIF до 15 МБ, видео до 50 МБ) и
  `support_ticket_message_images.data` (до 10 МБ на изображение, до 10
  изображений в сообщении) хранятся как `LargeBinary` и в дампе не сжимаются. Одно видео максимального размера выводит дамп за 50 МБ.

## Timeweb S3

- Endpoint `s3.twcstorage.ru`, регион `ru-1`, подписи SigV2/SigV4, path-style
  адресация. Скорость загрузки и скачивания — до 1 Гбит/с.
- Правило автоудаления дампов ограничьте префиксом `ttxvpn-backup/`; для
  `ttxvpn-pitr/` правила быть не должно.
- Object Lock и версионирование не используются: выключить их потом нельзя.

## Диагностика загрузки S3

Общий helper `_upload_to_s3_sync` для ежедневных дампов БД и архивов логов
использует connect timeout 10 с, read timeout 60 с на одну операцию чтения
сокета (это не общий wall-clock-бюджет multipart-загрузки), одну попытку SDK
(`total_max_attempts=1`), до трёх явных попыток с паузами 15 и 60 с только
между ними, multipart threshold/chunk 8 МиБ и concurrency 4. Первая попытка
выполняется сразу. Повторяются только transient-ошибки: 408/429/5xx,
`SlowDown`, throttling-коды, `RequestTimeout`, `InternalError`,
`ServiceUnavailable`, сетевые timeout/connection. Ошибки auth/config и
локального файла завершаются после первой попытки. Повтор идёт на тот же
ключ объекта; локальный файл не изменяется и не удаляется, результат
Telegram не меняется. Логи содержат фазу, безопасный тип/код ошибки и, где
применимо, число попыток, размер и время, но не
bucket/key/URL/uploadId/query/secrets.
Managed backup worker (`backup_worker._upload`) использует те же 10/60 с,
concurrency 4 и явные три попытки с паузами 5 и 30 с, но с одной попыткой SDK
на попытку загрузки и той же классификацией transient/permanent ошибок;
retention использует отдельный клиент с тремя суммарными попытками SDK.
SDK-managed multipart при ошибке вызывает `abort_multipart_upload`; если
abort не дошёл из-за сети, на стороне S3 может остаться незавершённая
multipart-загрузка — её не удаляют массово, а проверяют точечно.
Автоматической дозагрузки старых архивов нет. Штатный retention может
позднее удалить локальную копию по сроку; проверяйте её наличие в
`/app/backups` (managed worker), `/app/logs/archive` и каталоге
`DATABASE_BACKUP_DIR/scheduled` до истечения срока.

Операторский runbook (не выполнять на PROD без отдельного согласования;
агент production-команды не исполняет):

1. Локально проверьте только наличие, размер и целостность архива
   (`7z t`/`gzip -t` с паролем из защищённого источника, не печатая пароль),
   а также срок retention. Сверьте факт Telegram-доставки по сохранённому
   результату задания/логу без вывода chat id и токенов.
2. В согласованном окне проверьте сетевую задержку, доступность
   `s3.twcstorage.ru` и квоту у провайдера; не выводите URL с ключом.
   Read-only `HeadObject` для конкретного имени файла должен печатать только
   наличие, размер и совпадение с локальным размером; credentials читайте из
   защищённого хранилища, не из командной строки и не из Git.
3. При отдельном согласии на повторную загрузку используйте тот же
   допустимый object key и неизменный локальный файл, без создания дублей и
   без перезаписи заведомо чужого объекта. После загрузки проверьте
   размер/содержимое скачанной копии (SHA-256), не полагаясь на multipart
   ETag как на универсальный хэш.
4. Удаление или abort старых multipart uploads, изменение retention,
   включение PITR и массовые операции выполняются только отдельным решением
   владельца. Legacy PROD с прежним helper (read_timeout 20 с и сырой текст
   ошибки) сохраняет симптом до будущего обновления и отдельной проверки на
   PROD; локальный тест не доказывает устранение PROD-таймаута.

## Первое включение PITR

Выполняет владелец в ночное окно, после выкатки релиза и проверки `.env`.

1. Заранее: сгенерируйте `PITR_CIPHER_PASS` и `PITR_CONFIG_API_KEY`, сохраните
   `PITR_CIPHER_PASS` в менеджере паролей вне сервера; настройте правило
   автоудаления в Timeweb (см. выше).
2. В админ-панели задайте S3 (для Timeweb регион `ru-1`) и включите его; S3
   должен быть в статусе `ready`.
3. `PITR_ENABLED=true` → `docker compose up -d`.
4. Дождитесь в `docker compose logs pgbackrest` строки `PITR: repository ...`
   (настройки получены от backend), затем `docker compose restart postgres`:
   PostgreSQL читает их только при старте. До этого планировщик повторяет
   `stanza-create` и `check` раз в 5 минут.
5. Проверьте в логах `pgbackrest` `stanza-create`, `check` и первую полную копию,
   в `pitr_status` — успешные записи, в чате ошибок — отсутствие тревог.

Образ создаёт `/var/run/pitr` с владельцем `postgres`, чтобы sidecar (uid 70)
мог писать `pitr.env`. Volume `pitr_config`, созданный до этого исправления,
требует однократного `chown` на `70:70`. Путь включения после переноса
S3-настроек в БД не перепроверялся на реальном S3 или MinIO
([RoadMap](roadmap.md)).

## Эксплуатационные команды

```bash
docker compose logs pgbackrest --since 1h
docker compose logs postgres --since 1h | grep -E "pushed WAL|dropped WAL|CONFIGURATION"

docker compose exec pgbackrest sh -c '. /usr/local/bin/pitr-env.sh && pitr_load_config && pgbackrest info'
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT kind, ok, finished_at, left(message, 80) FROM pitr_status ORDER BY kind"'

# Внеочередная полная копия
docker compose exec pgbackrest sh -c '. /usr/local/bin/pitr-env.sh && pitr_load_config && pgbackrest backup --type=full'
```

## Восстановление на момент времени

Сначала восстановите в отдельный том и проверьте данные, и только потом
заменяйте рабочую базу. Шаги 1–2 проверены на DEV 2026-09-13, до переноса
S3-настроек в БД. Предупреждение pgBackRest `unknown group 'root' in backup
manifest` безопасно.

```bash
TARGET="2026-09-13 06:58:56+00"

# 1. Восстановить в отдельный том
docker volume create ttxvpn_pitr_restore
docker run --rm --user 0 --entrypoint chown -v ttxvpn_pitr_restore:/restore ttxvpn/ttxvpn-database:18 70:70 /restore
docker compose run --rm --no-deps -v ttxvpn_pitr_restore:/restore --entrypoint sh pgbackrest -c \
  ". /usr/local/bin/pitr-env.sh && pitr_load_config && pgbackrest restore --pg1-path=/restore/18/docker --type=time --target='$TARGET' --target-action=promote"

# 2. Проверочный экземпляр с сокетом в /tmp, чтобы не пересечься с рабочим PostgreSQL
docker compose run -d --no-deps --name ttxvpn-pitr-check -v ttxvpn_pitr_restore:/restore --entrypoint sh pgbackrest -c \
  ". /usr/local/bin/pitr-env.sh && pitr_load_config && exec postgres -D /restore/18/docker -c archive_mode=off -c listen_addresses='' -c unix_socket_directories=/tmp"
docker exec ttxvpn-pitr-check sh -c 'psql -h /tmp -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT pg_is_in_recovery()"'
docker rm -f ttxvpn-pitr-check

# 3. После проверки заменить рабочую базу: сохранить текущий том и восстановить поверх него
docker compose stop backend scheduler pgbackrest postgres
docker run --rm -v ttxvpn_postgres_data_pg18:/from -v ttxvpn_postgres_before_restore:/to --entrypoint sh ttxvpn/ttxvpn-database:18 -c 'cp -a /from/. /to/'
docker compose run --rm --no-deps -v ttxvpn_postgres_data_pg18:/restore --entrypoint sh pgbackrest -c \
  ". /usr/local/bin/pitr-env.sh && pitr_load_config && pgbackrest restore --delta --pg1-path=/restore/18/docker --type=time --target='$TARGET' --target-action=promote"
docker compose up -d postgres
docker compose up -d backend scheduler pgbackrest

# 4. Новая полная копия на новой временной линии
docker compose exec pgbackrest sh -c '. /usr/local/bin/pitr-env.sh && pitr_load_config && pgbackrest backup --type=full'
```

## Восстановление из дампа

Операцию выполняет оператор на чистом сервере либо после проверки резервной
копии существующих данных. Действующие volumes не удаляйте. Потребуются архив,
его пароль, отдельно сохранённый исходный `.env`, Docker и 7-Zip. Архивы старого
формата `.sql.gz` и AES-ZIP требуют прежней процедуры восстановления SQL.

1. Распакуйте 7z интерактивно: `7z x /путь/к/recovery.7z -o/защищённый/каталог`.
   Пароль не передавайте через аргументы shell. Проверьте владельца и права
   каталога: распакованные файлы включают конфиденциальный дамп и исходники.
2. Поместите отдельно сохранённый `.env` в распакованный `runtime/` и защитите
   его правами `600`. Запишите оригинальные `POSTGRES_USER` и `POSTGRES_DB`.
3. Создайте **новый** PostgreSQL 18 с временным суперпользователем, чьё имя
   отличается от всех ролей в `globals.sql`, и запустите только БД. Для чистого
   кластера импортируйте `globals.sql` от этого суперпользователя с
   `psql -X -v ON_ERROR_STOP=1`; создайте исходную БД с исходным владельцем.
4. Восстановите `database.dump` через `pg_restore --exit-on-error` в созданную
   БД. Переключите подключение на реквизиты из `.env`, запустите восстановленный
   backend, проверьте `alembic current`, readiness и доступ к данным.
5. Восстановите frontend, бота и внешние сервисы по их отдельным инструкциям.
   PITR подключайте по его отдельной процедуре; существующий архив WAL не
   переключается автоматически. Временного суперпользователя удаляют после
   безопасной передачи владения его объектами. Удалите незашифрованные копии
   из временного каталога после проверки.

Изолированная репетиция этих шагов описана в [тестировании](testing.md).
Отдельный стенд для полного цикла с двумя одноразовыми PostgreSQL и volumes:

```bash
cd /opt/ttxvpn/services/backend
export COMPOSE_PROJECT_NAME="ttxvpn-backup-check-$(date -u +%Y%m%d%H%M%S)-$$"
docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f compose.performance.yml -f compose.backup-test.yml run --rm --build --name "$COMPOSE_PROJECT_NAME-runner" runner pytest -q tests/test_backup_clean_restore.py
docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f compose.performance.yml -f compose.backup-test.yml down --volumes --rmi local
```

Стенд запускает backend из архива, используя отдельно сформированный тестовый
`.env`; никакие реальные ключи и данные для проверки не используются.

## Выключение PITR

`PITR_ENABLED=false` → `docker compose up -d`. PostgreSQL перезапустится без
архивации, планировщик перейдёт в режим heartbeat, монитор перестанет слать
тревоги. Архив в S3 не удаляется.
