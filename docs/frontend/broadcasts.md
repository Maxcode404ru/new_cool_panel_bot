# Рассылки и новости

Создание, редактирование и удаление рассылок в админ-панели
(`/admin/content/news`) и их отображение в ленте новостей. Визуальные правила —
в [админ-панели](design-system/admin-panel.md) и
[разделах кабинета](design-system/cabinet.md#информация); жизненный цикл на
стороне backend — в `docs/backend/broadcasts.md`.

## Маршруты

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET /api/cabinet/admin/broadcasts` | `GET /api/admin/broadcasts` | Список для опроса прогресса Telegram |
| `POST /api/cabinet/admin/broadcasts` | `POST /api/admin/broadcasts` | Создание (`201`) |
| `PATCH /api/cabinet/admin/broadcasts/{id}` | `PATCH /api/admin/broadcasts/{broadcast_id}` | Частичное изменение, `200 BroadcastOut` |
| `DELETE /api/cabinet/admin/broadcasts/{id}` | `DELETE /api/admin/broadcasts/{broadcast_id}` | Удаление, `204` |
| `POST /api/cabinet/admin/broadcasts/media` | `POST /api/admin/broadcasts/media` | Загрузка файла, `media_asset_id` |
| `POST /api/cabinet/admin/broadcasts/preview-recipients` | `POST /api/admin/broadcasts/preview-recipients` | Число получателей аудитории |

Все маршруты требуют `requireAdminSession()`. `PATCH` пропускает в backend
только поля `body_markdown`, `media_asset_id`, `target_category`,
`target_ref_id`, `silent`, `scheduled_at`; нечисловой или неположительный
`{id}` отклоняется `400 invalid_id` до запроса к backend.

## Создание

Форма на `/admin/content/news` разделена на две колонки. Слева — текст
сообщения с счётчиком символов и живым предпросмотром, а также загрузка
изображения или видео с превью, заменой и удалением. Справа — аудитория с
проверкой числа получателей и параметры отправки: тихая рассылка, режим
«Сразу» или «Запланировать» и дата по UTC+3. В режиме «Запланировать» без
даты отправка недоступна. После успешного создания форма очищается и
возвращается в режим немедленной отправки.

## Редактирование

Правила статусов и формирование изменений — `src/lib/broadcast-edit.ts`.
Окно редактирования отправляет только изменённые поля.

| Статус | Доступно в окне |
|---|---|
| `draft`, `scheduled` | Текст, файл (добавить, заменить, убрать), аудитория, «без звука», время отправки |
| `sent`, `failed` | Текст; файл — только замена, если он был; поле файла скрыто у рассылки без файла |
| `sending`, удаляемая (`deleted_at` не `null`) | Кнопки «Изменить» и «Удалить» скрыты |

- Время вводится по UTC+3 и передаётся в UTC ISO 8601; пустое поле времени
  не меняет сохранённое значение.
- Смена аудитории на категорию без ссылки передаёт `target_ref_id: null`.
- Превью текущего файла есть только у `sent` (same-origin
  `/api/information/media/{id}`, доступный после входа); для остальных
  статусов показывается подпись о прикреплённом файле.

## Удаление

Удаление подтверждается через `ConfirmModal`. Текст для `sent`/`failed`
предупреждает: сообщения Telegram младше 48 часов удаляются, у более старых
текст заменяется на «🗑 Новость удалена».

- `draft`/`scheduled` после `204` сразу убираются из списка.
- `sent`/`failed` получают локальный `deleted_at`, бейдж «Удаляется из
  Telegram» и остаются в списке, пока backend их возвращает.

## Прогресс Telegram

Пока в списке есть рассылка с `deleted_at` или `telegram_pending_count > 0`,
панель каждые 5 секунд запрашивает `GET /api/cabinet/admin/broadcasts` и
заменяет список. Строка показывает число оставшихся сообщений; удалённая
рассылка исчезает, когда backend перестаёт её возвращать.

## Лента новостей

- `fetchNews` и `fetchNewsItem` кэшируются на 60 секунд с тегом
  `information-news` (`NEWS_CACHE_TAG`). Успешные `PATCH` и `DELETE`
  вызывают `revalidateTag(NEWS_CACHE_TAG, { expire: 0 })`, поэтому
  `/info`, `/faq`-страницы кабинета и `/news` (только после входа) показывают
  новый текст или отсутствие новости при следующем запросе. Публичный
  `/information` больше не показывает новости и ведёт только к документам.
- Пользовательская лента не показывает факт правки: `edited_at` выводится
  только в админ-панели строкой «Изменена».

## Ошибки

Route handlers передают браузеру только известные коды backend
(`broadcastErrorBody`), для `broadcast_body_too_long` — также `max_length`;
остальные ответы заменяются на `create_failed`, `update_failed` или
`delete_failed` с исходным статусом. Тексты ошибок — ключи
`admin_broadcasts.errors.*` в `src/locales/*.json`.

## Совместимость

Редактирование и удаление требуют backend `v1.17.0` (миграция `087`). Признак
поддержки — поле `telegram_pending_count` в `BroadcastOut`: без него действия
скрыты, создание и список работают как прежде, а строка «Изменена» не
выводится.
