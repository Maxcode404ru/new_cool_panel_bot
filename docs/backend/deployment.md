# Запуск и деплой

Полный путь от чистого checkout до работающего стека, изменение конфигурации,
обновление и откат, а также размещение frontend и backend на разных серверах
(DNS Only и Cloudflare proxy). Требования к железу — в
[требованиях к серверам](server-requirements.md), диагностика — в
[эксплуатации](operations.md).

> Единый runtime-манифест — корневой `docker-compose.yml`; общий запуск,
> bootstrap томов/сетей и изолированный стенд описаны в
> [корневом деплое](../deployment.md). Раздел preflight 124 ниже остаётся
> авторитетной процедурой миграционного окна.

## Оглавление

- [Состав стека](#состав-стека)
- [Файловая система установки](#файловая-система-установки)
- [Запуск с нуля](#запуск-с-нуля)
- [Изменение конфигурации](#изменение-конфигурации)
- [Обновление и откат](#обновление-и-откат)
- [DEV по опубликованному commit](#dev-по-опубликованному-commit)
- [Cloudflare Turnstile после деплоя](#cloudflare-turnstile-после-деплоя)
- [Раздельные серверы](#раздельные-серверы)

## Состав стека

Docker Compose project `ttxvpn`, внешняя сеть `ttxvpn-network`:

| Сервис | Назначение |
|---|---|
| `postgres` | PostgreSQL 18 (`ttxvpn/ttxvpn-database:18`), контейнер `ttxvpn-database` |
| `backend` | API (`ttxvpn-backend:latest`), контейнер `ttxvpn-backend`, порт `127.0.0.1:${BACKEND_PORT:-53080}` → 8080 |
| `scheduler` | APScheduler (`ttxvpn-scheduler:latest`), контейнер `ttxvpn-scheduler`, всегда один экземпляр |
| `redis` | Необязательное вспомогательное хранилище (`valkey/valkey:9-alpine`), контейнер `ttxvpn-redis`, без портов; включается `REDIS_ENABLED` ([конфигурация](configuration-reference.md#redis)) |
| `pgbackrest` | Sidecar PITR (`ttxvpn/ttxvpn-pgbackrest:18`), контейнер `ttxvpn-pgbackrest` ([резервное копирование](backup-and-pitr.md)) |
| `telegram-bot-api` | Необязательный собственный Bot API, контейнер `ttxvpn-telegram-bot-api`, профиль `local-bot-api` ([Telegram-боты](telegram-bots.md#собственный-сервер-bot-api)) |

Каждый сервис имеет фиксированное имя контейнера без суффикса `-1`, поэтому `docker compose up --scale` для них не применяется: это
дополнительно защищает единственный экземпляр `scheduler`. Образы `postgres`
(`ttxvpn/ttxvpn-database:18`) и `pgbackrest`
(`ttxvpn/ttxvpn-pgbackrest:18`) собираются из `infrastructure/postgres/Dockerfile`; это разные
имена образов для отдельных контейнеров. Ключ `PITR_CONFIG_API_KEY` и
расписание резервных копий не попадают в окружение и процесс PostgreSQL.

Подробности — в [архитектуре](architecture.md). Профиль `local-bot-api`
включают только по [его настройке](telegram-bots.md#собственный-сервер-bot-api);
обычное обновление сохраняет существующие sidecar и не меняет профили.

## Файловая система установки

Только `backend` получает bind mount корневого `README.md` →
`/run/backend-installation-probe`, `read_only: true`, `create_host_path: false`.
Файл документации из checkout позволяет измерять файловую систему установки при
отдельном диске Docker, не открывая контейнеру весь каталог проекта или корень
хоста. Относительный source разрешается от каталога Compose (корень монорепозитория);
сохраняйте его на той же файловой системе, что и корень установки, без подмены
симлинком или отдельным монтированием файла. Новых ENV-переменных нет.

После изменения Compose пересоздайте backend через `docker compose up -d
--no-deps backend`. В другом способе запуска отсутствие probe допустимо:
дисковые метрики вернут `null`. В штатном Compose отсутствующий source-файл
останавливает создание контейнера, а не создаёт пустой каталог на хосте.
Контракт и сверка с хостом — в [статистике](admin-statistics.md#системные-ресурсы).

## Запуск с нуля

Требования: Docker 24+ и Docker Compose v2.

```bash
git clone https://github.com/MXLXTXFF/ttxvpn.git /opt/ttxvpn
cd /opt/ttxvpn
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
install -m 600 .env.example .env
```

Единый запуск и явный bootstrap сетей/томов описаны в
[корневом деплое](../deployment.md).

Перед первым запуском замените в `.env` все значения `<REQUIRED>`:
`POSTGRES_PASSWORD`, `INTERNAL_API_KEY`, `JWT_SECRET` (`JWT_SECRET` не меньше
32 символов и совпадает со значением frontend; `INTERNAL_API_KEY` короче 32
символов только вызывает предупреждение, но используйте не меньше 32),
`BOT_TOKEN`, числовой `OWNER_ID`, шесть `APP_ENCRYPTION_KEY_*` (каждый —
отдельной командой `openssl rand -base64 32`) и `ALLOWED_ORIGINS` (HTTPS-origin
frontend). Незаполненный `<REQUIRED>` останавливает `postgres` и preflight
`backend`/`scheduler` до миграций. OAuth client ID/secret в `.env` не задаются:
их вводят в `/api/admin/auth-providers`; Telegram — вручную после первого входа
по коду. `OAUTH_REDIRECT_BASE_URL` необязателен: при пустом значении callback'и
строятся из первого HTTPS-origin в `ALLOWED_ORIGINS`. Назначение и ограничения
переменных — в [справочнике](configuration-reference.md), команды проверки
`.env` — в [проверке конфигурации](configuration.md#проверка-конфигурации).

Backend и scheduler работают с UID/GID `1000:1000`. Именованные volumes
журналов и архивов инициализируются из каталогов образа с этим владельцем.
Старые каталоги проекта `backup/` и `logs/` сохраняются без переноса и удаления.
Проверьте доступность Docker volumes.

При переходе на новую схему записи текущих суток, уже находящиеся в старом
`./logs`, не попадут в новый архив автоматически. Если они нужны в первом
ручном архиве, оператор может **до запуска новых писателей** скопировать их в
новый volume; оригиналы сохраняются. Сначала соберите новый образ backend,
остановите прежние `backend` и `scheduler` и проверьте, что целевой volume не
содержит файлов с теми же именами. Для стандартных имён:

```bash
docker compose build backend
docker compose stop -t 90 scheduler backend
docker compose run --rm --no-deps --user 0 -v "$PWD/logs:/run/legacy-logs:ro" backend sh -ceu '
  for name in info.log warning.log error.log payment.log frontend.log bot.log; do
    test ! -e "/app/logs/$name" && test ! -L "/app/logs/$name" || { echo "destination exists: $name" >&2; exit 1; }
  done
  for name in info.log warning.log error.log payment.log frontend.log bot.log; do
    if test -f "/run/legacy-logs/$name" && test ! -L "/run/legacy-logs/$name"; then
      install -m 600 -o 1000 -g 1000 "/run/legacy-logs/$name" "/app/logs/$name"
    fi
  done'
```

Для нестандартных имён оператор отдельно проверяет соответствующие `LOG_*_FILE`.
Если копирование не выполняется, первая копия содержит только записи, собранные
после перехода; старые файлы остаются доступными в прежнем каталоге.


Затем запустите сервисы:

```bash
docker compose up --build -d
docker compose ps backend scheduler postgres
curl http://127.0.0.1:53080/api/health/live
for _ in $(seq 1 12); do
  body=$(curl --silent --show-error --max-time 5 http://127.0.0.1:53080/api/health/ready || true)
  echo "$body"
  printf '%s' "$body" | grep -q '"status":"ready"' && break
  sleep 10
done
```


Readiness намеренно отвечает `503` с `reason=bot_heartbeat_pending`, пока бот
не пришлёт первый heartbeat после старта (обычно до 30 секунд). Цикл ждёт до
двух минут; если бот не настроен или недоступен, остаётся `bot_heartbeat_pending`
и в чат ошибок после паузы приходит уведомление монитора.

Миграции применяются контейнером backend при старте после preflight
([база данных](database.md#применение-при-запуске)). Остальные интеграции
(технический бот, Remnawave, платежи, S3, OpenID, Turnstile) задаются в
админ-панели ([административные настройки](admin-settings.md)).

## Изменение конфигурации

Изменение `.env` не требует пересборки образа, но `backend` и `scheduler` нужно
перезапустить, чтобы применить параметры worker'ов, пула и фоновых задач:

```bash
docker compose up -d --no-deps backend scheduler
```

Один callback-builder использует `OAUTH_REDIRECT_BASE_URL` (bare-origin) или
первый HTTPS-origin из `ALLOWED_ORIGINS` и строит
`<base>/api/auth/<provider>/callback` для всех пяти провайдеров. Если нужен
отдельный origin, задайте его и пересоздайте `backend` с новым окружением:

```bash
OAUTH_REDIRECT_BASE_URL=https://<frontend-domain>
docker compose up -d --no-deps --force-recreate backend
```

Те же адреса заранее регистрируются в BotFather и консолях провайдеров;
production выполняет оператор. OAuth credentials вводятся только через
`/api/admin/auth-providers`; прежние ENV-переменные OAuth больше не читаются.

`POSTGRES_MAX_CONNECTIONS` применяется только при старте PostgreSQL. Это отдельное
окно обслуживания: сначала остановите писателей и проверьте backup по runbook
ниже; после health БД повторите запуск API, проверки и запуск scheduler:

```bash
docker compose up -d --no-deps --force-recreate postgres
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SHOW max_connections"'
```

Переименование контейнера PostgreSQL и имён образов `postgres`/
`pgbackrest` — одноразовое инфраструктурное обновление, даже если схема БД не
меняется. Выполните остановку писателей и проверенный backup из runbook выше,
соберите оба образа, пересоздайте только `postgres` и `pgbackrest`, сохраните
volume `ttxvpn_postgres_data_pg18` и дождитесь health PostgreSQL перед запуском
backend и scheduler. Проверьте контейнеры `ttxvpn-database` и
`ttxvpn-pgbackrest`, их новые image names и `/api/health/ready`. Для уже
работающего контейнера со старым именем требуется отдельное подтверждение до
пересоздания; это изменение не содержит миграции схемы.

Перед увеличением `BACKEND_WORKERS` или пула пересчитайте бюджет соединений
([конфигурация](configuration.md#базовые-параметры-backend-и-postgresql)).

Scheduler всегда работает одним экземпляром. Не масштабируйте сервис
`scheduler` без отдельной реализации leader-election.

## Обновление и откат

Этот раздел — production-runbook для обновления релизом из GitHub. Команды
выполняет оператор; агент не подключается к production. Технические требования
версии указаны в [справочнике обновлений](releases-upgrades.md), а команда для
конкретного опубликованного tag передаётся отдельно.

### Preflight миграции 124

Если целевой релиз содержит миграцию `124`, выполните read-only проверку до
окна обслуживания и повторите её после остановки всех писателей. Проверка
повторяет guard миграции: upgrade отказывается работать, пока в
`autopay_attempts` есть попытка в статусе `charging`,
`charged_pending_provision` или `autopay_reconciliation_required`.

Точный порядок:

1. Предварительно, до окна обслуживания, выполните проверку из checkout, где
   уже есть скрипт: текущего или отдельного изолированного проверенного
   checkout/артефакта целевого tag на точном полном commit (например,
   временный отдельный каталог с clone/archive целевого tag; не активный
   deployment checkout). Не переключайте активный deployment checkout до
   успешного gate и не копируйте секреты в новый каталог. Ненулевой код
   означает, что входить в окно нельзя: дайте работающему backend завершить
   или сверить попытки автопродления.
2. В окне остановите **всех** фактических писателей: `backend`, `scheduler` и
   любые дополнительные экземпляры или реплики backend/scheduler, которые могут
   писать в ту же БД (проверьте `docker ps` и scaled-сервисы). PostgreSQL,
   pgBackRest, volumes, сеть и proxy остаются запущенными. Сразу после
   остановки повторите проверку из того же проверенного checkout/артефакта
   **до** переключения активного checkout, backup и запуска нового backend.
   `--build` собирает образ из проверенного checkout с наличием скрипта (не из
   старого локального образа `ttxvpn-backend:latest`), а `--no-deps` и
   переопределённая команда не запускают backend, зависимости, `start.sh` или
   миграции.
3. Только при коде `0` снимите и проверьте backup по runbook ниже до
   переключения активного checkout на целевой tag.
4. Только при коде `0` переключите активный checkout на целевой tag,
   запустите новый backend (он применит миграции), затем scheduler.

В изолированном checkout без `.env` передайте защищённую символическую ссылку
`.env` на действующий deployment-файл (или `--env-file`), не копируя секреты в
новый каталог, образ или лог; исходный файл остаётся с правами `0600`, а
`.dockerignore` исключает `.env` из контекста сборки:

```bash
ISOLATED_CHECKOUT=/path/to/verified-target-checkout
ACTIVE_ENV=/path/to/active-deployment/.env
ln -s "$ACTIVE_ENV" "$ISOLATED_CHECKOUT/.env"
test -r "$ISOLATED_CHECKOUT/.env"
cd "$ISOLATED_CHECKOUT"
docker compose --env-file .env -p ttxvpn -f docker-compose.yml run --rm --no-deps --build backend \
  python -m scripts.preflight_migration_124
```

Ссылку можно удалить после проверки; не коммитьте её и не печатайте `.env`.
Корневой Compose не использует `env_file`: значения передаются явными
allowlist-блоками `environment`.

Если сборка невозможна, модуль не найден или команда вернула любой ненулевой
код без явного `RESULT:`, это `ERROR` (остановиться), а не `BLOCKED`; не
запускайте backend. В будущем едином root Compose/GHCR (Stage 05/06/09/11)
этот preflight должен остаться единственным авторитетным шагом release-runbook;
адаптируйте путь checkout/образа и env под unified Compose, не заменяя проверку.

Коды выхода:

| Код | Результат | Действие |
|---|---|---|
| `0` | `PASS` или `NOT APPLICABLE` | Продолжать можно: блокирующих попыток нет, `autopay_attempts` ещё не существует в этой схеме или `124` уже применена |
| `1` | `BLOCKED` | Остановиться, не запускать новый backend |
| `2` | `ERROR` | Остановиться: неизвестная или нечитаемая ревизия, отсутствующая обязательная таблица либо ошибка чтения/соединения |

`NOT APPLICABLE` для схемы до создания `autopay_attempts` или после применения
`124` доказывается цепочкой миграций. Отсутствующая обязательная таблица,
таблица до ревизии её создания, неожиданная ревизия и ошибка соединения всегда
дают `ERROR`, а не `PASS`.

На совершенно пустой новой базе (нет ни `alembic_version`, ни таблиц
приложения) проверка не нужна: скрипт вернёт `ERROR`, потому что ревизия ещё не
определена, и это ожидаемо только для действительно пустой базы. Если в базе
уже есть данные, но нет `alembic_version`, `ERROR` означает остановку и ручную
проверку, а не разрешение продолжить.
Проверка открывает только `READ ONLY` транзакцию с обычным `SELECT` и выводит
лишь ревизию и агрегированные счётчики по статусам, без идентификаторов
пользователей, попыток или платежей и без секретов. Пример вывода:

```text
MIGRATION 124 PREFLIGHT
schema revision: 123
transaction: read-only
blocking attempts: total=2
  charging: 1
  charged_pending_provision: 1
  autopay_reconciliation_required: 0
RESULT: BLOCKED - do not start the new backend
Reconcile the attempts by their normal autopay procedure, then run this check again.
```

При `BLOCKED` или `ERROR` не изменяйте статусы вручную, не обходите guard и не
запускайте новый backend: выполните штатную сверку автопродления и повторите
проверку.

### Обновление из GitHub Release

Используйте Bash, Docker, Compose v2, GNU `timeout`, `curl` и `jq`. Выполняйте
шаги последовательно; ненулевой код или неуспешная проверка останавливает
обновление. Не обновляйте соседние сервисы из checkout backend.

Для релизов с изменением схемы или данных резервная копия обязательна. Остановите
всех писателей — `backend`, `scheduler` и любые дополнительные экземпляры или
реплики backend/scheduler, — чтобы восстановление копии после неудачной
миграции не теряло новые записи. PostgreSQL, pgBackRest, volumes, сеть и proxy
остаются запущенными. Снимите дамп до получения и checkout
нового tag, проверьте его каталог и выполните отдельное восстановление на
изолированном PostgreSQL командами ниже. Секреты и дамп не выводите в терминал.

Пример backup с проверкой отдельным PostgreSQL 18. При ненулевом коде остановитесь;
если restore не завершён, не запускайте новый backend. Backup остаётся в
`/var/backups/ttxvpn/` для возможного восстановления; это отдельный защищённый каталог оператора.

```bash
set -euo pipefail
cd /opt/ttxvpn
STAMP=$(date -u +%Y%m%dT%H%M%SZ)-$$
RECORD="/var/backups/ttxvpn/release-$STAMP"
install -d -m 700 -o 1000 -g 1000 "$RECORD"
PREVIOUS_HEAD=$(docker compose --env-file .env -p ttxvpn -f docker-compose.yml exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version"')
PG_IMAGE=$(docker inspect -f '{{.Image}}' "$(docker compose --env-file .env -p ttxvpn -f docker-compose.yml ps -q postgres)")
printf '%s\n' "$PREVIOUS_HEAD" > "$RECORD/previous-head"
docker compose --env-file .env -p ttxvpn -f docker-compose.yml stop -t 90 scheduler backend
umask 077
docker compose --env-file .env -p ttxvpn -f docker-compose.yml exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$RECORD/database.dump"
test -s "$RECORD/database.dump"
docker compose --env-file .env -p ttxvpn -f docker-compose.yml exec -T postgres pg_restore --list < "$RECORD/database.dump" > "$RECORD/database.list"
sha256sum "$RECORD/database.dump" > "$RECORD/database.sha256"
RESTORE="ttxvpn-release-restore-$STAMP"
RESTORE_VOLUME="$RESTORE-data"
docker volume create --label "ttxvpn.release-check=$RESTORE" "$RESTORE_VOLUME" >/dev/null
docker run -d --name "$RESTORE" --network none --cpus 1 --memory 2g \
  --mount "type=volume,src=$RESTORE_VOLUME,dst=/var/lib/postgresql" \
  -e POSTGRES_HOST_AUTH_METHOD=trust --entrypoint docker-entrypoint.sh "$PG_IMAGE" postgres >/dev/null
for attempt in $(seq 1 60); do
  if docker exec "$RESTORE" pg_isready -U postgres >/dev/null 2>&1; then break; fi
  sleep 2
done
docker exec "$RESTORE" pg_isready -U postgres >/dev/null
timeout 600 docker exec -i "$RESTORE" pg_restore --exit-on-error --no-owner --no-privileges -U postgres -d postgres < "$RECORD/database.dump"
RESTORED_HEAD=$(docker exec "$RESTORE" psql -X -U postgres -d postgres -Atc 'SELECT version_num FROM alembic_version')
test "$RESTORED_HEAD" = "$PREVIOUS_HEAD"
docker stop -t 30 "$RESTORE" >/dev/null
docker rm "$RESTORE" >/dev/null
test "$(docker volume inspect -f '{{index .Labels "ttxvpn.release-check"}}' "$RESTORE_VOLUME")" = "$RESTORE"
docker volume rm "$RESTORE_VOLUME" >/dev/null
```

1. Если релиз содержит миграцию `124`, выполните предварительный preflight до
   окна, затем остановите **всех** писателей (backend, scheduler и
   дополнительные экземпляры/реплики) и повторите preflight по
   [разделу preflight](#preflight-миграции-124) до backup/checkout; ненулевой
   код останавливает обновление. Затем подготовьте и проверьте backup, если
   его требует версия; не переходите дальше при ошибке backup или restore.
2. Получите release tag через HTTPS и переключите checkout. Перед удалением
   untracked-файлов просмотрите dry-run: `git clean -nd`. Выполняйте
   `git clean -fd` только если вывод содержит исключительно временные файлы;
   ignored `.env`, прежние `backup/*`, `logs/*` и `*_SYNC.md`
   сохраняются.
3. Обновите только нужные сервисы. Backend запускается первым и применяет
   миграции автоматически; scheduler запускается после проверки backend.
4. Просмотрите ограниченные startup-логи, проверьте schema head, версию и
   readiness. Затем запустите scheduler и проверьте его логи и процесс.
5. Считайте обновление успешным только при ожидаемых версии и schema head,
   готовом API, запущенном scheduler и отсутствии новых ошибок/рестартов.

Для шага 2 используйте HTTPS и выполняйте очистку только после просмотра
dry-run:

```bash
git fetch --tags origin
git checkout <published-tag>
git clean -nd
```

Если вывод содержит только временные untracked-файлы, выполните `git clean -fd`.
При изменённых tracked-файлах, конфликте checkout или неизвестных untracked-файлах
остановитесь и сохраните их; не используйте force checkout или reset.

Пример последовательности Compose для релиза с локальной сборкой:

```bash
docker compose --env-file .env -p ttxvpn -f docker-compose.yml up -d --build --no-deps backend
docker compose --env-file .env -p ttxvpn -f docker-compose.yml logs --since 10m --tail 200 backend
docker compose --env-file .env -p ttxvpn -f docker-compose.yml exec -T backend alembic current
API_ADDRESS=$(docker port "$(docker compose --env-file .env -p ttxvpn -f docker-compose.yml ps -q backend)" 8080/tcp)
for _ in $(seq 1 12); do
  body=$(curl --silent --show-error --connect-timeout 2 --max-time 5 "http://$API_ADDRESS/api/health/ready" || true)
  echo "$body"
  printf '%s' "$body" | grep -q '"status":"ready"' && break
  sleep 10
done
curl --fail --silent --show-error --connect-timeout 2 --max-time 5 "http://$API_ADDRESS/api/version"
docker compose --env-file .env -p ttxvpn -f docker-compose.yml up -d --build --no-deps scheduler
docker compose --env-file .env -p ttxvpn -f docker-compose.yml logs --since 10m --tail 200 scheduler
docker inspect -f '{{.State.Running}} {{.RestartCount}}' ttxvpn-scheduler
```

Сверьте `/api/version` и `alembic current` с точными значениями целевого релиза;
для `v3.1.0` ожидаются `backend=3.1.0` и `124 (head)`, для тега v3.0.0 —
`102 (head)`. Readiness после
первого heartbeat бота должна вернуть `status=ready` и `reason=ready`; цикл
выше ждёт это окно до двух минут, а `bot_heartbeat_pending` после него означает
недоступность бота, а не ошибку backend. Scheduler — `true 0`. Оставьте вывод
логов видимым и разберите новые ошибки и предупреждения, влияющие на работу.
Если проверка backend не прошла, не запускайте scheduler и не обновляйте frontend
или bot. При сбое передайте оператору команды и соответствующие логи для
диагностики.

### Откат

Git checkout не отменяет миграций. Сначала остановите `backend` и `scheduler`.
Пока доступен новый образ, выполните Alembic downgrade до schema head, записанной
до обновления, и проверьте `alembic current`; только затем переключайте checkout
на предыдущий tag. Для отката `v3.1.0` → `v3.0.0` целевая ревизия — `102`:
downgrade `123` откажется работать, если появились сегменты сроков, связи
возвратов подарков или курсоры учёта, а откат также удаляет данные миграций
`103`–`114` (в том числе подарочные коды, напоминания и настройки резервного
копирования). При необходимости используйте проверенный backup и отдельное
решение оператора. Для отката `v3.0.0` → `v2.5.1` целевая ревизия — `097`:
одновременно верните frontend и bot на версии с `datagio`. Downgrade `102`
сбрасывает стандартное имя бренда и удаляет оформление/шрифт, `101`
возвращает `datagio`, `098` удаляет фотографию профиля; `100` не отменяет
пересчитанные ключи тарифов. Для прямого отката `v2.5.1` → `v2.5.0` downgrade
схемы не нужен (head `097` сохраняется). Для отката `v2.5.0` → `v2.4.0`
целевая ревизия — `092`: удалённые строки Platega `card`/`erip` не
восстанавливаются; `097` возвращает cisPay ключ `card` и подпись `CARD`,
`096` снимает колонку подсказки брендов, `095` возвращает прежние ключи
методов и платежей, `094`/`093` — прежние стандартные названия.
Если downgrade не проходит или данные нужно сохранить, остановитесь и решите,
восстанавливать ли проверенный backup: restore теряет записи, созданные после
backup. Старый код нельзя запускать на неизвестной ему schema head.

Штатное обновление не пересоздаёт PostgreSQL/pgBackRest, внешнюю сеть, volumes,
Telegram Bot API или host proxy. Не используйте `docker compose down`,
`--remove-orphans` или удаление volumes. Подробности восстановления — в
[backup/PITR](backup-and-pitr.md); изменения соседних checkout выполняют их владельцы.

## DEV по опубликованному commit

Для DEV применяйте тот же порядок backup, HTTPS checkout, targeted Compose
update и проверок schema/version/API, но target — опубликованный tag или
неизменяемый SHA. Сначала подтвердите, что runtime действительно DEV; рабочие
volumes сохраняйте. Разрушающие тесты и upgrade предыдущей схемы запускаются
только на [изолированном стенде](testing.md#запуск).

## Cloudflare Turnstile после деплоя

1. В Cloudflare Dashboard откройте **Turnstile → нужный widget → Settings**.
2. В Hostname Management добавьте frontend hostname каждого окружения. Для
   production используйте `vpn.twentur.com`; локальные hostname не добавляйте
   в production-виджет.
3. В разделе **Общие настройки → Cloudflare Turnstile** панели введите
   `Site Key` и `Secret Key`.
4. Выберите режим:
   `disabled` — выключено, `on_rate_limit` — challenge после `429`,
   `always` — обязательная проверка с cooldown.
5. При `always` выберите область `user_interface` или `global` и задайте
   cooldown от 1 до 1440 минут. По умолчанию используется 10 минут.
6. Убедитесь, что статус в панели стал `ready`. Secret Key в API и логах не
   отображается.

Cloudflare Spin для существующего widget выдаёт sitekey и prompt, но Secret Key
не включается в prompt. Backend сам выполняет канонический запрос
`https://challenges.cloudflare.com/turnstile/v0/siteverify`; frontend передаёт
только одноразовый widget token и signed challenge.

## Раздельные серверы

DNS Only, Cloudflare proxy, доверенные заголовки, nginx и диагностика с frontend —
в [сетевом runbook](deployment-network.md). Его выполняют владельцы соответствующих
сервисов; обновление backend не даёт разрешения менять host proxy или frontend.
