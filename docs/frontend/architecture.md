# Архитектура
Границы frontend и соседних сервисов, потоки запросов и технологический стек.
Дерево файлов находится в [структуре проекта](project-structure.md).

## Оглавление

- [Границы сервисов](#границы-сервисов)
- [Авторизация](#авторизация)
- [Сервисные настройки](#сервисные-настройки)
- [Ответственность каталогов](#ответственность-каталогов)
- [Передача native-ссылок](#передача-native-ссылок)
- [Загрузка Telegram Mini App](#загрузка-telegram-mini-app)
- [Загрузка Turnstile](#загрузка-turnstile)
- [Технологический стек](#технологический-стек)
- [Размещение и границы сети](#размещение-и-границы-сети)

## Границы сервисов

Frontend — stateless Next.js 16 App Router без собственной базы, очереди и
серверного хранилища сессий. Backend выпускает JWT HS256 в httpOnly-cookie
`ttx_session` и принимает решения об авторизации и бизнес-операциях.

```text
Browser
  ↓ same-origin HTTPS
Frontend /api/**
  ↓ BACKEND_INTERNAL_URL + /api + Authorization: Bearer
Backend API
  ↓
PostgreSQL · Remnawave · Telegram · payment providers
```

Браузер обращается только к frontend-маршрутам. `src/lib/api/client.ts`
добавляет backend prefix `/api` и server-side Bearer-токен. `src/proxy.ts`
отвечает за локаль, гейт сессии, admin API и безопасные redirect-пути.

При включённом Cloudflare Turnstile backend возвращает frontend подписанный
challenge. Frontend показывает widget в same-origin UI, отправляет одноразовый
token обратно через proxy и хранит выданный clearance в HttpOnly-cookie.
Браузер никогда не получает backend Secret Key и не вызывает backend hostname.

Frontend `services/frontend` отвечает за SSR, локализацию и интерфейс;
backend `services/backend` владеет данными и бизнес-операциями. Бот
`services/bot` доставляет коды входа, счета Telegram Stars, deep links и
рассылки. Возможны [разные хосты](#размещение-и-границы-сети): browser
всегда использует same-origin frontend proxy. Статические иконки и шрифты
входят в `public/assets`, отдаются frontend-сервисом и объявлены в манифесте;
внешнего CDN и runtime-синхронизации нет. Настраиваемые название и логотип
принадлежат backend. Frontend
читает публичный бренд при SSR и передаёт его шапке и метаданным. Исторический
снимок DEV: Backend API
и хранилище развернуты в DEV на commit
`3222965660d385d42c585028c5f4b80a8077e888` с миграцией `089`; для production
нужен совместимый backend-релиз до клиентов. Со старым backend сохраняется
стандартное название и логотип из настроек backend. Бот читает `name` из того же публичного
API для приветствия и заголовков Stars. Код бота `4e4ece1` развёрнут в DEV и
обновляет имя из API с TTL 60 секунд. Собственные правила интерфейса —
[дизайн-система](design-system/README.md).

Иконки тарифов сохраняются backend по HTTPS-ссылке и обновляются каждые шесть
часов; браузер читает копию через proxy ([контракт](api.md#иконки-тарифов)).
Внешние счета открываются в кабинете на `/pay/{payment_uuid}`, ожидающая оплаты
страница провайдера — в новой вкладке ([контракт](api/payments.md#страница-статуса-платежа-и-баланс-пользователя-в-админке)).
Требования версий находятся в [таблице совместимости](backend-compatibility.md#минимальные-версии-frontend).

## Публичный SEO-слой

Публичные страницы находятся вне группы `(cabinet)` и не требуют сессии.
Корневой layout отвечает за тему, шрифт, фон и брендинг, а `PublicShell`
добавляет публичные header/footer. `src/app/robots.ts` и
`src/app/sitemap.ts` описывают индексируемые маршруты; кабинет и служебные
экраны задают `noindex` в своих layouts/pages. Аутентифицированный запрос к
лендингу `/` перенаправляется в `/dashboard`: публичная главная остаётся
доступной только без действующей сессии. Остальные публичные страницы
по-прежнему доступны авторизованным пользователям, кроме `/faq`, `/news` и
`/news/[id]`: они требуют сессию, отдают `noindex, nofollow` и не входят в
публичные SEO-маршруты, sitemap и ссылки лендинга. `/terms` и `/privacy` —
канонические индексируемые пути документов; `/documents/terms` и
`/documents/privacy` перенаправляют на них.

Публичные данные читаются только через публичные backend-контракты: тарифы,
документы, visibility, способы оплаты и maintenance; FAQ лендинга читается
серверно из публичного контракта и дополняется локальным fallback. Медиа
новостей `/api/information/media/{id}` требует сессию, как и сами `/news`.
Авторизованные данные,
checkout и админские API в публичный слой не попадают. Проверка Turnstile для
режима `always` выполняется в layout кабинета, а не глобально, поэтому
публичные страницы и вход не редиректятся на `/turnstile`. Локаль остаётся
системной (cookie/`Accept-Language`), без `/ru` и `/en`; ограничения и
проверки описаны в [SEO](seo.md).

## Авторизация

- `requireSession()` проверяет cookie и подпись JWT.
- `requireAdminSession()` дополнительно проверяет permission `admin`.
- `src/proxy.ts` для аутентифицированного пользователя без permission `admin`
  переписывает `/admin/**` на служебный маршрут `/404` со статусом 404:
  браузерный адрес не меняется, существование раздела не раскрывается.
- `admin/layout.tsx` повторяет проверку `admin` как defense-in-depth для
  серверного рендера. `forbidden()`/403 зарезервирован для будущих секционных
  прав, когда сотрудник имеет доступ только к части панели.
- Admin API для аутентифицированного пользователя без `admin` отвечает `403`
  в JSON, а не страницей.
- `INTERNAL_API_KEY` используется только при server-to-server отчёте версии и
  отчёте предупреждений frontend в `POST /api/system/errors` и не попадает в
  клиентский bundle или ответы.

Telegram и внешние OAuth/OIDC-провайдеры связывают callback с браузером,
начавшим вход или привязку профиля. Общий server-only модуль
`src/lib/oauth-browser-binding.ts` подписывает HMAC-SHA256 с доменным
префиксом, используя runtime `JWT_SECRET`. На каждый state создаётся отдельная
host-only HttpOnly-cookie: SHA-256 state, provider, mode и подписанный срок
истечения. Сам state в cookie не сохраняется. В production используется
префикс `__Host-` и Secure; SameSite=Lax допускает возврат верхнего уровня
через GET от провайдера.

Срок — максимум 600 секунд от начала init-запроса, включая время ответа
backend. Callback сверяет подпись, срок, хэш и provider до backend exchange.
Отсутствующая или неподходящая привязка возвращает общую ошибку входа либо
интеграции без установки session/merge-cookie. Cookie попытки удаляется при
любом завершении callback. Параллельные попытки получают независимые cookie. Init отклоняется с 409,
если входящий запрос уже содержит пять активных привязок. Одновременные
init-запросы могут создать больше пяти: проверка использует snapshot cookie
запроса, а каждая выданная привязка всё равно проверяется отдельно.
Оставшиеся параллельные попытки при завершении одной не удаляются.
Backend сохраняет атомарное одноразовое потребление state, в том числе при
одновременных callback с одним state. Контракт API и backend-деплой не меняются.

## Сервисные настройки

Административные настройки читаются server-side при рендеринге страниц, а
изменения выполняются через same-origin proxy. Секреты передаются только в
PATCH-запросе после явного действия администратора. GET/PATCH-ответы содержат
несекретные настройки и configured-флаги; frontend не сохраняет секретные
значения в React state и очищает password-поля после запроса.

## Ответственность каталогов

- `src/app/(cabinet)/admin/**` — защищённые страницы панели.
- `src/app/api/cabinet/admin/**` — admin proxy-маршруты.
- `src/components/cabinet/admin/**` — формы и рабочие области админки.
- `src/components/cabinet/support/support-center.tsx` владеет единственным
  SSE-потоком уведомлений рабочей области `/support` и передаёт события
  `ticket_message` выбранному тикету; `ticket-thread.tsx` не создаёт отдельное
  подключение и получает обновления через props. При переподключении выбранный
  тикет повторно запрашивается через REST.
- `src/components/ui/presence.tsx`, `modal-motion.tsx`, `fade-in.tsx`,
  `shared-highlight.tsx`, `panel-slot.tsx`, `copy-outline.tsx` — примитивы
  анимаций на anime.js; токены — `src/lib/motion.ts`.
- `src/lib/api/**` — typed server-only backend calls.
- `src/lib/*.test.ts` — тесты чистых функций и контрактных преобразований.

## Передача native-ссылок

Кнопки Remnawave с native-схемами (`shadowrocket://`, `happ://` и аналогичные)
в обычном браузере используют прямой `href`. В Telegram Mini App обработчик
клика передаёт HTTPS-адрес `/subscription/open#url=...` через
`Telegram.WebApp.openLink()`. Публичная промежуточная страница проверяет
схему и выполняет переход к native-клиенту; подписочная ссылка находится во
fragment и не попадает в HTTP-запрос.

## Загрузка Telegram Mini App

Скрипт `https://telegram.org/js/telegram-web-app.js` не подключается в корневом
layout. Next.js `beforeInteractive` откладывает гидратацию до загрузки или
ошибки скрипта, а telegram.org в России блокируется: в чистом браузере страница
входа оставалась на индикаторе загрузки 10 секунд и дольше.

`loadTelegramWebApp()` из `src/lib/telegram-web-app-loader.ts` добавляет скрипт
только при запуске Mini App: в URL-fragment есть параметры `tgWebApp*` либо они
сохранены скриптом Telegram в `sessionStorage` (`__telegram__initParams`) после
перехода внутри Mini App. Ожидание ограничено 8 секундами. Если в fragment или
`sessionStorage` уже есть подписанный `tgWebAppData`, гейт входа и проверка
сессии не ждут скрипт, а передают это значение backend, который проверяет
подпись. На сайте согласие считается данным при продолжении входа: отдельного
чекбокса нет, внизу карточки показано уведомление со ссылками на условия и
политику. В Mini App согласие также считается данным при запуске бота:
auto-auth стартует без чекбокса, а при неудаче показывается экран повтора без
кода входа.
Компоненты, читающие `window.Telegram.WebApp` (header, Turnstile и другие),
получают объект через этот загрузчик. Пока гейт решает, нужен ли вход через
Mini App, отображается `BootScreen` с текущим этапом загрузки
([служебные экраны](design-system/states-and-screens.md#экран-загрузки)).

## Загрузка Turnstile

Скрипт `https://challenges.cloudflare.com/turnstile/v0/api.js` так же не
подключается в корневом layout: в режимах `on_rate_limit` и `disabled` почти
каждая загрузка страницы не рендерит widget, а зависший сторонний script
оставлял бы вкладку браузера в состоянии бесконечной загрузки (async-скрипт
не даёт событию `load` завершиться). `loadTurnstileScript()` из
`src/lib/turnstile-script-loader.ts` добавляет скрипт по требованию — при
монтировании `TurnstileWidget` (модалка провайдера или страница `/turnstile`) —
и ограничивает ожидание 10 секундами; при недоступности скрипта widget
сообщает `script_unavailable`, модалка провайдера становится закрываемой, и
исходный ответ backend (например `429`) возвращается вызвавшему коду. CSP
не меняется: `script-src` по-прежнему разрешает `challenges.cloudflare.com`
для загрузки по требованию.

## Технологический стек

- Frontend: Next.js 16 (App Router, standalone output), React 19, TypeScript.
- Стили и интерфейс: Tailwind CSS 4, `lucide-react` и Iconsax-иконки, локальные ассеты из `public/assets` по манифесту `scripts/assets.manifest.json`.
- Анимации: anime.js 4 (`animejs`) для появления, исчезновения, смены содержимого, подсветок выбора и счётчиков; CSS-переходы для hover/focus и спиннеров; canvas-сцены через `startFrameLoop()`. Правила — [анимация и производительность](design-system/motion-and-performance.md).
- Серверная часть: `jose` (проверка JWT), `undici` (HTTP-клиент к backend).
- QR-коды: `qrcode` в клиентских компонентах `QrModal` и `HostedPaymentDetails`.
- Тесты: встроенный `node:test` для модулей `src/lib`.
- Инфраструктура: Docker (`node:24-alpine`), Docker Compose, внешняя сеть `ttxvpn-network`.

## Размещение и границы сети

Frontend и backend могут работать на разных хостах. В этом случае:

1. `BACKEND_INTERNAL_URL` должен быть адресом, доступным с frontend-сервера;
2. firewall должен разрешать только необходимый HTTPS/API-трафик между ними;
3. backend должен быть настроен на публичный origin frontend в `ALLOWED_ORIGINS`
   и на корректные callback URL;
4. reverse proxy должен сохранять trusted `Host`/`X-Forwarded-*` headers;
5. browser по-прежнему обращается к frontend same-origin API, поэтому CORS не
   нужен для обычных browser → backend запросов. CORS нужен только если другой
   клиент обращается к backend напрямую.

Frontend формирует upstream URL как `${BACKEND_INTERNAL_URL}/api${path}`.
Например, proxy `/api/cabinet/admin/backups/settings` вызывает backend
`/api/admin/backups/settings`; `/api/v1` не используется.

### Ресурсы frontend-сервера

Для static deployment минимально: 1 vCPU, 1 GB RAM и 10 GB SSD.
Рекомендуется: 2 vCPU и 2–4 GB RAM; статику можно вынести за reverse proxy.

Текущий проект использует SSR/Next.js standalone, поэтому для него следует
закладывать ресурсы application server, а не только static deployment:
нагрузка зависит от числа одновременных SSR-запросов, admin-операций и
размера runtime-кеша приложения. Локальная статика не требует отдельного CDN;
authenticated SSR и server-side backend proxy остаются на application server.
