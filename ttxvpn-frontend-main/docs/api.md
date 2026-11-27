# API

Браузер вызывает same-origin маршруты frontend. Каждый authenticated proxy
проверяет `ttx_session`, а затем вызывает backend с Bearer-токеном. Backend
использует prefix `/api`; frontend
`src/lib/api/backend-url.ts` не добавляет `/api/v1`.

## Оглавление

- [Иконки тарифов](#иконки-тарифов)
- [Сброс трафика](#сброс-трафика)
- [Профильный аватар](#профильный-аватар)
- [Публичный брендинг](#публичный-брендинг)
- [Брендовый QR](#брендовый-qr)
- [Номера ошибок backend](#номера-ошибок-backend)
- [Категории локаций в тарифах](#категории-локаций-в-тарифах)
- [Передача ссылок в native-клиент](#передача-ссылок-в-native-клиент)
- [Cloudflare Turnstile](#cloudflare-turnstile)
- [Привязка профилей](#привязка-профилей)
- [Ограничение частоты запросов](#ограничение-частоты-запросов)
- [Существующие группы маршрутов](#существующие-группы-маршрутов)
- [API администрирования](api/administration.md)
- [API тарифов и платежей](api/payments.md)
- [Изображения сообщений поддержки](api-support-images.md)
- [Готовность и безопасные публичные чтения](api-health.md)

## Иконки тарифов

Поле ссылки доступно при создании и редактировании тарифа, включая первый
тариф в пустом каталоге. Поддерживаются публичные HTTPS-ссылки на PNG, JPEG,
WebP и GIF до 2 МБ. Backend проверяет адрес и изображение, сохраняет статическую
PNG-копию в базе данных и обновляет её каждые шесть часов. При недоступности
источника остаётся последняя рабочая копия. SVG не поддерживается.

`POST/PATCH /api/admin/plans` принимают `icon_source_url` (HTTPS или `null`),
а admin-ответы возвращают источник и `icon_revision`. `GET /api/plans`
возвращает `icon_revision`; `GET /api/me/subscription` —
`current_plan_icon_revision`. Авторизованный frontend-маршрут
`GET /api/cabinet/plans/{id}/icon` передаёт байты с backend
`GET /api/plans/{id}/icon` и не перенаправляет браузер к исходной ссылке.
Иконка показывается перед названием; ведущий эмодзи в отображаемом названии
заменяется иконкой. Исходное название в данных тарифа не изменяется.

Frontend не отправляет неизменённый `icon_source_url` при редактировании
остальных настроек тарифа: сохранение не зависит от доступности источника.
Изменение ссылки запускает загрузку новой копии; `null` удаляет иконку.
Запрос с новой ссылкой использует 60-секундный предел ожидания ответа,
чтобы backend успел выполнить ограниченную по времени загрузку изображения.
При ошибке загрузки backend возвращает 422 и сохраняет прежние данные; proxy
передаёт её как `{"error": "icon_unavailable"}`, и форма показывает отдельное
сообщение о недоступной ссылке.

Создание и переименование тарифа проверяют уникальность ключа, образуемого из
`name_en`/`name_ru`. Занятое название backend возвращает как
`409 duplicate_plan_name`, отсутствие пригодного названия — как
`422 invalid_plan_name`; proxy передаёт эти ответы в форму как
`{"error":"duplicate_plan_name"}` и `{"error":"invalid_plan_name"}`, и форма
показывает отдельные локализованные сообщения. Остальные ошибки сохранения
остаются `create_failed`/`update_failed`.

Маршрут выдачи картинки сохраняет статусы авторизации, ограничения запросов
и Turnstile challenge; посторонние типы содержимого не передаются браузеру.
Успешный ответ на адрес с `?v=<icon_revision>` браузер хранит год
(`private, max-age=31536000, immutable`): новая картинка получает новую
ревизию и, значит, новый адрес. Ошибки и запросы без ревизии не кэшируются.
Требуется backend `v1.6.0`.

Форма ошибок зависит от маршрута. Proxy изображений возвращают HTTP status
с пустым телом; Turnstile challenge сохраняет JSON. Административные
интеграционные proxy и отдельные маршруты создания hosted-счетов фильтруют
`detail` по списку известных кодов. Единой фильтрации для всех proxy нет:
например, `purchase/topup-shortfall` передаёт backend `detail` без такого
списка. При разборе ошибок нужно учитывать конкретный обработчик.

## Сброс трафика

`GET /api/me` и `GET /api/me/subscription` возвращают необязательные nullable
`traffic_reset_mode` (`global_monthly` | `billing_cycle_monthly`) и
`traffic_reset_at` (UTC ISO-8601). Режим `null` означает, что у тарифа нет
планового сброса: кабинет скрывает строку даты и не показывает ошибку.
Для `billing_cycle_monthly` дата привязана к первому успешному оформлению
тарифа; в коротком месяце используется последний день месяца (31 января →
28/29 февраля). Продление активной подписки сохраняет дату, смена тарифа и
продление после истечения начинают её заново.

Frontend проверяет режим и разбирает `traffic_reset_at`; некорректное или
отсутствующее значение скрывает строку. Отображается локализованная плановая
дата следующего сброса рядом с расходом трафика на главной и на странице
подписки. Это не подтверждение того, что сброс уже выполнен: фактическое время
может сдвинуться на ближайший запуск планировщика backend. Поля аддитивные,
поэтому старый backend продолжает работать без строки сброса. Для этой даты
нужен backend `v2.4.0` или новее; см.
[матрицу совместимости](backend-compatibility.md).

## Профильный аватар

`GET /api/me` возвращает необязательное nullable `photo_url` — аватар
Telegram-профиля пользователя (адрес вида `https://t.me/i/userpic/...`).
Backend хранит его в `users.photo_url` начиная со схемы `098` и обновляет при
успешном входе через Telegram OIDC или MiniApp; без Telegram-идентичности или
фотографии поле равно `null`. С более старым backend аддитивное поле
отсутствует, и это не ошибка. Кабинет рендерит фото только для `https`-ссылок
(`profileAvatarUrl`): отсутствующее, пустое или незагрузившееся изображение
откатывается к первой букве имени (`profileAvatarInitial`: имя → `@username` →
email → отображаемое имя → `?`). Ссылка `t.me` отвечает `302` на
`https://cdnN.telesco.pe/...`, поэтому CSP `img-src` разрешает оба хоста —
`https://t.me` и `https://*.telesco.pe`. Аватар декоративен и виден только
самому пользователю.

## Публичный брендинг

`GET /api/branding` проксируется server-side в backend `GET /api/branding` и
содержит `name`, `logo_url`, `logo_revision`, `public_origin`, а также
аддитивные `theme`, `background`, `accent_color`, `accent_mid_color`,
`accent_bright_color`, `font`, `custom_font_revision`, `custom_font_url`.
Frontend независимо валидирует каждое поле: неизвестная тема или фон,
некорректный цвет и неизвестный шрифт заменяются значениями по умолчанию
(`auto`, `off`, `#7f1d1d`/`#670000`/`#dc2626`, `geist-sans`). Ссылки
`logo_url` и `custom_font_url` принимаются только как same-origin пути с
совпадающей положительной ревизией; исходные URL не попадают в браузер.

Пока backend не вернул полный набор полей оформления, публичные страницы
работают со значениями по умолчанию, а legacy-значение `TWENTUR VPN`
показывается как `Prisma VPN`. Прежнее имя `VPN PROJECT` тоже заменяется. Логотипа по умолчанию нет: `BrandMark`
показывает первую букву названия, а `GET /api/branding/favicon` отдаёт ту же
монограмму как SVG.

## Брендовый QR

Публичный `GET /api/branding/qr?data=<urlencoded text>` не требует сессии и
передаёт PNG из backend `GET /api/branding/qr`. Backend рисует скруглённые
модули и логотип проекта; `data` обязателен и ограничен 2048 символами.
Успешный ответ имеет `Cache-Control: no-store` и
`X-Content-Type-Options: nosniff`. Frontend proxy отклоняет пустое значение и
превышение лимита как `400 invalid_qr_data`, неподходящий тип содержимого —
как `502 invalid_branded_qr_response`, а недоступность backend сохраняет
исходный статус ошибки.

`QrModal` запрашивает этот маршрут для QR-кода ссылки подписки и показывает
полученный PNG без наложения второго логотипа и без перекрашивания. Локальная
генерация `qrcode` остаётся только запасным вариантом при сетевой или
серверной ошибке, а также при неверном типе ответа. Платёжные QR-коды,
которые backend возвращает в данных платежа, не изменяются.

## Номера ошибок backend

Совместимый backend добавляет в ошибочные ответы заголовок `X-Error-Number` формата
`E####`; HTTP-статус и JSON-тело при этом не меняются. Frontend сохраняет
номер вместе с разобранным `detail` в `BackendError.errorNumber`. Proxy, которые
переупаковывают ошибку через `apiErrorResponse`, возвращают заголовок
браузеру; формы оплаты, поддержки, промокода, quote и действий антишеринга
дополнительно передают поле `error_number` в JSON. UI добавляет номер в скобках
к существующему локализованному сообщению, например `Не удалось создать
обращение. Попробуйте позже (E4001)`.

Номер помогает сопоставить сообщение со справочником backend
`docs/error-codes.md`. Отсутствующий, пустой или некорректный заголовок
игнорируется, поэтому старый backend и прежняя локализованная обработка ошибок
продолжают работать. Для заголовка требуется backend `v2.4.0` или новее; см.
матрицу совместимости. Остальные proxy сохраняют прежнюю форму ответа и
статус; если они не разбирают `detail`, номер не добавляется в тело.

## Категории локаций в тарифах

Backend возвращает из `GET /api/plans` поле `location_categories`.
Административные `GET /api/admin/plans` и `GET /api/admin/plans/{plan_id}`
возвращают те же категории с `icon_source_url` каждой локации.
`POST /api/admin/plans` принимает категории, а `PATCH /api/admin/plans/{plan_id}`
принимает их частично: пропущенное поле сохраняется, а
`location_categories: []` очищает категории.

Server-side POST добавляет `white_lists_enabled: false` для совместимости
создания тарифа с backend `v1.17.1`; backend `v2.0.0` игнорирует параметр.
В браузерной форме и типах его нет. PATCH не добавляет этот параметр и не
изменяет прежнее значение. Порядок перехода — в
[совместимости](backend-compatibility.md#минимальные-версии-frontend).

Категории и локации сохраняют заданный порядок. Публичный ответ содержит `id`,
`name` и `icon_revision`, без адреса источника изображения. Frontend получает
флаг через `GET /api/cabinet/plans/{plan_id}/locations/{location_id}/icon`;
маршрут проверяет сессию и тип содержимого, затем передаёт байты backend.
Административные create/update proxy преобразуют
`422 invalid_plan_location_icon` в `{"error":"icon_unavailable"}`; форма
показывает существующую локализованную ошибку загрузки иконки. Для схемы
backend требуется миграция `081`.

## Передача ссылок в native-клиент

`GET /subscription/open#url=<encoded-native-link>` — публичная промежуточная
страница для кнопок добавления подписки в Telegram Mini App. Целевая ссылка
хранится во fragment и не отправляется на сервер. Страница разрешает только
native-схемы, отклоняет `javascript:`, `data:`, `file:` и другие небезопасные
протоколы, затем выполняет переход к установленному клиенту. Обычный браузер
открывает native-ссылку напрямую из инструкции подключения.

## Cloudflare Turnstile

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET/PATCH /api/cabinet/admin/settings/turnstile` | `GET/PATCH /api/admin/settings/turnstile` | Настройка режима, области, MiniApp, cooldown и write-only ключей |
| `GET /api/security/turnstile/config` | `GET /api/security/turnstile/config` | Публичная конфигурация без Secret Key |
| `POST /api/security/turnstile/challenge` | `POST /api/security/turnstile/challenge` | Подписанный challenge для текущего IP и пользователя |
| `POST /api/security/turnstile/verify` | `POST /api/security/turnstile/verify` | Server-side проверка widget token и установка clearance |

Браузер обращается только к frontend proxy. UI-контекст передаётся backend
через `X-Twentur-UI-Context`, а clearance — через server-side
`X-Twentur-Turnstile-Clearance` из HttpOnly-cookie. Browser values этих
заголовков удаляются на границе frontend.

## Привязка профилей

Для привязки используется авторизованный режим `mode=link`:

- `GET /api/auth/login?mode=link` → callback `/auth/telegram/callback`;
- `GET /api/auth/{provider}/login?mode=link` → callback `/auth/{provider}/callback`
  для `google`, `yandex`, `discord` или `github`.

Если профиль уже принадлежит другому пользователю, callback возвращает пользователя
в профиль с локализованным сообщением и кнопкой `/support` для кода
`<provider>_profile_exists_support_required`. Для этих кодов окно слияния не
показывается. Успешный ответ `{"result":"linked"}` обновляет серверное состояние
профиля и список интеграций.

## Ограничение частоты запросов

Backend отвечает `429 {"detail": "rate_limit_exceeded"}` с заголовком
`Retry-After`. Маршруты `POST /api/auth/login-code`,
`POST /api/auth/login-code/status` и `POST /api/auth/telegram/webapp` передают
браузеру тот же статус и `Retry-After`. Эндпоинты входа через Telegram
ограничиваются по IP клиента, а отклонённые запросы тоже учитываются, поэтому
опрос статуса кода выполняется раз в 5 секунд и приостанавливается до
истечения `Retry-After`. Создание платежей и прежний provider-specific check
используют `paymentCooldownResponse`: возвращают `429` и нормализованный
`Retry-After`, если задержка известна. Proxy изображений также сохраняют
нормализованную задержку. Это не универсальное поведение всех маршрутов:
актуальный UUID check обычного платежа возвращает `429` без исходного
`Retry-After`, и браузер повторяет проверку через 5 секунд. Успешный JSON
`status=cooldown` с `retry_after` задаёт свою задержку. Turnstile challenge
обрабатывается отдельно с сохранением его статуса и заголовков.

Административные методы оплаты поддерживают создание, частичное изменение,
удаление и атомарное сохранение полного порядка через перечисленные выше
маршруты. Оставшиеся межсервисные задачи ведутся в локальном
`BACKEND_SYNC.md` (локальный, может отсутствовать).

## Существующие группы маршрутов

| Группа | Основные frontend proxy |
|---|---|
| Auth | `/api/auth/**`, `/auth/**` callbacks |
| Cabinet | `/api/cabinet/settings`, `/api/cabinet/subscription/**`, `/api/cabinet/balance/**`, `/api/cabinet/devices/**`, `/api/cabinet/promo-offers/**` |
| Support | `/api/cabinet/support/**`, `/api/cabinet/admin/support/**` |
| Admin CRUD | `/api/cabinet/admin/plans/**`, `promo-codes/**`, `promo-offers/**`, `privileges/**`, `campaigns/**`, `documents/**`, `faq/**`, `users/**` |
| Admin operations | `/api/cabinet/admin/broadcasts/**`, `bulk-actions/**`, `migrations/**`, `nodes/**`, `payment-methods/**`, `subscription-abuse/**` |
| Public | `/api/health/ready`, `/api/maintenance`, `/api/information/**`, `/api/branding/qr`, `/api/branding/logo`, `/api/branding/font`, `/api/branding/favicon` |

Точный список обработчиков находится в `src/app/api/`; не добавляйте новый
upstream prefix без сверки с backend.
