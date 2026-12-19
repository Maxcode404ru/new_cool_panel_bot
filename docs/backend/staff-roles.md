# Сотрудники и права доступа

Роли сотрудников админ-панели, права по категориям разделов, ограничения
рекламных кампаний и порядок сопровождения прав при добавлении новых функций.
Доступ владельца определяется `OWNER_ID` и всегда полный (`permissions: ["*"]`).

## Оглавление

- [Модель доступа](#модель-доступа)
- [Роли и горячие пресеты](#роли-и-горячие-пресеты)
- [Каталог прав](#каталог-прав)
- [Административные endpoints](#административные-endpoints)
- [Ограничение кампаний партнёра](#ограничение-кампаний-партнёра)
- [Сессии и немедленное применение](#сессии-и-немедленное-применение)
- [Сопровождение прав](#сопровождение-прав)

## Модель доступа

- Владелец (`OWNER_ID`) существует вне таблицы сотрудников, имеет полный
  доступ и не может быть изменён или удалён через API сотрудников.
- Сотрудник — запись `admin_employees` (`user_id` PK/FK на `users`,
  `role`, nullable `permissions`, nullable `campaign_ids`, timestamps;
  миграция `126`). Пользователь должен существовать в `users`.
- `role` — один из пресетов `admin`, `analyst`, `developer`, `support`,
  `partner`. Если `permissions` равно `NULL`, действуют права пресета
  (обновление пресета в коде автоматически действует на таких сотрудников).
  Явный список `permissions` — пользовательское переопределение; оно
  проверяется по каталогу известных ключей.
- Каждый сотрудник дополнительно получает базовое право `admin` (доступ в
  панель). Проверка прав на backend всегда идёт по текущей строке сотрудника в
  БД, а не по списку permissions в JWT.
- Сотрудник без права владельца не может удалить, забанить или разбанить
  другого сотрудника ни через одиночный endpoint, ни через массовые действия
  (`BulkActionJob.actor_user_id`), ни через anti-sharing алерт, ни через
  внутренние bot-endpoints `/api/users/{telegram_id}/ban|unban`; владелец
  защищён от бана/удаления всегда. Системный обход защиты используется только
  при автоматическом снятии истёкшего временного бана (`refresh_ban_state`).
  Забаненный сотрудник получает `403 user_banned` даже по ранее выданному JWT.
  Изменение роли/удаление сотрудника и снятие бана владельцем действуют со
  следующего запроса.
- Удаление пользователя каскадно удаляет сотрудника.

## Роли и горячие пресеты

| Ключ | Название | Основные права |
|---|---|---|
| `admin` | Администратор | Все права, кроме `admin.employees.manage`: нельзя добавлять/удалять сотрудников и менять им права; список сотрудников виден |
| `analyst` | Аналитик | Все `view`-права категорий (`admin.analytics`, `admin.database`, `admin.database.security`, `admin.database.bulk`, `admin.commerce`, `admin.marketing`, `admin.marketing.campaigns`, `admin.content`, `admin.support`, `admin.administration`, `admin.employees`, `admin.backups`, `admin.migrations`, `admin.payments`) без каких-либо manage/reply/close/run/download/delete прав |
| `developer` | Разработчик | `admin.administration` + `admin.administration.manage` (без `admin.administration.branding.manage`), `admin.backups` + `admin.backups.run` (без download/delete/manage), `admin.commerce` + manage планов/локаций/способов оплаты/платёжных настроек (без `admin.commerce.payment_providers.manage`), просмотр `admin.employees` |
| `support` | Поддержка | `admin.support`, `admin.support.reply`, `admin.support.close`; `admin.database` только на чтение профилей/устройств/баланса/подписок (без manage/delete/balance/security/bulk) |
| `partner` | Партнёр | Только `admin.marketing.campaigns` (просмотр) с опциональным ограничением `campaign_ids`; изменение/удаление/создание кампаний запрещено |

Пресет `partner` может иметь `campaign_ids: null` (все кампании), список ID
(только эти кампании) или `[]` (ни одной). Для остальных ролей непустое
ограничение отклоняется с `422 campaign_scope_not_applicable`.

## Каталог прав

Полный упорядоченный список — `PERMISSION_ORDER` в
`services/backend/app/services/admin_permissions.py`; API
`GET /api/admin/employees/roles` отдаёт его и пресеты для динамического
построения интерфейса.

- `admin` — базовый доступ в админ-панель.
- Аналитика: `admin.analytics`.
- База данных: `admin.database` (чтение пользователей/профилей),
  `admin.database.manage` (бан, привилегии, кампания, реферальные настройки,
  подписка, лимиты, сброс устройств), `admin.database.balance`
  (корректировка баланса), `admin.database.delete` (удаление профиля),
  `admin.database.security` / `.manage` (антишеринг),
  `admin.database.bulk` / `.manage` (массовые действия).
- Коммерция: `admin.commerce` (просмотр), manage-права
  `admin.commerce.plans.manage`, `admin.commerce.locations.manage`,
  `admin.commerce.payment_methods.manage`,
  `admin.commerce.payment_settings.manage`,
  `admin.commerce.payment_providers.manage`.
- Маркетинг: `admin.marketing` (промокоды, промопредложения, привилегии,
  партнёрская программа — просмотр), `admin.marketing.promos.manage`,
  `admin.marketing.privileges.manage`, `admin.marketing.referral.manage`,
  `admin.marketing.campaigns` (просмотр кампаний),
  `admin.marketing.campaigns.manage`.
- Контент: `admin.content`, `admin.content.manage`.
- Поддержка: `admin.support`, `admin.support.reply`, `admin.support.close`.
- Администрирование: `admin.administration` (просмотр общих настроек,
  провайдеров входа, Remnawave, узлов, здоровья),
  `admin.administration.manage` (изменение настроек, провайдеров входа,
  Remnawave, узлов и ручная синхронизация),
  `admin.administration.branding.manage` (брендинг, логотип, шрифт).
- Сотрудники: `admin.employees` (список и каталог ролей),
  `admin.employees.manage` (создание/изменение/удаление).
- Резервное копирование: `admin.backups` (просмотр настроек/хранилищ/заданий/
  списка файлов), `admin.backups.run` (ручной бэкап), `admin.backups.manage`
  (настройки, хранилища, тест подключения), `admin.backups.download`,
  `admin.backups.delete`.
- Миграция Bedolaga: `admin.migrations`, `admin.migrations.manage`.
- Платежи и сверка: `admin.payments`, `admin.payments.manage`.

## Административные endpoints

Все маршруты требуют Bearer JWT; для сотрудника проверяется базовая
доступность и конкретное право по таблице `ADMIN_ROUTE_RULES` в
`services/backend/app/services/admin_permissions.py`. Неизвестный (не размеченный)
маршрут `/api/admin/*` закрыт для сотрудников fail-closed и пишет ERROR в лог;
владелец с `*` сохраняет полный доступ.

- `GET /api/admin/employees` — владелец и список сотрудников; поля
  `user_id`, `telegram_id`, `username`, `first_name`, `last_name`, `role`,
  `permissions`, `campaign_ids`, `is_owner`, `created_at`, `updated_at`.
- `GET /api/admin/employees/roles` — `{roles: [{key, permissions,
  campaign_scoped}], permissions: [...]}`.
- `POST /api/admin/employees` — `{user_id | telegram_id, role,
  permissions?, campaign_ids?}`; ровно один идентификатор пользователя.
- `PATCH /api/admin/employees/{user_id}` — частично `role`, `permissions`
  (`null` возвращает пресет), `campaign_ids`; смена роли без `permissions`
  сбрасывает переопределение на новый пресет.
- `DELETE /api/admin/employees/{user_id}` — `{"ok": true}`.

Ошибки: `403 admin_permission_required`, `403 campaign_access_denied`,
`403 owner_access_immutable`, `404 employee_not_found`,
`404 employee_user_not_found`, `409 employee_already_exists`,
`422 invalid_admin_permission`, `422 campaign_scope_not_applicable`,
`422 campaign_scope_invalid`, `422 invalid_admin_role`. Коды добавлены в
[справочник ошибок](error-codes.md).

## Ограничение кампаний партнёра

`GET /api/admin/campaigns` возвращает только разрешённые партнёру кампании.
`GET /api/admin/campaigns/{id}`, `/statistics`, `/users` для чужой кампании
отвечают `403 campaign_access_denied`; изменение/удаление/создание требуют
`admin.marketing.campaigns.manage` (у партнёра отсутствует). При удалении
кампании устаревшие ID в ограничениях игнорируются при выдаче списка, а при
следующем сохранении сотрудника проверяются на существование.

## Сессии и немедленное применение

При входе (Telegram OIDC, Mini App, внешний OIDC, код входа) backend
записывает в JWT `is_admin: true` для владельца и сотрудника и массив
`permissions`: владелец получает `["*"]`, сотрудник — `admin` и действующие
права пресета/переопределения. Изменение прав или удаление сотрудника
применяется со следующего же HTTP-запроса, поскольку `require_admin`
перечитывает `admin_employees`; старый JWT не даёт сохранить доступ.
Frontend должен различать `403 admin_permission_required` /
`campaign_access_denied` (нет прав на раздел/действие) и обычные ошибки
авторизации, не очищая сессию.

## Сопровождение прав

При добавлении нового раздела, endpoint или функции админ-панели:

1. Добавьте право в `PERMISSION_ORDER` и при необходимости в пресеты
   `ROLE_PRESETS` в `services/backend/app/services/admin_permissions.py`.
2. Добавьте/обновите правило `(метод, путь) → право` в `ADMIN_ROUTE_RULES`;
   маршрут без правила закрыт для сотрудников fail-closed. Порядок правил
   важен: частные пути (например `/balance/adjust`, `/files/{name}`) идут
   раньше общих.
3. Обновите тесты `services/backend/tests/test_admin_employees.py`, включая
   `test_every_admin_route_is_mapped_fail_closed`, и проверки матрицы ролей.
4. Обновите эту таблицу прав, `docs/api.md`, `docs/backend/design-system/http-api.md`,
   `route_contract.json` и контракт `FRONTEND_SYNC.md` (какие элементы UI
   показывать/скрывать по новым ключам).
5. Если меняется смысл существующего права или добавляется новая категория,
   проверьте миграцию/совместимость существующих записей `admin_employees`
   (явные `permissions` не получают новое право автоматически; сотрудники с
   `permissions: NULL` получают обновлённый пресет).
