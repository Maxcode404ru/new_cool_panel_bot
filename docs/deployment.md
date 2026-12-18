# Запуск и деплой

Единый запуск стека из корня монорепозитория: `docker-compose.yml` с проектом
`ttxvpn`, корневой `.env` и изолированные тестовые overlays. Действующий DEV
переключён на этот манифест 2026-12-17 (Stage 07) с сохранением данных;
подробности и rollback-ограничения ниже. Production всегда выполняет человек.
CI, приватные GHCR-образы и ручной разовый DEV-деплой через `--status/--plan/--once/--rollback`
с защищённым состоянием `/opt/ttxvpn/.deploy` описаны в отдельном runbook:
[CI/CD и ручной DEV-деплой](ci-cd.md). GitHub Actions остаётся CI-only и не
подключается к серверу; идея ограниченного `ttxvpn-dev-deploy` отложена в
[RoadMap](roadmap.md). Read-only ключ `ttxvpn-deploy` используется только для
SSH `fetch/pull` Git, а push всегда идёт по HTTPS. PROD остаётся ручным.

## Оглавление

- [Состав стека](#состав-стека)
- [Тома, сети и монтирования](#тома-сети-и-монтирования)
- [Свежая установка](#свежая-установка)
- [Обновление и переключение (Stage 07)](#обновление-и-переключение-stage-07)
- [Backup и восстановление](#backup-и-восстановление)
- [Изолированный запуск](#изолированный-запуск)
- [Stars state: план cutover](#stars-state-план-cutover)
- [Остановка (после cutover Stage 07)](#остановка-после-cutover-stage-07)

## Состав стека

| Сервис | Контейнер | Образ | Порты |
|---|---|---|---|
| `postgres` | `ttxvpn-database` | `ttxvpn/ttxvpn-database:18` | не публикуется |
| `backend` | `ttxvpn-backend` | `ttxvpn-backend:latest` | `127.0.0.1:${BACKEND_PORT:-53080}` → `8080` |
| `scheduler` | `ttxvpn-scheduler` | `ttxvpn-scheduler:latest` | нет |
| `redis` | `ttxvpn-redis` | `valkey/valkey:9-alpine` | нет |
| `pgbackrest` | `ttxvpn-pgbackrest` | `ttxvpn/ttxvpn-pgbackrest:18` | нет |
| `frontend` | `ttxvpn-frontend` | `ttxvpn-frontend` | `127.0.0.1:${FRONTEND_PORT:-53090}` → `3000` |
| `bot` | `ttxvpn-bot` | `ttxvpn-bot` | нет |
| `telegram-bot-api` (профиль `local-bot-api`) | `ttxvpn-telegram-bot-api` | `aiogram/telegram-bot-api:10.3` | нет |

Имена контейнеров фиксированы: масштабирование этих сервисов не поддерживается,
`scheduler` всегда один. Backend/scheduler работают от uid `1000`, bot от uid
`1000`, pgBackRest от `70:70`, frontend от непривилегированного `nextjs`.

## Тома, сети и монтирования

| Ресурс | Имя | Куда монтируется |
|---|---|---|
| Данные PostgreSQL | `ttxvpn_postgres_data_pg18` | `/var/lib/postgresql` (rw) |
| Сокет PostgreSQL | `ttxvpn_postgres_socket` | `/var/run/postgresql` |
| Конфигурация PITR | `ttxvpn_pitr_config` | `/var/run/pitr` (postgres ro, pgbackrest rw) |
| Архивы backend | `ttxvpn_backup_data` | `/app/backups` |
| Журналы | `ttxvpn_log_data` | `/app/logs` |
| Spool Stars-квитанций | `ttxvpn_bot_state` | `/app/state` (bot, uid 1000) |
| Telegram Bot API | `ttxvpn_telegram_bot_api_data` | `/var/lib/telegram-bot-api` (профиль) |

Тома с ценными данными (PostgreSQL, socket, PITR, архивы, журналы, bot state)
объявлены `external: true` с точными именами: отсутствие тома останавливает
`up` до создания контейнеров, пустой том молча не создаётся. Единственное
согласованное исключение — новый пустой `ttxvpn_bot_state`: он был создан один
раз при cutover Stage 07 после двукратного доказательства отсутствия прежнего
spool; существующий или непустой том вместо создания останавливает процедуру.
Необязательный `ttxvpn_telegram_bot_api_data` создаётся Compose при первом
включении профиля.
`ttxvpn-network` внешняя; вторая сеть frontend сохраняет реальное имя
`ttxvpn-frontend_cabinet` и также внешняя. PGDATA остаётся
`/var/lib/postgresql/18/docker`, PostgreSQL major 18 не меняется.

Дополнительные bind mounts: backend получает корневой `README.md` в
`/run/backend-installation-probe`; scheduler получает read-only
`infrastructure/postgres`, `docs/`, корневой `docker-compose.yml` и `README.md` в
`/run/backup-deployment/*` для архива восстановления, а также tmpfs
`/run/backup-tmp` с `uid=1000,gid=1000,mode=0700`. Каталог `/app/state` в образе
bot принадлежит uid 1000, поэтому новый пустой том наследует эти права; бот не
запускается от root.

## Свежая установка

Требуются Docker и Compose v2.24.4+ (тестовый overlay использует `!override`),
заполненный `.env` и явный bootstrap ресурсов, которые в рабочем окружении
уже существуют:

```bash
docker network create ttxvpn-network
docker network create ttxvpn-frontend_cabinet
docker volume create ttxvpn_postgres_data_pg18
docker volume create ttxvpn_postgres_socket
docker volume create ttxvpn_pitr_config
docker volume create ttxvpn_backup_data
docker volume create ttxvpn_log_data
docker volume create ttxvpn_bot_state
docker compose config --quiet
docker compose up --build -d postgres
docker compose up --build -d backend
docker compose up -d scheduler pgbackrest redis frontend bot
```

Bootstrap создаёт только перечисленные имена. На действующем хосте эти
команды запрещены: ресурсы уже существуют, а их удаление или пересоздание
недопустимо.

## Обновление и переключение (Stage 07)

Действующий DEV переключён на корневой манифест 2026-12-17 (Stage 07). Раздел сохранён как воспроизводимый runbook для будущих переключений и откатов. Zero downtime не обещается; автоматический откат с потерей новых платежей не предусмотрен. Модель версии и update tracking описаны в [релизах](releases.md).

### Фактический результат Stage 07 (2026-12-17)

- Развёрнутый полный SHA: `faa44aa0deeba35b31ca75b33af4ec4133308ccfc82dca16db9db659fe478490`; версия всех сервисов `1.0.0`, схема БД `128`. Последующие документационные коммиты не меняют работающий стек.
- PostgreSQL запущен на прежнем томе `ttxvpn_postgres_data_pg18`: тот же `system_identifier`, PGDATA `/var/lib/postgresql/18/docker`, прежние данные и роли. Том не создавался и не заменялся.
- Перед изменением данных снят backup, и именно он восстановлен на одноразовом PostgreSQL 18 с совпадением всех табличных digest'ов. Первый и второй read-only preflight 124 вернули `0`; неразрешённых финансовых операций не было.
- Update tracking нормализован при штатном старте: один проект `MXLXTXFF/ttxvpn`, ветка `main`, без исполняемых старых команд; ожидавшие уведомления старых репозиториев не отправлялись.
- Работают ровно один backend, один scheduler, один bot-poller и один frontend; дубликатов нет. Публичный DEV `https://vpn-dev.twentur.net` отвечает; readiness подтверждён реальным heartbeat бота.
- Rollback: сохранены прежние checkout'ы, rollback-теги образов и защищённые backup-артефакты вне Git. Старый backend не запускается на схеме `128`; откат после 128/нормализации требует проверенного backup БД и отдельного решения оператора, а после новых платежей — сверки, а не автоматического restore.
- Открытые внешние приёмки (платежи, Remnawave, Telegram, S3/PITR, edge nginx, PQC/CDN, TTXWEB) остаются за Stage 08/11 и не закрываются этим переключением.

### Фактический результат Stage 08 (2026-12-17)

- Обновлён только код, затронутый Stage 08, с полного SHA `c907d7a3786b167c77e93e82e2d717636fc62909c743ed7129440e591bbfddce`: backend, scheduler (общий `update_tracking.py`) и bot (Stars spool). Frontend, PostgreSQL, Valkey, pgBackRest, сети и тома не пересоздавались; схема осталась `128`, миграции не применялись.
- Образы: backend `77aead8a3ac2`, scheduler `6c970cc35f8b`, bot `2f086f39f9cd`. В каждом проверено совпадение SHA-256 изменённого файла с коммитом; образы дополнительно помечены полным SHA. Прежние образы сохранены как `rollback-s08-20261217T121648Z`; теги и backup Stage 07 не изменялись.
- Перед окном остановлены scheduler и backend, read-only preflight 124 вернул `0` (`NOT APPLICABLE` на `128`), снят защищённый backup (`pg_dump -Fc` 951 780 байт + globals) и восстановлен на одноразовом PostgreSQL 18 с `--network none`: ревизия `128`, совпадающие табличные digest'ы, отличие только в волатильном `pitr_status`.
- Окно: backend недоступен с `12:17:42Z` до старта нового контейнера `12:21:54Z`; scheduler запущен в `12:23:17Z`; bot пересоздан в `12:26:20Z`. Все семь контейнеров работают, `RestartCount=0`, ровно один backend/scheduler/bot-poller, heartbeat бота и Remnawave свежие, публичные страницы и `/api/health/ready` отвечают `200`, новых платежей/уведомлений/cleanup-заданий нет.
- Rollback: при ошибке перетегировать `latest` на `rollback-s08-*` и пересоздать затронутые сервисы (forward-fix предпочтительнее). Восстановление БД требует отдельного решения оператора и сверки Stars spool/платежей; PITR на DEV выключен, прежние legacy-образы Stage 07 на схеме `128` не запускать.

### Checklist перед окном

- [ ] Сверить `git status`, `HEAD = origin/main = remote main`, полный 64-hex SHA цели, формат объектов SHA-256, `git fsck` и карты истории.
- [ ] Проверить место и оценить бюджет: `df -h /var/lib/docker`, `docker system df -v`, `du -sh /opt/ttxvpn/.git`. Ориентир на 2026-12-17 (только для планирования, перемерить в окне): свободно ≈30 GB, данные PostgreSQL ≈75 MB, `ttxvpn_backup_data` ≈5 MB, `.git` ≈738 MB. Зарезервировать место под новые образы backend/scheduler/frontend/bot, backup и сохранение прежнего checkout.
- [ ] Проверить наличие и права корневого `.env` (0600) безопасным скриптом без вывода значений; конфликты имён переменных между текущим runtime и шаблоном разрешить до окна.
- [ ] Подтвердить identity и labels `ttxvpn-network`, `ttxvpn-frontend_cabinet` и защищённых томов (`ttxvpn_postgres_data_pg18`, socket, PITR, backup, logs, bot state). Отсутствие тома должно останавливать запуск (fail-closed), а не создавать пустой; `ttxvpn_telegram_bot_api_data` включать только после проверки фактической identity и данных.
- [ ] Проверить принадлежность действующих контейнеров (Compose project label, владелец): старый контейнер с тем же фиксированным именем, но другим project label нельзя пересоздавать без отдельного cutover-плана.
- [ ] Зафиксировать и сохранить исходные image IDs и прежний checkout; не удалять старый стек до подтверждения нового.
- [ ] Сделать backup и проверить restore на изолированном стенде (Stage 05: `test_backup_clean_restore.py` — 2 passed), а не только наличие файла.
- [ ] Перечитать [конфигурацию](configuration.md) и [релизы](releases.md) для актуального набора переменных и семантики update tracking.

### Окно

1. Остановить ingress/трафик и всех писателей: backend, scheduler, bot (polling) и любые процессы, пишущие в PostgreSQL или spool. PostgreSQL и pgBackRest на этом шаге остаются запущенными: preflight и backup подключаются к базе. Не использовать `down --remove-orphans`, `down -v`, глобальный prune или удаление external volumes.
2. Повторно выполнить read-only preflight 124 (ниже) до checkout и запуска нового backend; код `1`/`2` останавливает процедуру.
3. Снять финальный согласованный backup после остановки писателей и успешного повторного gate; проверить restore на изолированном стенде до cutover. Ошибка backup или restore останавливает процедуру.
4. Только после backup штатно остановить прежние контейнеры стека, включая PostgreSQL, не удаляя тома: фиксированные имена контейнеров не позволяют двум стекам работать одновременно.
5. Перенести Stars spool в `ttxvpn_bot_state` по плану ниже: checksum, JSON-валидность, uid 1000, сохранение оригинала, исключение двух poller одновременно.
6. Переключить checkout на проверенный коммит/тег; проверить полный SHA-256, object format, repository ID и HTTPS remote.
7. Запустить PostgreSQL нового стека на существующем external volume до healthy, затем backend: он применяет миграции до head `128`. Проверить liveness, `/api/version`, `alembic_version=128`, отсутствие pending/failed миграций.
8. Проверить update tracking: строки указывают на `MXLXTXFF/ttxvpn`, старые queued-уведомления `skipped`, активных старых команд нет; конфликт старых настроек остаётся явным `update_settings_conflict` до решения администратора.
9. Запустить bot и дождаться первого heartbeat, затем readiness backend. Readiness не должен зависеть от ещё не запущенных сервисов.
10. Запустить scheduler и остальные сервисы по фактическим зависимостям (pgbackrest, redis, frontend).
11. Smoke: health/ready endpoints, вход администратора, version report каждого сервиса, один безопасный read-only запрос, логи без нерешённых ошибок.

### Условия rollback

- Остановиться при: preflight 124 = `1`/`2`; неуспешном backup/restore; ошибке миграции; liveness/readiness fail; отсутствии heartbeat bot; неожиданных активных старых командах update tracking; двух poller; повреждённом spool.
- Вернуть прежний checkout/образы и согласованную точку backup. Явно оценить новые записи и платежи, возникшие после backup: совместимость схемы и потеря новых данных решаются оператором, автоматический откат не обещается.
- После преобразования update tracking откат только кода недостаточен: согласовать restore БД (см. [релизы](releases.md#данные-upgrade-и-rollback)).

### Preflight миграции 124

Точный предикат guard: незавершённые `autopay_attempts` в статусах `charging`,
`charged_pending_provision`, `autopay_reconciliation_required`. Проверка
read-only, агрегированная, с кодами `0` (PASS/NOT APPLICABLE), `1` (BLOCKED),
`2` (ERROR). Выполняется до окна и повторяется после остановки всех
писателей, до checkout/backup/запуска нового backend:

```bash
docker compose run --rm --no-deps --build backend python -m scripts.preflight_migration_124
```

Применение `--no-deps` и явной команды не запускает backend, зависимости или
миграции. Для изолированного checkout используйте проверенный образ и
защищённую ссылку `.env`, не копируя секреты. Подробная процедура и коды
описаны в [backend deployment](backend/deployment.md#preflight-миграции-124).

### Схема 127 → 128

Миграция `128` additive: добавляет `remnawave_profile_cleanup_jobs`. Upgrade
`127 → 128` выполняется автоматически при старте backend. Автоматический
downgrade не обещается: новая таблица может содержать pending-задания, а их
потеря меняет состояние очистки профилей. Откат согласуется отдельно с backup
и учётом новых записей/платежей.

## Backup и восстановление

Ежедневный recovery-архив собирает исходники backend и файлы запуска из
`/run/backup-deployment` (корневой Compose, README, `postgres/`, `docs/`) и
шифруется отдельным паролем; реальный `.env` в архив не попадает. PITR на DEV
выключен и автоматически не включается; stanza, шифр, S3, retention и
расписание не меняются. Процедуры восстановления и PITR остаются в
[резервном копировании backend](backend/backup-and-pitr.md).

Проверка backup/restore на одноразовых ресурсах:

```bash
cd services/backend
P=ttxvpn-stage05-backup
COMPOSE_PROJECT_NAME=$P docker compose --env-file /dev/null -p $P \
  -f compose.performance.yml -f compose.backup-test.yml \
  run --rm --build runner pytest -q tests/test_backup_clean_restore.py
COMPOSE_PROJECT_NAME=$P docker compose --env-file /dev/null -p $P \
  -f compose.performance.yml -f compose.backup-test.yml down --volumes --rmi local
```

## Изолированный запуск

`compose.test.yml` переопределяет все фиксированные имена, образы, тома, сети и
порты и делает обе сети `internal: true`: у контейнеров нет egress, но работает
внутренний DNS и доступ к PostgreSQL по именам сервисов.
`scripts/env/test-env.py` печатает синтетическое окружение из шаблона.
Никогда не используйте overlay с рабочим `.env`, live-томами или live-сетями.

Поддерживаемый путь - fail-closed обёртка `scripts/env/test-stack.py`: она
сама генерирует синтетическое окружение, требует уникальное имя проекта
(`ttxvpn-test-*`, `ttxvpn-check-*`, `ttxvpn-stage<N>-*`), никогда не запускается
с проектом `ttxvpn` и проверяет разрешённый manifest (обе сети internal, только
loopback ephemeral порты, тома/контейнеры проекта, отсутствие Docker socket,
host network и bind-путей вне checkout) до `up`:

```bash
python3 scripts/env/test-stack.py --project ttxvpn-check-stage09 check
python3 scripts/env/test-stack.py --project ttxvpn-check-stage09 up
python3 scripts/env/test-stack.py --project ttxvpn-check-stage09 down
```

Обёртка принимает только действия `check`, `up` и `down`. Вызов без `-p`/без
`--project` для сырого Compose падает: overlay требует `COMPOSE_PROJECT_NAME`
для каждого имени (в синтетическом шаблоне этой переменной нет). Не
экспортируйте `COMPOSE_PROJECT_NAME=ttxvpn` при работе с overlay: единственный
поддерживаемый путь - обёртка, которая отклоняет live-имя. `down` удаляет
ресурсы проекта только после проверки ownership labels; глобальный prune
запрещён.

Проверка identity перед запуском: все `container_name`, тома и сети начинаются
с имени тестового проекта, порты только loopback с ephemeral host-портом (`127.0.0.1::<container-port>`); на internal-сетях Docker не публикует их вовсе, поэтому готовность проверяется внутри сети (`docker exec`), БД
синтетическая. В тестовом окружении `api.telegram.org` направлен на
`127.0.0.1`, поэтому bot не делает реальных Telegram-запросов; внешние
платежи, Remnawave, S3 и SMTP не настраиваются. Тестовый postgres инициализируется
с нуля, backend применяет миграции до head `128`.

После тестов удаляются только ресурсы собственного проекта по его имени и
labels; глобальный prune запрещён.

## Stars state: план cutover

Существующий spool старого бота лежит в writable layer контейнера
`/app/state` (в действующем контейнере на момент Stage 05 каталог
отсутствовал). При cutover Stage 07 spool не обнаружен, поэтому создан пустой
`ttxvpn_bot_state`. Процедура переноса для будущих случаев:

1. Установить наличие `state/stars_receipts.json` и quarantine-файлов без
   печати содержимого; отсутствие каталога отличается от ошибки чтения.
2. Остановить старый polling и всех писателей, снять финальный snapshot всего
   каталога, включая quarantine.
3. Перенести в новый том без потерь, проверить checksum, JSON-валидность и
   права uid 1000; оригинал не удалять; исключить два poller одновременно.
4. Повреждённое или нечитаемое состояние блокирует переключение до сверки
   оператором.

Резервирование state согласуется с политикой хранения чувствительных
квитанций; payload, токены и charge IDs не логируются.

## Остановка (после cutover Stage 07)

На текущем хосте эти команды затронут действующий DEV-проект `ttxvpn`; до
переключения используйте только изолированный стенд.

```bash
docker compose stop backend scheduler
docker compose ps
```

`stop_grace_period` backend/scheduler 30 секунд, restart policy
`unless-stopped`, healthcheck PostgreSQL и Redis сохранены. Readiness backend
намеренно ждёт первый heartbeat бота; Docker healthcheck backend не добавляется,
чтобы не создавать цикл readiness ↔ bot heartbeat.
