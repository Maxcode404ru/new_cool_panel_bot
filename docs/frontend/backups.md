# Резервное копирование

Административная панель архивов базы данных и логов, S3-назначений,
Telegram-доставки и выбора хранилища PITR. Устройство backend, расписание,
шифрование и восстановление описаны в
`docs/backend/backup-and-pitr.md`.

## Рабочая область

`/admin/tools/backup` открывает раздел с боковым меню:

| Раздел | Содержимое |
|---|---|
| «Хранилище» | локальные и S3-архивы, скачивание, удаление, ручное задание и его доставки |
| «Интеграции» | несколько S3-назначений, проверка чтения, Telegram chat/topic и хранилище PITR |
| «Настройки» | локальное хранение, время БД в UTC, сжатие, уведомления и пароль архива |

По умолчанию открыт «Хранилище». Переключение локальное: адрес получает
`?section=storage|integration|settings` через History API, страница не
перезагружается. Старый адрес `/admin/tools/s3-storage` перенаправляет в
`?section=integration`; прежняя отдельная страница S3 удалена, чтобы не
дублировать управление назначениями. GET/PATCH старых
`/api/cabinet/admin/settings/s3` frontend больше не проксирует.

## Хранилище

Список читается из `GET /api/admin/backups/files`: без `storage_id` — локальные
архивы, с идентификатором — выбранное S3-назначение. Пагинация курсорная:
`next_cursor` — непрозрачное значение backend. Пустые страницы с непустым
курсором автоматически пропускаются; переход назад хранит предыдущие курсоры в
памяти панели. Скачивание и удаление передают тот же `storage_id`, поэтому
действие затрагивает только выбранное место.

Строка показывает тип (`recovery` — база данных, `logs` — логи), имя файла,
размер и время. Удаление подтверждается через `ConfirmModal` и необратимо.
Ссылка скачивания ведёт на same-origin
`/api/cabinet/admin/backups/files/{filename}?storage_id=...`; ответ backend
потоково передаётся с `Content-Disposition: attachment`, `Cache-Control:
no-store` и `X-Content-Type-Options: nosniff`.

Ручная копия создаётся `POST /api/admin/backups/jobs`; без пароля архива backend
отвечает `409 backup_password_required`, поэтому кнопка disabled, пока
`password_configured=false`. После `202` панель опрашивает `GET /jobs/{id}`
каждые 3 секунды и обновляет общий список. Активные задания также обновляются
раз в 5 секунд. Показаны до 100 последних заданий.

`status`: `queued`, `running`, `completed`, `failed`. `completed` означает, что
локальный архив создан, но не гарантирует успех S3/Telegram. Панель показывает
`delivery_results.s3` по именам назначений, `telegram` с ключом `chat` или
`owner`, а также `external_blocked=backup_password_required`. Ошибки
`backup_failed`, `interrupted`, `backup_staging_unavailable` и неизвестные
коды показываются безопасным локализованным текстом. Плановое неудачное
задание повторяется backend через 15 минут.

## Интеграции

S3-назначений может быть несколько. Каждое содержит `name`, необязательный
`endpoint`, `bucket`, `prefix`, `region`, `enabled` и собственный
`retention_days`; `0` — бессрочное хранение. Автоочистка S3 ограничена
управляемым префиксом этой установки. Отключённое назначение остаётся в списке
«Хранилище» и доступно для чтения.

`access_key` и `secret_key` — write-only. GET возвращает только
`access_configured` и `secret_configured`; пустые поля не отправляются, явная
очистка передаёт пустую строку. Повторяющееся название отклоняется
`409 backup_storage_name_exists`, совпадающие endpoint/bucket/prefix —
`409 backup_storage_location_exists`.

`POST /storages/{id}/test` выполняет list-запрос и подтверждает только чтение;
успех не доказывает запись, перезапись или удаление. Ошибка соединения
показывается как `backup_storage_connection_failed`.

Telegram-доставка использует технического бота. `telegram_target` принимает
числовой `chat_id` или `chat_id:topic_id`; пустое значение означает fallback на
`OWNER_ID`. Файл отправляется только при включённом `telegram_send_file`;
уведомление — при `telegram_notify`. Переключатели находятся в «Настройках»,
адрес доставки — в «Интеграциях».

Выбор PITR хранится в `pitr_storage_id`. Пока `PITR_ENABLED=true`, backend
запрещает смену выбранного назначения и его endpoint/bucket/region/ключей
ответом `409 pitr_switch_requires_operator`, а удаление выбранного — `409
pitr_storage_in_use`. Панель показывает инструкцию оператора: проверить
восстановимость, сохранить `PITR_CIPHER_PASS`, отключить PITR, перезапустить
PostgreSQL, затем выбрать новое хранилище и снова включить PITR. UI не
утверждает, что переключение уже произошло.

## Настройки

Поля политики: `database_time` (`HH:MM`, UTC, по умолчанию `04:00`),
`local_retention_days` (`0..36500`, `0` — бессрочно, по умолчанию `3`),
`compression_level` (`0..9`, по умолчанию `6`), `telegram_notify`,
`telegram_send_file` и write-only `password`. Архив логов создаётся ежедневно в
`00:00 UTC`; это расписание не настраивается.

Пароль генерируется в браузере через Web Crypto из 32 случайных байт
(64 hex-символа), показывается один раз с копированием и отправляется только
кнопкой «Сохранить». Пустая строка очищает пароль; отсутствие поля сохраняет
текущий. Пользователю явно показываются ограничения:

- без пароля архив базы данных не создаётся, файлы архивов логов остаются
  локальными и не отправляются в S3/Telegram, но Telegram может получить
  текстовое уведомление;
- существующие архивы не перешифровываются при смене пароля, поэтому прежние
  пароли нужно сохранять;
- оригинальный `.env` не входит в архив и должен храниться отдельно; без него
  сохранённые в БД секреты могут быть недоступны при восстановлении.

## API-прокси

Все маршруты требуют `admin` и передают backend `/api/admin/backups/**`:

| Frontend | Назначение |
|---|---|
| `GET/PATCH /api/cabinet/admin/backups/settings` | политика, Telegram target, PITR target и пароль |
| `GET/POST /api/cabinet/admin/backups/storages` | список и создание S3 |
| `PATCH/DELETE /api/cabinet/admin/backups/storages/{id}` | изменение и удаление |
| `POST /api/cabinet/admin/backups/storages/{id}/test` | проверка чтения |
| `GET/POST /api/cabinet/admin/backups/jobs` | список и ручной запуск |
| `GET /api/cabinet/admin/backups/jobs/{id}` | опрос задания |
| `GET /api/cabinet/admin/backups/files` | локальные/S3-файлы и курсор |
| `GET/DELETE /api/cabinet/admin/backups/files/{filename}` | скачивание и удаление |

Ответы с ошибкой используют стабильный `error`: известные коды backend, поля
`invalid_backup_time`, `invalid_backup_retention`, `invalid_backup_compression`,
`invalid_telegram_target`, `invalid_storage_*`, `invalid_s3_url/prefix`, а также
`validation_error`, `not_found_error`, `conflict_error`, `unavailable_error`,
`request_failed`. Произвольный `detail` backend в браузер не передаётся.
Тело PATCH фильтруется по разрешённым полям; имя файла проверяется до запроса.

## Совместимость и проверка

Раздел реализован против backend `00595bc3d0e1397aee6b4fdfec4d89d740fb22fe`
(миграция `114`, DEV schema `114`). На старом backend без `/admin/backups`
панель показывает недоступное состояние и не подменяет ответы.

Автоматические проверки: `admin-backups.test.ts` (разделы, время, диапазоны,
Web Crypto, курсоры, download path, сохранение поздних черновиков),
`admin-backup-errors.test.ts` (allowlist ошибок и field mapping) и
`admin-backup-routes.test.ts` (admin-сессия, allowlist полей и query,
валидация id/файла, стриминг и фильтрация ошибок proxy). Ручные сценарии — в
[проверке админ-панели](manual-testing/admin.md#проверка-резервного-копирования).
Реальные S3-credentials, Telegram chat/topic, PITR-переключение и полное
восстановление требуют отдельного операторского окружения; без них live
acceptance остаётся незавершённым.
