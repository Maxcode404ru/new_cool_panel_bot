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
- [Публичные способы оплаты](#публичные-способы-оплаты)
- [Брендовый QR](#брендовый-qr)
- [Номера ошибок backend](#номера-ошибок-backend)
- [Локации тарифов](#локации-тарифов)
- [Передача ссылок в native-клиент](#передача-ссылок-в-native-клиент)
- [Cloudflare Turnstile](#cloudflare-turnstile)
- [Вход, согласие и реферальный код](#вход-согласие-и-реферальный-код)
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

Публичный каталог дополнительно фильтрует приватность: `fetchPublicPlans`
исключает тарифы с `is_public === false`, `is_archived === true` (если поле
передано) и непустым `privilege_ids`. Backend
`4ff81a7` (схема `106`) включает `is_public` в `PlanRead` и устанавливает
`true` только при пустом `privilege_ids`; анонимный и внутренний каталог
возвращают публичные тарифы, а кабинетный — ещё и тарифы привилегий
пользователя. Поля аддитивны; на backend без них действует серверный фильтр
`GET /api/plans` (без пользователя возвращаются только тарифы с пустым списком
привилегий). Приватные, архивные и доступные только привилегиям тарифы не
попадают на лендинг, `/pricing`, `/locations` и в sitemap; кабинетный
`fetchPlans` их не фильтрует.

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
`accent_bright_color`, `font`, `custom_font_revision`, `custom_font_url` и
nullable `support_url`/`news_channel_url`. Backend `4ff81a7` (схема `106`)
хранит ссылки поддержки и новостного канала в `project_branding` и возвращает
их публично; `PATCH` принимает только абсолютные HTTPS-ссылки
`t.me`/`telegram.me` без credentials, порта и fragment и отвечает
`422 invalid_brand_support_url` или `invalid_brand_news_url` на некорректное
значение. Frontend повторно проверяет обе ссылки как публичные HTTPS-адреса
Telegram и иначе считает значение отсутствующим. На backend старше `4ff81a7`
поля отсутствуют: ссылка поддержки скрыта, Telegram-ссылка в шапке берётся из
бота (если он настроен), а `news_channel_url` на лендинге не выводится.
Остальные поля frontend независимо валидирует:
неизвестная тема или фон, некорректный цвет и неизвестный шрифт заменяются
значениями по умолчанию (`auto`, `off`, `#7f1d1d`/`#670000`/`#dc2626`,
`geist-sans`). Ссылки `logo_url` и `custom_font_url` принимаются только как
same-origin пути с совпадающей положительной ревизией; исходные URL не
попадают в браузер. Успешные ответы `GET /api/branding/logo` и
`GET /api/branding/font` кэшируются с `public, max-age=31536000, immutable`,
поскольку ревизия входит в URL.

Пока backend не вернул полный набор полей оформления, публичные страницы
работают со значениями по умолчанию, а legacy-значение `TWENTUR VPN`
показывается как `VPN PROJECT`. Логотипа по умолчанию нет: `BrandMark`
показывает первую букву названия, а `GET /api/branding/favicon` отдаёт ту же
монограмму как SVG.

## Публичные способы оплаты

Лендинг читает публичный site-scope список способов оплаты через
`fetchPublicPaymentMethods()` (`GET /api/payment-methods` без сессии). Это
стабильный alias кабинетного `GET /api/me/balance/payment-methods` из backend
`4ff81a7` (схема `106`): тот же список включённых методов со scope `site`/`both`
в порядке `priority`, те же поля и допустимый пустой список. Обязательного
пользовательского контекста у ответа нет. `PaymentMethodsRow` выводит те же
`PaymentMethodIcon` 32px, что и модалка выбора метода, без захардкоженных
названий; блок используется в секции подключения и подвале публичных страниц.
Пустой ответ, ошибка или backend без alias скрывают блок оплаты.

## Брендовый QR

Публичный `GET /api/branding/qr?data=<urlencoded text>&theme=light|dark|auto` не требует сессии и
передаёт PNG из backend `GET /api/branding/qr`. Backend рисует скруглённые
модули и логотип проекта; `data` обязателен и ограничен 2048 символами.
Успешный ответ имеет `Cache-Control: no-store` и
`X-Content-Type-Options: nosniff`. Frontend proxy отклоняет пустое значение и
превышение лимита как `400 invalid_qr_data`, неподходящий тип содержимого —
как `502 invalid_branded_qr_response`, а недоступность backend сохраняет
исходный статус ошибки.

Proxy проверяет необязательный `theme`, передаёт его backend без внутреннего ключа.
`QrModal` передаёт разрешённую тему и запрашивает этот маршрут для QR-кода ссылки подписки и показывает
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

## Локации тарифов

Backend схемы 111 возвращает `locations` как объединение локаций сквадов
тарифа. Администратор управляет общим каталогом через защищённые frontend
`/api/cabinet/admin/locations` и `/api/cabinet/admin/locations/{id}`;
маршруты передают запросы backend `/api/admin/locations`. Список флагов и SVG
передаются через публичные same-origin `/api/flags` и `/api/flags/{code}.svg`.
SVG проверяется по типу содержимого, сохраняет срок кеша и получает `nosniff`.
Backend схемы 113 дополнительно отдаёт `location_groups` с названиями сквадов и
порядком; `PUT /api/cabinet/admin/squads/order` и
`PUT /api/cabinet/admin/locations/order` передают полный ожидаемый и новый порядок,
а конфликт возвращает 409 без частичного изменения.
Форма тарифа не отправляет `location_categories`; старый массив используется
только как запасной вариант чтения. POST тарифа по-прежнему добавляет
`white_lists_enabled: false` для совместимости со старым backend.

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

## Сотрудники и гранулярные права

Backend владеет каталогом прав и проверяет текущую строку сотрудника на каждом
запросе, поэтому frontend не является границей доступа.
`hasPermission(session.permissions, key)` (`"*"` даёт все права) скрывает
недоступные пункты навигации, карточки и действия, а
`/admin/administration/access-roles` показывает раздел «Сотрудники».

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET /api/cabinet/admin/employees` | `GET /api/admin/employees` | Владелец первым, затем сотрудники |
| `POST /api/cabinet/admin/employees` | `POST /api/admin/employees` | Добавление по `user_id` или `telegram_id` |
| `GET /api/cabinet/admin/employees/roles` | `GET /api/admin/employees/roles` | Авторитетный каталог ролей и прав |
| `PATCH /api/cabinet/admin/employees/{user_id}` | `PATCH /api/admin/employees/{user_id}` | Роль, права, ограничение кампаний |
| `DELETE /api/cabinet/admin/employees/{user_id}` | `DELETE /api/admin/employees/{user_id}` | Удаление сотрудника |

BFF передаёт admin JWT только server-side и сохраняет статус backend: `403`
(`admin_permission_required`, `campaign_access_denied`, `owner_access_immutable`,
`user_banned`), `404` (`employee_not_found`, `employee_user_not_found`), `409`
(`employee_already_exists`) и `422` (`invalid_admin_permission`,
`campaign_scope_invalid`, `campaign_scope_not_applicable`, `invalid_admin_role`).
Неизвестный `detail` не пересылается в браузер.

`403 admin_permission_required` и `403 campaign_access_denied` не очищают
сессию и не перенаправляют на вход: страница показывает запрещённое состояние,
а admin API остаётся JSON 403. `src/proxy.ts` сверяет путь `/admin/**` с
`admin-section-permissions.ts` и отдаёт `/403` без нужного view-права;
`admin/layout.tsx` повторяет базовую проверку `admin`. PATCH-семантика backend:
смена роли без `permissions` сбрасывает override на новый пресет,
`permissions: null` сбрасывает на пресет текущей роли, `campaign_ids: null`
снимает ограничение, `[]` скрывает все кампании партнёра.

## Вход, согласие и реферальный код

Экран входа сайта не использует обязательную галочку. Внизу карточки показано
уведомление «Продолжая, вы соглашаетесь с условиями использования и политикой
конфиденциальности сервиса» со ссылками на `/terms` и `/privacy`.
Продолжение входа означает согласие: кнопки Telegram и
внешних провайдеров доступны сразу, а код через бота можно запросить без
отдельного подтверждения. Ссылки видны всегда, включая пустой каталог
документов, ошибку их загрузки и скрытую видимость раздела.

В Telegram Mini App согласие также считается данным при запуске бота:
auto-auth запускается сразу, отдельного подтверждения нет, а login-code
fallback не монтируется. В боте явное подтверждение кнопкой «Согласен»
остаётся отдельным onboarding-сценарием и в контракт сайта не входит.

Согласие передаётся в backend как `terms_accepted=true`:

| Frontend route | Передача |
|---|---|
| `GET /api/auth/telegram/login` (режим `login`) | query-поле |
| `GET /api/auth/{provider}/login` (режим `login`) | query-поле |
| `POST /api/auth/login-code` | query-поле |
| `POST /api/auth/telegram/webapp` | JSON-поле рядом с `init_data` |

Старые `/api/auth/login` и `/auth/**` callback-маршруты удалены: backend и
провайдеры должны быть переведены на `/api/auth/**` в том же окне.
Same-origin routes отклоняют отсутствующее или ложное согласие ответом
`400 {"error":"terms_required"}` до вызова backend, выдачи session-cookie и
создания пользователя. Режим `mode=link` относится к привязке профиля, а не к
входу, и согласием не ограничивается. Backend-контракт записи
`terms_accepted_at` реализован по запросу в `BACKEND_SYNC.md`; frontend
по-прежнему не пропускает вход без согласия через свои маршруты.

Frontend обслуживает браузерный callback Telegram только по
`GET /api/auth/telegram/callback` и внешние callback-и по
`GET /api/auth/{provider}/callback`. Backend должен строить redirect URI
единым builder-ом: из `OAUTH_REDIRECT_BASE_URL`, если переменная заполнена,
иначе из первого HTTPS-origin в `ALLOWED_ORIGINS`; результат всегда
`{origin}/api/auth/{provider}/callback` (`BACKEND-20261205-002`). Переменные
`TELEGRAM_OIDC_REDIRECT_URI` и `EXTERNAL_AUTH_REDIRECT_BASE_URL` выводятся.
Callback выполняет проверку OAuth browser binding и вызывает backend exchange
через server-side BFF. Callback-маршрут backend `/api/auth/telegram/callback`
(POST) и внешние `/api/auth/{provider}/callback` (POST) остаются внутренним
контрактом обмена кода и не вызываются браузером напрямую.

Основная схема: браузер обращается только к frontend, весь `/api/**` на
публичном origin идёт в frontend-контейнер, а frontend вызывает backend
server-side через `BACKEND_INTERNAL_URL`. Browser auth-маршруты находятся под
`/api/auth/**`: `/api/auth/telegram/login`, `/api/auth/telegram/callback`,
`/api/auth/{provider}/login`, `/api/auth/{provider}/callback`,
`/api/auth/login-code` и `/api/auth/telegram/webapp`. На frontend-edge
`/api/branding/qr` должна иметь `access_log off`: query содержит ссылку
подписки или оплаты.

Платёжные webhook (`/api/anore`, `/api/moxin`, `/api/2328pay`, `/api/cispay`,
`/api/heleket`, `/api/platega` и настроенные `webhook_path`) — отдельный
входящий поток. Их `webhook_base_url` должен указывать на backend-host
(`api-vpn.twentur.net` или внутренний backend), а не на frontend-origin. Если
webhook обязан идти через frontend-origin, нужен split: BFF-маршруты в
frontend, backend API и webhook в backend; иначе провайдер получит `404` и
оплата не зачислится. `/api/version`, `/api/auth/providers`,
`/api/health/live`, `/api/health/dependencies` и information content также
принадлежат backend-host. Внутренний `/api/system/pitr-config` на split-edge
закрывается ответом `404`.

Mini App auto-auth использует `Telegram.WebApp.initData`, а если
`telegram.org/js/telegram-web-app.js` недоступен — подписанный `tgWebAppData`
из URL-fragment или `__telegram__initParams` в `sessionStorage`. Backend
проверяет подпись и срок; браузер не использует эти данные как доказательство
доступа. При неудаче Mini App показывает локализованный экран повтора и не
предлагает код входа.

### Вход по коду через бота

Вход по коду показывается на `/login` только в двух случаях: Telegram OAuth
не настроен/выключен (`available=false`) либо браузер не смог подключиться к
`oauth.telegram.org`. При доступном OAuth и успешной проверке связи остаётся
только кнопка «Войти через Telegram». Пока проверка связи не завершена, OAuth
показывается неактивным, а код не запрашивается.

В режиме кода отдельного модального окна нет. Inline-блок сразу запрашивает
`POST /api/auth/login-code?terms_accepted=true` и показывает команду
`/login {CODE}`, таймер, иконку QR и иконку копирования, а внизу — ссылку
`@{bot_username}` из `NEXT_PUBLIC_BOT_USERNAME`. Код запрашивается один раз
на активный период, повторно используется при перерисовке и прокрутке и
автоматически заменяется после истечения. Ручного действия «Получить новый
код» и QR внутри основного блока нет: QR открывается только по иконке.

Deep link имеет вид
`https://t.me/{bot_username}?start=login{CODE}`. Telegram передаёт боту
`/start login{CODE}`; обработка этого пути до terms-gate и обычного
start-flow описана в `BOT-20261205-001`. Бот `2.3.2` принимает только
основной формат — `login` и 8-символьный код; `login_` и остальные
`login*`-payload отклоняются. Frontend генерирует только основной формат.
Сырой код в QR и команде допустим; секретом он не считается, но не
логируется. Иконка QR открывает
брендовый `/api/branding/qr?data=...` в `QrModal`; успешное изображение
кэшируется в памяти по URL, поэтому повторное открытие того же кода не
запрашивает PNG заново, а при смене кода грузится новый QR.

`POST /api/auth/login-code/status` выполняется раз в 5 секунд, сразу после
возврата фокуса или видимости вкладки и с учётом `Retry-After`.
После подтверждения браузер переходит на сохранённый `next` или `/dashboard`.
`expired` и `already_used` очищают показанный код и запускают автоматическую
замену даже до локального истечения; ошибки сети и `rate_limited`
показываются в том же блоке и повторяются автоматически не раньше
`Retry-After`. Пустой или некорректный `NEXT_PUBLIC_BOT_USERNAME` скрывает код
и показывает сообщение о конфигурации; OAuth при этом остаётся доступен, если
backend сообщает `available=true`. В Telegram Mini App fallback код входа не
запрашивается и не опрашивается.

Провайдеры OAuth настраиваются только в базе через админ-панель; backend не
использует env fallback для client id/secret. Telegram хранится первым в
списке, его credentials задаются вручную после первого входа по коду.
Frontend не содержит OAuth-секретов и не отправляет их браузеру.

Cookie `ttx_terms_consent` больше не выставляется: экран входа не запоминает
согласие на клиенте и при каждом входе показывает то же уведомление.
Источником истины для backend остаётся `terms_accepted_at`.

Referral-cookie `ttx_ref` читается только после успешного callback и наличия
access token. Frontend один раз вызывает `POST /api/me/referral/bind` с этим
токеном. Финальные ответы backend (`ok`, `empty`, `already_bound`,
`topup_locked`, `not_found`, `self_referral`) удаляют cookie, чтобы не
повторять бессмысленную привязку. Сетевой сбой, timeout или неизвестный ответ
оставляют cookie до истечения 24 часов для следующей авторизации. Frontend
не меняет cookie кампании и формат deep link
`https://t.me/<bot>?start=<code>`. Bot `2.3.2` перехватывает любой
start-payload, начинающийся с `login` без учёта регистра, до разбора
referral, поэтому custom referral code, начинающийся с `LOGIN`, не может
работать как реферальная ссылка. Открытая backend-задача (read-only legacy
`/opt/ttxvpn-bot/BACKEND_SYNC.md`) → «Reserve the `login` prefix» отклонит
новые такие custom codes; существующие не переименовываются автоматически и
остаются перехваченными, пока владелец не проведёт инвентаризацию и не решит,
переименовывать их или отключать. Профиль создаёт backend внутри обмена
authorization; отдельного frontend-запроса «ensure profile» нет, и первый
`GET /api/me` после callback уже получает существующий профиль.

## Привязка профилей

Для привязки используется авторизованный режим `mode=link`:

- `GET /api/auth/telegram/login?mode=link` — init; callback URI строит backend
  из `OAUTH_REDIRECT_BASE_URL` или первого HTTPS-origin в `ALLOWED_ORIGINS`
  и должен быть `/api/auth/telegram/callback`;
- `GET /api/auth/{provider}/login?mode=link` — init для `google`, `yandex`,
  `discord` или `github`; тот же builder даёт
  `/api/auth/{provider}/callback`.

Старые `/api/auth/login` и `/auth/{provider}/callback` удалены. Backend
получает тот же POST exchange через BFF.

Если профиль уже принадлежит другому пользователю, callback возвращает пользователя
в профиль с локализованным сообщением и кнопкой `/support` для кода
`<provider>_profile_exists_support_required`. Для этих кодов окно слияния не
показывается. Успешный ответ `{"result":"linked"}` обновляет серверное состояние
профиля и список интеграций.

Подтверждение слияния принимает `409 user_provisioning_in_progress`, пока у
одного из аккаунтов есть незавершённая выдача подписки: окно остаётся
открытым, объясняет, что сначала должна завершиться операция с подпиской, и
не сообщает об успешном слиянии; cookie подтверждения сохраняется для повтора.
`409 account_changed_retry` показывает просьбу повторить действие. Неизвестные
ответы сохраняют прежнюю общую ошибку с удалением недействительного
подтверждения.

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
| Auth | `/api/auth/**` |
| Cabinet | `/api/cabinet/settings`, `/api/cabinet/subscription/**`, `/api/cabinet/balance/**`, `/api/cabinet/devices/**`, `/api/cabinet/promo-offers/**` |
| Support | `/api/cabinet/support/**`, `/api/cabinet/admin/support/**` |
| Admin CRUD | `/api/cabinet/admin/plans/**`, `promo-codes/**`, `promo-offers/**`, `privileges/**`, `campaigns/**`, `documents/**`, `faq/**`, `users/**`, `employees/**` |
| Admin operations | `/api/cabinet/admin/backups/**`, `broadcasts/**`, `bulk-actions/**`, `migrations/**`, `nodes/**`, `payment-methods/**`, `subscription-abuse/**` |
| Public | `/api/health/ready`, `/api/maintenance`, `/api/information/visibility`, `/api/branding/qr`, `/api/branding/logo`, `/api/branding/font`, `/api/branding/favicon` |
| Authenticated media | `/api/information/media/{id}` (новости и вложения доступны только после входа) |

Точный список обработчиков находится в `src/app/api/`; не добавляйте новый
upstream prefix без сверки с backend.
