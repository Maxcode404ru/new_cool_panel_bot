# Тестирование

Команды запуска тестов backend, машинные контракты и области покрытия.
Проверки работающего стека — в [эксплуатации](operations.md).

## Оглавление

- [Запуск](#запуск)
- [Машинные контракты](#машинные-контракты)
- [Правила тестов](#правила-тестов)
- [Данные для разработки](#данные-для-разработки)
- [Области покрытия](#области-покрытия)

## Запуск

Основной путь — `compose.performance.yml`, отдельно от рабочего DEV.
`conftest.py` удаляет и пересоздаёт `ttxvpn_test` на сервере из `DATABASE_URL`,
а `test_migration_chain.py` пересоздаёт дополнительные `ttxvpn_chain_*` базы.
Даже имя disposable-БД в URL не защищает остальные БД того же сервера.
Обычный `docker compose run backend pytest` не является безопасным запуском:
он получает рабочий `.env` и доступ к рабочему PostgreSQL.

Из корня checkout в Bash, с Docker, Compose v2 и GNU `timeout`:

```bash
cd /opt/ttxvpn/services/backend
set -euo pipefail
export COMPOSE_PROJECT_NAME="ttxvpn-performance-$(date -u +%Y%m%d%H%M%S)-$$"
pc() { docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f compose.performance.yml "$@"; }
pc config --quiet
```

Полный прогон с ограничением времени (GNU `timeout`):

```bash
timeout --foreground 40m docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f compose.performance.yml run --rm --build --name "$COMPOSE_PROJECT_NAME-runner" runner pytest -q
# Выборочная проверка вместо полного набора:
timeout --foreground 15m docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f compose.performance.yml run --rm --build --name "$COMPOSE_PROJECT_NAME-runner" runner pytest -q tests/test_migration_chain.py tests/test_preflight.py tests/test_scheduler_process.py tests/test_readiness_and_budget.py
```

`pytest.ini`: `asyncio_mode = auto`, `testpaths = tests`. Код запекается в образ;
всегда используйте `--build`. Один runner за раз: параллельные pytest-процессы
на одном стенде пересоздают одинаковые базы. Сначала дайте завершиться сборке;
для медленной холодной сборки отделите `pc build runner` от лимита тестов.

Стенд использует PostgreSQL 18 (`postgres:18-alpine`), отдельный именованный
volume, внутреннюю сеть без внешнего egress и без опубликованных портов.
Имена контейнеров привязаны к `$COMPOSE_PROJECT_NAME` (`-database`, `-runner`),
поэтому параллельные проекты не сталкиваются. Нет `env_file`, bind mounts
рабочего проекта, глобально фиксированных имён или внешних сетей/volumes.
Шесть ключей шифрования, JWT и internal key фиктивны;
`--env-file /dev/null` исключает автозагрузку корневого `.env` самим Compose.
Лимиты: PostgreSQL 1 CPU/1 GiB, runner 2 CPU/2 GiB; сборка не ограничена ими.
Пулы приложения сохраняют defaults: бюджет API + scheduler с резервом — 106
соединений; PostgreSQL стенда запускается с `max_connections=150`.
Стенд делит ресурсы хоста: прекратите проверку при давлении на диск, OOM,
росте задержек рабочего сервиса или достижении 15 минут. Увеличение бюджета
или размера нагрузки требует отдельного решения; это не production benchmark.

`Ctrl-C`/таймаут прерывает клиент, но не гарантирует остановку контейнера.
Проверьте и остановите только свой runner, затем PostgreSQL. Удаление ниже
допустимо лишь для уникального проекта, созданного этим запуском:

```bash
pc ps -a
docker ps -a --filter "name=^/$COMPOSE_PROJECT_NAME-runner$" --format '{{.Names}} {{.Status}}'
if docker container inspect "$COMPOSE_PROJECT_NAME-runner" >/dev/null 2>&1; then
  test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$COMPOSE_PROJECT_NAME-runner")" = "$COMPOSE_PROJECT_NAME"
  docker stop -t 30 "$COMPOSE_PROJECT_NAME-runner"
  if docker container inspect "$COMPOSE_PROJECT_NAME-runner" >/dev/null 2>&1; then
    docker rm "$COMPOSE_PROJECT_NAME-runner"
  fi
fi
pc stop -t 30 postgres
pc rm -f postgres
# Сверьте ownership label и удаляйте volume только если данные больше не нужны:
test "$(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' "${COMPOSE_PROJECT_NAME}_performance_data")" = "$COMPOSE_PROJECT_NAME"
docker volume rm "${COMPOSE_PROJECT_NAME}_performance_data"
test "$(docker network inspect -f '{{index .Labels "com.docker.compose.project"}}' "${COMPOSE_PROJECT_NAME}_default")" = "$COMPOSE_PROJECT_NAME"
docker network rm "${COMPOSE_PROJECT_NAME}_default"
```

Не используйте глобальные prune, удаление shared-образов или команды рабочего
Compose. Для повторного использования данных пропустите удаление volume.
Нагрузки, их бюджеты и синтетические mock-сценарии — в
[измерениях](capacity-measurements.md#изолированный-стенд).

## Машинные контракты

Машинные контракты проверяются на изолированном PostgreSQL 18 в
`compose.performance.yml`. Последний подтверждённый полный прогон (Unreleased,
схема `128`, Stage 09C): **2827 passed, 2 skipped** (16m53s, exit 0). Полный прогон ограничен `timeout 40m` и job timeout 45m в CI. Пропуски — проверки
восстановления backup, которым нужен второй одноразовый PostgreSQL из
`compose.backup-test.yml` (отдельный прогон: 2 passed). Исторические промежуточные
прогоны отдельных функций заменены актуальным результатом текущего набора;
миграции `125`–`127` и обратимость цепочки дополнительно проверяются в
`test_migration_chain.py`.

| Файл | Тест | Что фиксирует |
|---|---|---|
| `services/backend/tests/route_contract.json` | `test_route_contract.py` | Пути, методы, зависимости авторизации и модели ответа всех маршрутов |
| `services/backend/tests/user_service_surface.json` | `test_user_service_surface.py` | Публичную поверхность пользовательских сервисов |

Обновляются только при намеренном изменении, в том же наборе изменений, с
проверкой diff. Пользователь контейнера не может записать смонтированный файл,
поэтому перегенерация выполняется с `-u 0`:

```bash
pc run --rm --build -u 0 -v "$PWD/tests:/app/tests" runner python -m tests.test_route_contract --write
pc run --rm --build -u 0 -v "$PWD/tests:/app/tests" runner python -m tests.test_user_service_surface --write
```

## Правила тестов

- Сетевые вызовы Remnawave, Telegram и платёжных систем заблокированы и
  заменяются точечными mock-функциями сервисов.
- HTTP-тесты, отправляющие POST в `/api/payments`, `/api/me` и другие пути под
  защитой режима обслуживания, подменяют
  `app.middleware.maintenance.is_maintenance_active`. Тесты, доводящие платёж до
  завершения вне `client`, подменяют также `app.services.notify._send`. Иначе
  глобальный engine `app.database` оставляет соединение из закрытого event
  loop, и последующие тесты (например `test_readiness_and_budget.py`) падают с
  `attached to a different loop`. Утечка зависит от порядка тестов; для поиска
  запускайте пару `pytest tests/<module>.py tests/test_readiness_and_budget.py`.
  Rate-limit middleware после Stage 09 делает rollback общей request-сессии при
  таймауте или ошибке БД: прежде отменённый по `asyncio.timeout` запрос оставлял
  invalid transaction, и endpoint падал с `PendingRollbackError`. Regression
  test: `tests/test_rate_limit.py::test_rate_limit_db_timeout_does_not_poison_the_request_session`.
- `conftest.py` для каждого теста создаёт отдельный NullPool-engine для
  фоновых сессий `admin_migrations` и `community_discount`, а после теста
  отменяет незавершённые задачи `admin_migrations._running_tasks`. Engine на
  всю сессию pytest хранит `asyncio.Lock` первого подключения из чужого event
  loop, а брошенная задача миграции держит транзакцию, и `TRUNCATE` следующего
  теста зависает. Тест, которому нужен результат миграции, сам ожидает задачу
  из `_running_tasks`.
- Тесты не зависят от `BOT_TOKEN` и других внешних значений окружения:
  нужные настройки задаются через `monkeypatch.setattr(settings, ...)`.
- Совместимость обновления проверяется запуском предыдущего tag с его `.env` в
  изолированном compose-проекте, затем нового кода на тех же volumes.

## Данные для разработки

Тестовый технический пользователь для DEV создаётся отдельно по согласованной
процедуре и не переносится в production. Реальные токены и ключи нельзя
добавлять в Git, документацию или контракты между сервисами.

## Области покрытия

- `test_google_id_token_algorithm.py` — Google ID Token принимается только с
  `RS256`; `HS256` и `none` отклоняются до запроса JWKS, а корректные подпись,
  audience и issuer проверяются.

- `test_oauth_redirects.py`, `test_external_auth_provider_config.py`,
  `test_admin_external_auth.py`, `test_telegram_db_backed_state.py`,
  `test_readiness_and_budget.py`, `test_preflight.py`,
  `test_bot_heartbeat_monitor.py` — единый
  `{base}/api/auth/<provider>/callback` из `OAUTH_REDIRECT_BASE_URL` или первого
  HTTPS-origin, отсутствие ENV-fallback для credentials и legacy-импорта
  провайдеров, Telegram в админском списке и write-only secret, публичная
  доступность по БД, `503 provider_unavailable` без credentials, независимый
  code-login, обязательные bootstrap-переменные бота, readiness-гейт первого
  heartbeat и alert после паузы, если бот был недоступен уже при старте
  backend.

- `test_referral_custom_code.py` — новый `login`-префикс отклоняется в любом регистре без смены текущего кода; повторная отправка и возврат к исходному коду идемпотентны; коды 3–20 `[A-Z0-9]`, включая `TEST2345`, принимаются.

- `test_gifts.py` — подарочный quote со скидкой покупателя и устройствами,
  создание кода и уведомлений, оплата с баланса и провайдера, активация без
  тарифа, подтверждение смены тарифа, идемпотентность, реферальная привязка,
  ограничение устройств по максимуму тарифа, повторное использование скидки и
  отзыв кода при возврате.

- `test_plan_display_name.py`, `test_plan_catalog_discount_percent.py`,
  `test_quote_discount_details.py`,
  `test_promo_code_updates.py` — `display_name` каталога по RU/EN/языку
  аккаунта/fallback и после переименования, `current_plan_display_name` в
  кабинете и боте (архивный, отсутствующий тариф, без тарифа), неизменность
  ключа, срока и устройств; `discount_percent` по максимуму источников, истёкший
  и ограниченный тарифом промокод, период привилегии, `null` без сессии;
  checkout quote по каждому источнику скидки, персональный скрытый тариф,
  ограничения периода/тарифа и экономию только на тарифе при продлении и смене;
  внутренний персональный каталог по `telegram_id` совпадает с cabinet по
  цене, языку и видимости; архивный тариф виден только своему владельцу в
  пределах 30 дней, а чужим аккаунтам и после срока не показывается; JWT не
  позволяет выбирать пользователя, неверная авторизация/ID и неизвестный
  пользователь отклоняются. Изменение промокода всех типов действует только
  на новые активации.

- `test_project_branding.py` и `test_migration_chain.py` — настройки по умолчанию,
  admin-доступ, HTTPS URL-источники, SSRF и redirect-ограничения, допустимые
  форматы/размеры/разрешение, PNG-нормализация, тема/фон/акценты/шрифт,
  нормализация цветов и коды ошибок, WOFF2-загрузка с сигнатурой и лимитом,
  точные байты и ревизии публичного шрифта, первый корректный HTTPS-origin,
  nullable fallback без HTTPS и приватность публичного ответа,
  смена/очистка логотипа и отклонение устаревшей ревизии; миграция `089` создаёт
  исходный бренд без логотипа, а `102` добавляет оформление, сохраняет
  пользовательские данные и заменяет только стандартное имя `TWENTUR VPN`.

- `test_platega_disputes.py` — повторный и параллельный `CONFIRMED` без
  двойного начисления, цикл `DISPUTED` → `CONFIRMED`, `DISPUTED` без таймаута,
  chargeback (одно списание, конечный `refunded`, платёж в ожидании), заморозка
  при долге, возобновление после пополнения, частичное пополнение, сбой панели,
  срок устройств, фоновый проход и отрицательная сумма в истории баланса.

- `test_broadcast.py`, `test_broadcast_edit.py` — запись доставок с
  `message_id`, подсчёт ошибок отправки, атомарный запуск запланированных
  рассылок, правка всех полей запланированной и только текста/медиа
  отправленной рассылки, коды ошибок, лимиты длины Telegram, удаление
  (сразу, с ожиданием очистки Telegram, без доставок), правка текста, подписи
  и медиа с повторным `file_id`, удаление свежих сообщений и заглушка для
  старых, пауза при сбое Telegram, классификация ответов и повтор после `429`.
  Полный прогон на изолированном стенде: 1551 passed.

- `test_information_visibility.py` — отключённые разделы информации, всегда
  читаемые юридические документы `terms`/`privacy` при выключенной видимости и
  пустых телах.
- `test_internal_bot.py`, `test_migration_chain.py::test_bot_runtime_settings_are_seeded_with_safe_defaults`,
  `test_preflight.py::test_preflight_rejects_out_of_range_bot_heartbeat_interval` —
  внутренний контракт бота: `GET /api/internal/bot/settings` отдаёт
  ограниченные значения из БД с fallback на окружение, `GET/PATCH
  /api/admin/settings/bot` отклоняет вне-диапазонные и `null`-значения,
  окно контроля heartbeat обновляется из сохранённого значения, legacy-импорт
  наследует `BOT_HEARTBEAT_INTERVAL_SECONDS` только у нетронутой строки,
  `GET /api/version` содержит маркер `bot-runtime-v1`; статус
  `terms` не создаёт пользователя, атомарное принятие условий создаёт ровно
  одного пользователя с меткой согласия и языком, идемпотентно при повторе,
  привязывает реферала и кампанию, возвращает `is_banned` для заблокированных и
  сохраняет прежнюю семантику `POST /api/users`; миграция `103` сеет
  безопасные значения по умолчанию, preflight отклоняет интервал heartbeat
  вне 5–300.
- `test_auth_terms_consent.py`, `test_redis_ephemeral_stores.py`,
  `test_telegram_db_backed_state.py`,
  `test_migration_chain.py::test_auth_consent_columns_default_to_false` —
  строгое согласие при входе: query принимает только `true`, Mini App — только
  JSON boolean `true`; отсутствие и варианты `false`/`1`/строк дают
  `400 terms_required` без состояния, кода, пользователя или сессии; `mode=link`
  игнорирует согласие; код входа без согласия нельзя подтвердить; успешный вход
  записывает отметку новому пользователю и сохраняет существующую; схема `104`
  добавляет неотрицаемые столбцы с `false` по умолчанию в состояния OAuth и
  коды входа для Redis и PostgreSQL.
- `test_inactive_device_cleanup.py`, `test_remnawave_fresh_devices.py` —
  строго более 30 суток, только активные подписки, свежая активность и смена
  статуса во время прохода, отсутствие stale-fallback, сбои панели,
  идемпотентность, очистка локальных данных и keyset-страницы.
  Вместе с ручным удалением, scheduler, прежней очисткой тарифов, контрактами
  и readiness: 51 passed, 485 warnings (pytest-asyncio, SQLAlchemy, asyncpg).
- `test_subscription_expiry_notifications.py` — окна 5/3/1 дня выбирают самое
  срочное напоминание, каждое напоминание отправляется один раз на срок,
  продление начинает новый цикл, неудачная доставка не расходует слот,
  `notifications_muted` отключает звук, кнопка «Продлить тариф» использует
  callback `menu:subscribe`, а неактивные, истёкшие, забаненные, безтарифные и
  пользователи без Telegram пропускаются; scheduler регистрирует задачу каждые
  8 часов под singleton-lock.
- `test_admin_system_stats.py` — диск установки отдельно от Docker и других
  дисков, read-only probe, отсутствие доступа и замера, нулевое свободное место,
  nullable-контракт, прежние системные поля и доступ только администратора.
  Проверка с `test_admin_earnings.py`, `test_route_contract.py` и
  `test_readiness_and_budget.py`: 57 passed, 530 warnings; предупреждения
  pytest-asyncio, циклических внешних ключей SQLAlchemy и очистки asyncpg.
- `test_admin_earnings.py` — московские календарные границы суток, недели и
  месяца, смена года, високосный февраль, только внешние платежи без повторного
  учёта списаний баланса, совпадение с недельным графиком и доступ администратора.
- `test_bot_blocked_check.py`, `test_admin_user_search.py`,
  `test_community_free_plan.py` — очистка ошибочных блокировок без Telegram ID,
  защита от смены ID во время проверки, список/карточка/счётчик админки и
  отсутствие проверок сообщества и скидки у непривязанного пользователя.
- `test_bot_heartbeat_monitor.py` — граница трёх интервалов, пауза после
  старта и после возврата backend, пропуск при недоступном backend, одно
  уведомление при устаревшем или отсутствующем heartbeat, повтор после ошибки
  доставки с cooldown, очистка неудачного алерта после восстановления, повторный
  алерт после неудачного recovery, новое уведомление о восстановлении и
  фактическая передача `backend_ready` из `run_bot_heartbeat_monitor`.
  Регистрация задачи в scheduler под singleton-lock проверяется отдельно в
  `test_scheduler.py`; замена и удаление ожидающей копии уведомления по
  dedupe-ключу — в `test_telegram_channels.py`; выделенная очередь critical alert
  и forwarding ключа — в `test_notification_routing.py`.
- `test_migration_chain.py` — схема, построенная миграциями, upgrade/downgrade,
  отсутствие стартовых правил rate limit после `062`, миграция `081`:
  существующий тариф сохраняет цену и срок, получает `white_lists_enabled=false`;
  `088` удаляет флаг, сохраняя тарифы и локации, а downgrade восстанавливает
  колонку со значением `false`; затем проверяются downgrade до `080` и повторный
  upgrade; `089` создаёт branding singleton с исходным `TWENTUR VPN` и без
  логотипа; `102` добавляет оформление и шрифт, сохраняет пользовательские
  название/логотип и заменяет только стандартное имя;
  `090` заменяет старый шаблон описания подписки только у неизменённых
  провайдеров и сохраняет пользовательский текст;
  `093` и `094` обновляют стандартные названия способов оплаты, не затрагивая
  пользовательские подписи; `095` переименовывает ключи методов и платежей и
  откатывает их при downgrade; `096` добавляет, а `097` удаляет подсказки по
  брендам карт; `097` переводит cisPay на `card_mir`, удаляет Platega
  `card`/`erip` и проверяет конфликт ключей до изменения данных;
  `082` очищает только
  ошибочные блокировки без Telegram ID, откат их не восстанавливает.
- `test_preflight.py`, `test_runtime_configuration.py`,
  `test_owner_id_config.py` — проверки запуска, шифрование по категориям,
  приоритет настроек из БД, перенос legacy ENV.
- `test_security_audit_fixes.py`, `test_access_log_redaction.py` — отсутствие
  секретов в ответах и логах.
- `test_telegram_channels.py`, `test_chunked_uploads.py`,
  `test_error_reports.py` — строгая маршрутизация ботов без fallback на
  основной бот, отправка частями, отчёты об ошибках.
- `test_payment_processing.py::test_poller_applies_sql_timeout_boundaries_and_webhook_priority`,
  `test_payment_processing.py::test_poller_uses_500_id_pages_and_fixed_max_id` —
  точные SQL-границы срока, приоритет webhook-маркера и страницы по 500 ID с
  фиксированным верхним ID.
- `test_payment_checker_shutdown.py::test_immediate_queue_is_bounded_and_limits_concurrency`,
  `test_payment_checker_shutdown.py::test_active_webhook_duplicate_requests_one_follow_up_check`,
  `test_webhooks.py::test_platega_webhook_queues_durable_check_and_acknowledges` и
  `test_webhooks.py::test_platega_webhook_keeps_durable_marker_when_immediate_queue_is_full`
  — дедупликация и предел очереди; при переполнении маркер проверки сохраняется
  в БД, а webhook подтверждается без ожидания провайдера.
- `test_webhooks.py`, `test_payment_*.py`, `test_moxin*.py` — динамические
  webhook-пути, локализация описаний Platega и обработка платежей.
- `test_cispay.py` — точная подпись webhook, сверка магазина, ID, заказа, суммы,
  валюты и метода, явный sandbox marker для webhook и status API, счёт с
  зафиксированным способом SBP/карта/USDT, исходная сумма RUB и USD-сумма
  криптоплатежа, ошибка минимума провайдера, отказ зачислять sandbox `PAID` и
  однократный полный возврат.
- `test_payment_methods.py`, `test_admin_payment_methods.py` — канонические
  английские названия и ключи всех поддерживаемых пар, карточные методы только
  `card_mir`/`CARD MIR`, `yoomoney`/`YOOMONEY`, нормализация старых `mir_card`,
  `ru_card`, Anore/cisPay `card` в `card_mir`, отказ для `world_card`, Platega
  `card` и `erip`, `display_name` публичного каталога и зарезервированные
  будущие подписи, которые нельзя создать через админ-API.
- `test_2328pay_*.py` — подписи, ошибки провайдера, checkout кабинета/бота,
  настройки и секреты, однократное зачисление и восстановление финализации.
- `test_anore.py`, `test_anore_checkout.py` — точная подпись Anore, проверка
  магазина/ID/заказа/суммы/валюты, hosted checkout с фиксированным методом,
  `Idempotency-Key`, настройки `shop_id`/`api_key`/`webhook_secret`, checkout
  кабинета и бота, ручная проверка и очереди webhook-проверок; сумма счёта
  `amount` сверяется с допуском 0.01 ₽, `rubAmount` информационный
  (кейс `amount=1197.94`/`rubAmount=1198.00` завершается с зачислением
  1197.94 и аудитом `provider_rub_amount`), расхождение суммы ставит
  авторитетную проверку в очередь с ответом 200, терминальные платежи и
  повторные `Anore-Delivery-Id` не зачисляются повторно, `user_identity`
  собирается по приоритету telegram_id → email → `external_id` и обязательно
  для создания счёта.
- `test_autopay.py::test_run_tick_creates_attempts_in_pages_and_skips_partial_cycles`
  — пакетное создание попыток без изменения неполного цикла;
  `test_autopay.py::test_stuck_charging_resets_to_pending_no_money_moved`,
  `test_autopay.py::test_restart_does_not_repeat_a_succeeded_attempt`,
  `test_autopay_external_crash.py::test_crash_before_remnawave_confirmed_retries_idempotently_no_redebit`
  и `test_autopay_external_crash.py::test_ambiguous_recovery_never_retries_and_never_refunds`
  фиксируют восстановление без повторного списания, повторной отправки при
  неопределённом результате и лишнего возврата.
- `test_autopay_community_fallback.py` — откладывание автоплатежа при
  неподтверждённом участии в сообществе до последней попытки, списание по
  сохранённому статусу, одна проверка за тик, классификация ответов
  `getChatMember`.
- `test_autopay_entitlement.py` — выдача оплаченного тарифа и периода из
  платежа, ручная смена тарифа во время и после списания, однократный возврат
  при повторном восстановлении, отложенный возврат при недоступной Remnawave и
  при новой покупке во время повторной отправки, синхронизация панели без
  переноса неподтверждённого срока, продолжение `run_tick` после сбоя попытки,
  неверные ссылки оплаты и неопределённый результат отправки.
- `test_telegram_oidc_login.py` — вход Telegram OIDC только по привязанному
  `sub` или целочисленному `id`, без поиска по username.
- `test_telegram_profile_sync.py` — обновление полей профиля из Telegram;
  `photo_url` (`users.photo_url`, миграция `098`): запись из claim `picture`
  OIDC и `photo_url` MiniApp `initData`, сброс в `null` при отсутствии фото,
  сохранение прежнего значения у потоков без данных о фото, отбрасывание
  URL длиннее 512 символов, nullable `photo_url` в `GET /api/me` и миграция
  `098` в цепочке `test_migration_chain.py`.
- `test_referral_resilience.py` — первый платёж и привязка реферала в разных
  SQL-сессиях, обновление устаревшей атрибуции под блокировкой.
- `test_device_addon_switch.py` — лимит новых устройств при смене тарифа,
  перенос ранее оплаченных и отказ cabinet API до списания баланса.
- `test_bedolaga_sse.py` — авторизация SSE кабинета и админки закрывает
  короткую сессию БД до создания потока.
- `test_support_ticket.py` — до 10 изображений в сообщении без других лимитов;
  списки и детали не загружают байты; выдача по `image_id` и первого
  изображения прежним маршрутом. `test_migration_chain.py` проверяет перенос
  изображений миграцией 080 и её откат.
- `test_ticket_autoclose.py` — закрытие только открытых тикетов с последним
  ответом сотрудника старше 72 часов, сохранение открытыми тикетов с последним
  сообщением пользователя и подсчёт тикетов, ожидающих ответа администратора.
- `test_plan_locations.py` — CRUD локаций по сквадам, флаг из ISO-каталога,
  порядок и уникальность названия, вывод локаций в тарифах, legacy-полезная
  нагрузка и SVG-эндпоинты; проверка всех 237 кодов каталога через SVG и
  валидацию локаций, включая трёхбуквенные региональные коды.
- `test_squad_order.py` — глобальный порядок сквадов и локаций, `location_groups`
  в публичном каталоге, добавление новых и возврат удалённых сквадов,
  перенос локации в конец целевого сквада, stale/duplicate/foreign reorder без
  частичных изменений.
- `test_plan_config_sync.py` — порции синхронизации тарифа, повторы и
  повторная отправка текущих параметров после смены тарифа во время PATCH.
- `test_sse_shutdown.py` — при начале остановки все SSE-потоки (кабинет,
  поддержка, миграции) штатно завершаются, в том числе при заполненной очереди;
  `SIGTERM` закрывает их через event loop; поток сверх лимита пользователя
  закрывает самый старый.
- `test_payment_checker_shutdown.py` — остановка опроса при SIGTERM,
  подтверждение webhook во время drain, ожидание освобождения ресурсов,
  безопасный стек ошибок и сообщение о восстановлении.
- `test_startup_diagnostics.py` — эффективные настройки уведомлений из БД,
  готовность технического бота и предупреждение о ключе только при включённом PITR.
- `test_readiness_and_budget.py`, `test_health_dependencies.py` — readiness,
  drain, бюджет соединений, таймауты проб и диагностика зависимостей.
- `test_pitr_monitor.py` — правила R1–R7, повтор и сообщение о восстановлении.
- `test_rate_limit.py`, `test_client_address.py`, `test_cloudflare_ips.py` —
  лимиты, адрес клиента и безопасное закрытие сессии; heartbeat с внутренним ключом.
- `test_scheduler.py`, `test_worker_compatibility.py`, `test_sync_paging.py`,
  `test_log_rotation.py` — фоновые задачи и их совместимость с несколькими
  процессами.
- `test_http_client_pools.py::test_integration_clients_are_reused_separate_and_closed`,
  `test_http_client_pools.py::test_direct_clients_are_scoped_to_the_running_loop` и
  `test_http_client_pools.py::test_telegram_token_rotation_uses_the_reused_client`,
  и `test_remnawave.py::test_resilient_client_reads_url_credentials_and_timeouts_per_request`
  — раздельные ограниченные HTTP-пулы, закрытие и текущие URL, credentials и
  таймауты для каждого запроса.
- `test_stats_queries.py::test_user_stats_aggregate_in_one_query` — счётчики и
  баланс пользователей возвращаются одним SQL-запросом.
- `test_bulk_actions.py::test_bulk_action_candidate_query_selects_only_user_ids`
  — выборка массового задания проецирует только ID пользователей.
- `test_remnawave_sync.py::test_hwid_sync_publishes_only_a_complete_paged_snapshot`,
  `test_remnawave_sync.py::test_hwid_sync_preserves_live_cache_when_a_page_is_incomplete`,
  `test_remnawave_sync.py::test_session_sync_preserves_cache_when_a_node_does_not_return_data`,
  `test_remnawave_sync.py::test_session_sync_stages_duplicate_ips_with_latest_last_seen`,
  `test_remnawave_sync.py::test_session_sync_cancels_workers_when_bounded_queue_is_full`,
  `test_remnawave_sync.py::test_session_sync_drains_saturated_queue_before_propagating_node_failure` и
  `test_remnawave_sync.py::test_sync_staging_database_errors_do_not_log_bind_payloads`,
  `test_remnawave_sync.py::test_bulk_pull_keeps_local_changes_made_after_the_snapshot`,
  `test_remnawave_sync.py::test_bulk_pull_keeps_renewal_from_a_transaction_started_before_the_snapshot` и
  `test_remnawave_sync.py::test_sync_continues_after_bulk_pull_database_failure` —
  полная публикация снимка, сохранение живого кэша и локальных изменений при
  неполном ответе или сбое, ограничение очереди и отсутствие SQL bind-данных в логах.
- `test_migration_chain.py::test_2328pay_provider_id_migration_renames_rows_and_downgrades_them`
  — миграция `085`: платежи, способы оплаты, настройки, webhook-путь по
  умолчанию и имена секретов получают ID `2328pay`, downgrade возвращает `pay2328`.
- `test_migration_chain.py::test_remnawave_staging_migration_preserves_live_cache_across_rollback`
  — миграция `084`: upgrade, downgrade и повторный upgrade сохраняют данные
  пользователей и действующие HWID/IP-кэши.
- `test_remnawave_sync.py::test_cache_publish_preserves_live_rows_after_unlogged_stage_loss`
  и `test_remnawave_sync.py::test_valid_empty_stage_snapshot_clears_live_caches`
  отличают утрату staging после аварии от корректного полного пустого снимка.
- `test_redis_ephemeral_stores.py` (через `tests/fake_redis.py`) — счётчики
  rate limit и логина в Redis с фиксированными окнами и TTL, полный жизненный
  цикл кода входа (создание, подтверждение one-time claim, повторное
  использование, poll-потребление), OIDC-состояния через GETDEL, отклонение
  чужого провайдера и возврат на путь PostgreSQL при любой ошибке Redis.
- `test_ephemeral_cleanup.py` — правила хранения: просроченные коды и
  состояния авторизации (24 ч), лимиты входа (30 дней), терминальные доставки
  тикетов (30 дней), уведомления (90 дней) и закрытые оповещения о абьюзе
  (90 дней); свежие и открытые записи сохраняются.
- `test_log_rotation.py` — подбор «осиротевших» датированных файлов за любые
  прошлые дни, игнор неизвестных имён и будущих дат, удаление просроченных
  датированных файлов из каталога журналов, продолжение архивации при отказе
  одного файла и сборки за фактический день.
- `test_remnawave_profile_lifecycle.py` — немедленное создание отключённого
  минимального профиля при регистрации (включая OIDC с подтверждённым
  email), сохранение снимка и credentials при пересоздании профиля,
  синхронизация профилей перед бэкапом БД, восстановление отсутствующих
  профилей по возрастанию `id` с сохранением пути подписки, ключей и статусов
  `LIMITED`/`EXPIRED`, принудительный `DISABLED` без сквадов для профиля без
  тарифа, проверка владельца при поглощении существующего профиля, пропуск
  пользователей с открытым delivery intent и per-user блокировкой, поглощение
  owned-профиля платной доставкой при коллизии username, редактирование
  credentials в админской сверке доставок, устойчивость бэкапа при сбое
  синхронизации, удаление профиля из админки и объединение аккаунтов с
  минимальным профилем.
- `test_remnawave_profile_cleanup.py` — durable-интент merge в одной
  транзакции, отсутствие DELETE при отсутствии профиля, rollback/ошибка
  commit, строгие ответы адаптера (`204`/`A025` против общего `404`/auth/5xx),
  crash до/после claim и после DELETE, retry/backoff/лимит попыток,
  идемпотентность, fence привязки при restore/создании, смена владельца
  между чтением и DELETE, два worker и устаревший claim, отсутствие открытой
  транзакции при HTTP, отсутствие секретов в логах, операторские действия и
  upgrade/replay/downgrade/конфликт миграции `128`.
- `test_preflight_migration_124.py` — дополнительно проверяет пустую БД без
  `alembic_version`, отсутствующую обязательную таблицу после `124` и отказ
  доступа как `ERROR` (код `2`), не считая их `PASS`.
- `test_campaign_referral_links.py` и
  `test_migration_chain.py::test_campaign_link_migration_resolves_referral_duplicates_in_favor_of_campaign`
  — запрет совпадения метки кампании и реферального кода, зарезервированные
  built-in payload-префиксы, конкурентная сериализация меток и кодов,
  приоритет кампании в привязке и миграции `127` с откатом пользователя на
  исходный код.
- `test_admin_employees.py` — CRUD сотрудников и пресеты ролей, ограничения
  владельца, матрица доступа всех пяти ролей, ограничение кампаний партнёра,
  немедленное действие смены роли/удаления по существующему JWT, права в
  токене входа, защита владельца/сотрудников от удаления и бана/разбана
  администратором во всех путях (single, bulk, anti-sharing, внутренние
  bot-endpoints), отклонение забаненного JWT сотрудника, а также fail-closed
  проверка соответствия всех `/api/admin/*` маршрутов правилам прав.
