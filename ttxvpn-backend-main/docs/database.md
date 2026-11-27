# База данных и миграции

Владение данными, правила миграций Alembic, текущая head и замечания о
совместимости отдельных миграций. Порядок выкатки и отката — в
[едином runbook](deployment.md#обновление-и-откат), резервное копирование — в
[резервном копировании и PITR](backup-and-pitr.md).

## Оглавление

- [Владение данными](#владение-данными)
- [Команды](#команды)
- [Применение при запуске](#применение-при-запуске)
- [Правила миграций](#правила-миграций)
- [Текущая head](#текущая-head)
- [Замечания по миграциям](#замечания-по-миграциям)

## Владение данными

- PostgreSQL 18 — источник истины для пользователей, балансов, платежей,
  подписок, настроек, durable-задач и состояния синхронизации.
- Только backend пишет в БД. Бот и frontend обращаются к данным только через
  API; бот никогда не читает PostgreSQL напрямую.
- Секреты интеграций хранятся в `application_secrets` зашифрованными
  AES-256-GCM ([безопасность и секреты](security-and-secrets.md)).
- Будущий второй backend должен использовать тот же primary; независимая
  база записи и накопление несинхронизированных изменений запрещены. Redis —
  вспомогательный слой эфемерных данных (счётчики rate limit, коды входа,
  OIDC-состояния) и никогда не авторитетное хранилище платежей или подписок;
  при `REDIS_ENABLED=false` или недоступности Redis все операции возвращаются
  на путь PostgreSQL ([конфигурация](configuration-reference.md#redis)).
- Правила хранения временных данных (`ephemeral_cleanup`, раз в час):
  просроченные более 24 часов `telegram_login_codes`,
  `external_auth_states` и `account_merge_challenges`; строки
  `telegram_login_rate_limits` неактуальнее 30 дней; доставленные и
  пропущенные `ticket_notification_deliveries` старше 30 дней; `notifications`
  старше 90 дней; закрытые `subscription_abuse_alerts` старше 90 дней.
  `rate_limit_counters` чистятся отдельной задачей раз в 15 минут (окно
  старше 2 дней). Финансовые журналы (`payments`,
  `admin_balance_adjustments`, `autopay_*`) не удаляются.
- Файлы медиа рассылок (`media_assets.data`) и изображения тикетов хранятся в
  БД как `LargeBinary`. Изображения сообщений хранятся в
  `support_ticket_message_images.data` (до 10 на сообщение, `position` с нуля);
  прежние `support_ticket_messages.image_data` оставлены только для отката
  миграции `080` и новым кодом не заполняются; `data` отложен с `raiseload`, байты загружает
  только `tickets.get_message_image`.
- Группы локаций тарифов хранятся в `plan_location_categories` и
  `plan_locations`; нормализованные байты иконок локаций — в `icon_data`.
  Поле отложено с `raiseload`, порядок задан `position`, удаление тарифа
  каскадно удаляет связанные группы и локации.
- Название проекта, оформление (тема, фон, три акцентных цвета, выбор шрифта),
  исходный HTTPS URL логотипа, нормализованные PNG-байты логотипа и WOFF2-байты
  пользовательского шрифта хранятся в singleton-строке `project_branding`;
  `logo_data` и `custom_font_data` загружаются отдельно от административных и
  публичных метаданных.

## Команды

```bash
docker compose exec backend alembic current
docker compose exec backend alembic history | head
docker compose exec -T postgres sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Downgrade выполняется только при остановленных писателях и проверенном backup
по [runbook отката](deployment.md#откат), пока доступен новый код.

`POSTGRES_MAX_CONNECTIONS` применяется PostgreSQL только при старте сервера.
Его изменение — отдельное согласованное окно после остановки писателей и backup.
После изменения пересоздайте только PostgreSQL и проверьте значение:

```bash
docker compose up -d --no-deps --force-recreate postgres
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SHOW max_connections"'
```

Параметры памяти и WAL (`POSTGRES_SHARED_BUFFERS`,
`POSTGRES_EFFECTIVE_CACHE_SIZE`, `POSTGRES_WORK_MEM`,
`POSTGRES_MAINTENANCE_WORK_MEM`, `POSTGRES_WAL_COMPRESSION`,
`POSTGRES_MAX_WAL_SIZE`, `POSTGRES_CHECKPOINT_TIMEOUT_SECONDS`) применяются
той же пересборкой контейнера `postgres` и проверяются через `pg_settings`
([справочник](configuration-reference.md#postgresql)).

Активные транзакции и ожидания блокировок:

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT pid, state, wait_event_type, wait_event,
       now() - xact_start AS xact_age,
       now() - query_start AS query_age,
       left(query, 240) AS query
FROM pg_stat_activity
WHERE datname = current_database()
ORDER BY xact_start NULLS LAST, query_start NULLS LAST;
SQL
```

Особенно важны `idle in transaction`, транзакции старше 30 секунд и ожидание
`Lock`.

## Применение при запуске

Контейнер `backend` (`scripts/start.sh`) выполняет по порядку:

1. `python -m scripts.preflight` — проверка шести `APP_ENCRYPTION_KEY_*`,
   пароля PostgreSQL из `DATABASE_URL`, `INTERNAL_API_KEY`, `JWT_SECRET`,
   `ALLOWED_ORIGINS`, отсутствия placeholders `<NAME>` в остальных переменных и
   конфигурации ботов. При ошибке процесс
   завершается с `CONFIGURATION ERROR`, и миграции не выполняются.
2. Загрузка диапазонов Cloudflare при `CLOUDFLARE_PROXY_ENABLED=true`.
3. `alembic upgrade head`.
4. Запуск Uvicorn.

Сервис `scheduler` выполняет только preflight и миграции не применяет.
Откат релиза миграции не отменяет: схему откатывают отдельной командой до
`git checkout` старого tag ([релизы](releases.md#правила-отката)).

## Правила миграций

- Только Alembic; ручные изменения схемы запрещены.
- Миграции additive и совместимы с предыдущим релизом, который
  разворачивается через `git checkout <tag>` поверх той же базы. Используется
  последовательность expand/backfill/contract:
  1. добавить новые таблицы и колонки (новые поля nullable или с безопасным
     значением по умолчанию);
  2. импортировать и проверить данные;
  3. переключить чтение на БД;
  4. удалить legacy ENV fallback отдельным этапом.
- Каждый downgrade описывает, какие данные он удаляет. Необратимые изменения
  данных (`066`) и потеря данных при downgrade требуют проверенного бэкапа
  перед production-обновлением.
- Деструктивный сброс production volume запрещён.
- `backend/tests/test_migration_chain.py` проверяет схему, построенную
  миграциями ([тестирование](testing.md)).

## Текущая head

`103_prisma_branding.py`. Миграции `001`–`103` лежат в
`backend/alembic/versions/`.

## Замечания по миграциям

Особенности отдельных миграций, изменения данных и последствия downgrade —
в [справочнике миграций](database-migrations.md).
