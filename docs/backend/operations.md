# Эксплуатация и диагностика

Команды для проверки работающего стека: состояние сервисов, логи, health-пробы,
база данных, Remnawave и DNS, SSE и остановка, резервное копирование. Запуск и
обновление описаны в [запуске и деплое](deployment.md) и [релизах](releases.md).

## Оглавление

- [Состояние и логи](#состояние-и-логи)
- [Health-пробы](#health-пробы)
- [Конфигурация и база данных](#конфигурация-и-база-данных)
- [Redis](#redis)
- [Remnawave после 5xx](#remnawave-после-5xx)
- [Очистка профилей после объединения](#очистка-профилей-после-объединения)
- [Squads тарифа отсутствуют в Remnawave](#squads-тарифа-отсутствуют-в-remnawave)
- [Дубликаты имён тарифов](#дубликаты-имён-тарифов)
- [DNS](#dns)
- [SSE, пул соединений и остановка](#sse-пул-соединений-и-остановка)
- [Файловые журналы](#файловые-журналы)
- [Резервное копирование](#резервное-копирование)

## Состояние и логи

```bash
docker compose ps
docker compose logs --tail 200 backend scheduler
docker compose logs --since 1h pgbackrest postgres
```

Порядок перезапуска и обновления backend/scheduler — в
[едином runbook](deployment.md#обновление-и-откат); PostgreSQL и shared ресурсы
не пересоздаются при обычном обновлении API.

Ошибки конфигурации при запуске ищите по префиксам `SECURITY ERROR:`,
`CONFIGURATION ERROR:` (оба останавливают процесс), `CONFIGURATION WARNING:` и
`CONFIGURATION RISK` (`CF-Ray` при выключенном `CLOUDFLARE_PROXY_ENABLED`).
Сам заголовок не подтверждает прохождение запроса через Cloudflare.
Записи уровня `ERROR` также приходят в чат ошибок отчётом раз в
`ERROR_REPORT_INTERVAL_MINUTES`.

## Health-пробы

| Endpoint | Доступ | Назначение |
|---|---|---|
| `GET /api/health/live` | Публичный | Процесс жив |
| `GET /api/health/ready` | Публичный | Процесс готов обслуживать трафик; `503` с `reason` до первого heartbeat бота, во время drain или при недоступной БД; для балансировщика |
| `GET /api/health/dependencies` | Публичный | Состояние внешних зависимостей: `status`, `remnawave`, `last_failure_kind`, `consecutive_failures`; всегда `200`, не подключайте вместо `ready` |
| `GET /api/admin/health` | Сессия администратора | Состояние зависимостей для админ-панели |
| `GET /api/system/status` | `X-Internal-Key` | Внутренний статус |

```bash
curl http://127.0.0.1:53080/api/health/live
curl http://127.0.0.1:53080/api/health/ready
curl http://127.0.0.1:53080/api/health/dependencies
```

Readiness после старта отвечает `503 bot_heartbeat_pending`, пока бот не
пришлёт первый heartbeat. После него readiness зависит только от drain и
доступности БД; последующая потеря бота или устаревший heartbeat не выводят
backend из балансировщика. Если бот недоступен уже при старте backend, после
паузы не менее 300 секунд (и не меньше трёх интервалов heartbeat) монитор
отправляет обычное уведомление о потере бота. Scheduler каждые 60 секунд
проверяет `service_heartbeats.bot` и `GET /api/health/ready` у backend; если
heartbeat старше трёх интервалов, а backend не готов по другой причине
(`draining`, БД), уведомление не отправляется. Исключение —
`bot_heartbeat_pending`: для него действует пауза выше. Если backend готов, в
error chat уходит одно уведомление; после восстановления — одно уведомление о
возврате. При старте scheduler и после возврата backend действует та же пауза,
поэтому плановый перезапуск backend не даёт ложный алерт. Состояние монитора
хранится в процессе scheduler: после его перезапуска
возможен повтор алерта или потеря recovery. Это не заменяет общий мониторинг
доступности и не проверяет внешние зависимости.

## Конфигурация и база данных

```bash
docker compose config --quiet
docker compose run --rm --no-deps backend python -m scripts.preflight
docker compose exec backend alembic current
docker compose exec -T postgres sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Запрос активных транзакций и блокировок — в
[базе данных](database.md#команды). Теоретический максимум соединений одного
процесса — `DB_POOL_SIZE + DB_MAX_OVERFLOW`; бюджет всего стека рассчитывается
при запуске ([конфигурация](configuration.md#базовые-параметры-backend-и-postgresql)).

## Redis

Состояние вспомогательного Redis (Valkey), если включён `REDIS_ENABLED`:

```bash
docker compose exec -T redis sh -c 'valkey-cli --no-auth-warning -a "$REDIS_PASSWORD" ping'
docker compose exec -T redis sh -c 'valkey-cli --no-auth-warning -a "$REDIS_PASSWORD" dbsize'
docker compose exec -T redis sh -c 'valkey-cli --no-auth-warning -a "$REDIS_PASSWORD" --scan --pattern "rl:*" | head'
```

При недоступности Redis каждое затронутое обращение пишет в лог throttled
предупреждение `Redis ... failed; falling back to PostgreSQL` (не чаще раза в
минуту) и использует таблицы PostgreSQL; readiness и работа API не прерываются.
Ключи `rl:*` — счётчики rate limit с TTL, `tgcode:*`/`tgcodepoll:*` — коды входа,
`oidcstate:*` — OIDC-состояния. Контейнер Redis не персистентен: после его
перезапуска счётчики начинаются с нуля, что допустимо для скользящих окон.

## Remnawave после 5xx

Если панель Remnawave отвечает Cloudflare `521`, `502`, `503`, `504` или
соединение завершается по таймауту, scheduler прекращает тяжёлые синхронизации
и сохраняет последний корректный IP-кэш. Лёгкая проверка доступности
выполняется раз в `REMNAWAVE_HEALTH_CHECK_INTERVAL` секунд; после успешного
ответа плановые задачи возобновляются автоматически.

Строка `Remnawave circuit opened: step=<шаг> kind=<вид> error=<текст>` называет
шаг синхронизации и вид сбоя (`timeout`, `connect`, `dns`, `network`, `http`,
`transport`, `unknown`); при открытии circuit на любом шаге строка `Hourly
Remnawave sync complete` не пишется. Несмотря на слово `Hourly` в строке лога,
синхронизация запускается каждые `STATS_SYNC_INTERVAL_MINUTES` (по умолчанию
240 минут). Транспортная ошибка POST/PATCH/DELETE, которые не
повторяются, пишется как `Remnawave request failed: method=… kind=… attempts=1`.

Circuit breaker открывается только при недоступности самой панели. Если
отдельные ноды не вернули данные (job завершился ошибкой, истёк или не уложился
в таймаут), scheduler пишет одно предупреждение `Session sync incomplete` с
причинами и сохраняет IP-кэш; остальные синхронизации продолжают работать.
Отключённые и неподключённые ноды не опрашиваются.

```bash
docker compose logs --tail 200 backend scheduler | grep -Ei 'Remnawave|circuit|recovery|session sync'
```

Полный runbook: [устойчивость внешних зависимостей](external-dependency-resilience.md).

## Очистка профилей после объединения

Очистка вторичного профиля Remnawave после merge — durable-задача scheduler
`remnawave_profile_cleanup` (`remnawave_profile_cleanup_jobs`, миграция `128`).
Успешное удаление/подтверждённое отсутствие завершает задание (`completed`,
`deleted`/`already_absent`); временные сбои повторяются с ограниченным
backoff; неоднозначный ответ, общий `404`, ошибка auth/чтения, несовпадение
идентичности или конфликт владения оставляют диагностируемый `blocked` без
DELETE. Записи cleanup-задачи содержат только job id, тип/категорию и счётчики,
без username, URL подписки и credentials; общий Remnawave-клиент при сетевой
ошибке может записать путь с числовым id профиля, но не секреты и не контакты.

Безопасный операторский разбор (без вызова Remnawave и вывода секретов):

```bash
python -m scripts.remnawave_profile_cleanup list --status blocked
python -m scripts.remnawave_profile_cleanup retry <job_id> --confirm
python -m scripts.remnawave_profile_cleanup confirm-absent <job_id> --confirm
python -m scripts.remnawave_profile_cleanup cancel <job_id> --confirm
```

Перед `retry`/`confirm-absent`/`cancel` оператор сверяет профиль в панели по
заданному числовому `id` и владельца в БД; неверные/ручные массовые удаления
запрещены. После аварии или рестарта scheduler сам подхватывает `pending` и
потерявшие lock `dispatching` задания; вмешательство нужно только для
`blocked`. Порядок и инварианты — в [профилях Remnawave](remnawave-profiles.md#удаление-объединение-и-смена-ссылки).

## Squads тарифа отсутствуют в Remnawave

Если squad из тарифа удалён на панели, Remnawave отклоняет PATCH профиля с этим
squad общей ошибкой `500` `A039` (`Update user error`; создание профиля —
`A018`) и откатывает изменение профиля. Удаляя squad, панель сама снимает его
со всех пользователей, поэтому устаревшей остаётся только ссылка в тарифе.

Первый шаг основной синхронизации Remnawave (`plan squads check`, каждые
`STATS_SYNC_INTERVAL_MINUTES`) получает список squads
панели и удаляет из всех тарифов, включая архивные, UUID, которых в нём нет.
Изменение увеличивает `config_revision` и создаёт задачу `plan_sync_jobs`, как
правка тарифа в админ-панели. На каждый очищенный тариф пишется `WARNING`
`Remnawave sync: removed squads <uuid> missing on the panel from plan '<name>'`
и отправляется уведомление `plan_squads_removed` в чат уведомлений.

Тариф не меняется:

- если панель вернула пустой список squads (`WARNING`, тарифы не трогаются);
- если при запросе списка панель недоступна (открывается circuit breaker, шаг
  `plan squads check`);
- если после очистки в тарифе не осталось бы ни одного squad. Тогда при каждом
  запуске синхронизации пишутся `ERROR` `Plan '<name>' (id=<id>) keeps squads <uuid> missing on the
  Remnawave panel ...` и `Plan-drift push skipped for <N> active users ...`:
  синхронизация не отправляет PATCH активным пользователям тарифа, а покупка и
  продление получают от панели `A039`/`A018`. Выберите новые squads тарифа в
  админ-панели.

Тарифы с squads, которых нет в кэше `remnawave_squads` (обновляется каждой
основной синхронизацией Remnawave):

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT p.id, p.name, p.is_active, missing.uuid FROM plans p CROSS JOIN LATERAL unnest(p.squad_ids) AS missing(uuid) WHERE NOT EXISTS (SELECT 1 FROM remnawave_squads s WHERE s.uuid = missing.uuid) ORDER BY p.id"'
```

## Дубликаты имён тарифов

Симптом: в отчётах scheduler каждые `STATS_SYNC_INTERVAL_MINUTES` повторяется
`ERROR` `Plan-drift push step failed: MultipleResultsFound`. Причина — два
тарифа с одинаковым `plans.name`: шаг plan-drift ищет тариф по
`users.current_plan_name` и обрывался на первом таком пользователе, оставляя
без ремонта конфигурации всех, кто шёл после него в обходе. До применения
unique-индекса (`099`) синхронизация использует тариф с меньшим `id`, как и
остальные поискы по имени.

Дубликаты и их подписчики:

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT p.id, p.name, p.is_active, p.is_archived, (SELECT count(*) FROM users u WHERE u.current_plan_name = p.name) AS subscribers FROM plans p WHERE p.name IN (SELECT name FROM plans GROUP BY name HAVING count(*) > 1) ORDER BY p.name, p.id"'
```

Исправление: оставьте один тариф на каждое имя. Лишний тариф без подписчиков
переименуйте или выключите через админ-панель (удаление тарифа в текущей
версии отключено, `409 plan_deletion_disabled`);
устаревшую строку с подписчиками переименуйте точечно в SQL, например
`UPDATE plans SET name = '\''<name>-old'\'' WHERE id = <id>;` — отображаемое
имя при этом не меняется. После дедупа примените миграцию `099`: она
останавливается с перечнем оставшихся дубликатов, пока они не устранены, и
затем создаёт unique-индекс `uq_plans_name`. `POST /api/admin/plans` отклоняет
занятое имя с `409 duplicate_plan_name`.

Начиная с миграции `100` переименование в админ-панели меняет и ключ:
сохранение `PATCH` пересчитывает `plans.name` из `name_en` (при пустом — из
`name_ru`) и в той же транзакции перепривязывает `current_plan_name`
подписчиков, поэтому ручной SQL для переименования ключа больше не нужен —
см. [каталог тарифов](plan-catalog.md#названия-тарифов).

## DNS

При ошибке DNS проверьте resolver на хосте и внутри всех сервисов:

```bash
docker exec ttxvpn-backend cat /etc/resolv.conf
docker exec ttxvpn-backend getent ahosts api.telegram.org
docker exec ttxvpn-backend getent ahosts REMNAWAVE_HOST
docker network inspect ttxvpn-network
journalctl -u docker --since '30 minutes ago'
```

Повторите `getent` в контейнерах бота и frontend. Не добавляйте IP Telegram или
Remnawave в `extra_hosts`: исправляйте upstream DNS и Docker resolver, сохранив
журналы. Исключение — закрепление адреса backend на frontend-сервере
([раздельные серверы](deployment-network.md#через-cloudflare-proxy)).

## SSE, пул соединений и остановка

Потоки SSE кабинета, поддержки и миграций не удерживают соединение пула
PostgreSQL во время ожидания событий. При повторном открытии страниц в логе не
должно быть `Database connection pool exhausted`.

Каждый API worker и scheduler держат по одному выделенному соединению
LISTEN/NOTIFY. При закрытии соединения клиент восстанавливает его автоматически.
События, отправленные во время разрыва, можно восстановить перечитыванием REST.

У одного пользователя кабинета в каждом worker открыто не больше 10 потоков
уведомлений (вкладка кабинета открывает до двух: уведомления и поддержка).
Новый поток штатно завершает самый старый: зависшие соединения не мешают новым
вкладкам. При превышении лимита вкладки поочерёдно переподключаются, это
ожидаемо.

При остановке backend (`SIGTERM`) все открытые SSE-потоки сразу завершаются
штатным концом ответа, затем Uvicorn ждёт обычные запросы в пределах
`SHUTDOWN_GRACEFUL_TIMEOUT` и выполняет паузу `SHUTDOWN_DRAIN_SECONDS`. Клиенты
переподключаются и перечитывают состояние через REST. В логе остановки должна
быть строка `Shutdown started: closing N open SSE stream(s)`, а
`docker compose stop backend` должен завершаться с кодом `0` быстрее
`stop_grace_period` (30 с):

```bash
docker compose stop backend
docker inspect ttxvpn-backend --format '{{.State.ExitCode}}'
docker compose logs --tail 20 backend | grep -E 'SSE stream|Draining|shutdown complete'
docker compose up -d backend
```

При начале drain периодический опрос платежей прекращается сразу, до паузы
завершения процесса. Уже принятые webhook-запросы могут ставить немедленные
проверки платежей, пока Uvicorn завершает запросы. Перед закрытием пулов backend
даёт оставшимся немедленным проверкам ещё до 5 секунд, затем отменяет зависшие
проверки и дожидается освобождения их ресурсов; состояние
подтверждённых провайдером платежей остаётся в БД для повторной обработки.

Ошибка периодического опроса содержит `stage` (`acquire_lock` или
`check_pending_payments`), тип исключения, число последовательных неудачных
проходов и стек вызовов. Текст исключения и строки исходного кода не пишутся,
чтобы не раскрыть реквизиты подключения или ответ провайдера. Следующий проход
выполняется через 60 секунд; успешный проход после сбоя пишет
`Payment checker recovered`. Пропуск занятой singleton-блокировки не считается
восстановлением.

## Файловые журналы

Формат строки содержит сервис и номер ошибки:
`время | уровень | service | logger | error_number | сообщение`. Для backend
поле `service` равно `backend`; предупреждения и ошибки frontend/bot приходят
через `POST /api/system/errors` и пишутся в отдельные `logs/frontend.log` и
`logs/bot.log`. Номер `error_number` определяется по известному коду в тексте
записи или равен `-`; HTTP-ответы с ошибкой дополнительно содержат заголовок
`X-Error-Number`, полный справочник — в [номерах ошибок](error-codes.md).

Файлы `logs/info.log`, `warning.log`, `error.log`, `payment.log`,
`frontend.log` и `bot.log` пишут соответствующие процессы и backend.
Задача scheduler `backup_worker` архивирует журналы после 00:00 UTC. Настройки,
защита архивов и восстановление описаны в [резервном копировании](backup-and-pitr.md).

Проверить записи конкретного сервиса и номера ошибок:

```bash
docker compose logs --tail 200 backend scheduler | rg 'service=|error_number|E[0-9]{4}'
docker compose exec -T backend sh -c 'tail -n 100 /app/logs/frontend.log /app/logs/bot.log'
```

## Резервное копирование

```bash
docker compose logs pgbackrest --since 1h
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT kind, ok, finished_at, left(message, 80) FROM pitr_status ORDER BY kind"'
docker compose exec -T backend ls -lh /app/backups /app/logs/archive
```

Мониторинг PITR, восстановление на момент времени и из дампа — в
[резервном копировании и PITR](backup-and-pitr.md).
