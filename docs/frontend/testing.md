# Тестирование

Docker-тесты, контрактные проверки и ручные сценарии кабинета и админки.
Диагностика работающего сервиса — в [эксплуатации](operations.md).
Ручные приёмочные сценарии собраны в [отдельном разделе](manual-testing/README.md).

## Оглавление

- [Проверка](#проверка)
- [Проверка конфигурации](#проверка-конфигурации)
- [Изоляция браузерных проверок](#изоляция-браузерных-проверок)

## Проверка

Перед запуском тестов пересоберите `builder` из текущего дерева: прежний образ
не содержит новых тестов. Используйте синтетические build-значения; runtime
секреты для сборки не нужны. Dependencies устанавливаются только в Docker.

```bash
docker build --target builder \
  --build-arg NEXT_PUBLIC_SITE_URL=http://127.0.0.1:3000 \
  --build-arg NEXT_TELEMETRY_DISABLED=1 \
  -t ttxvpn-frontend-verify-builder services/frontend
docker run --rm --network none \
  -v "$PWD/.env.example:/run/monorepo/.env.example:ro" \
  -v "$PWD/docs:/run/monorepo/docs:ro" \
  -e TTXVPN_ROOT=/run/monorepo ttxvpn-frontend-verify-builder npm run test
```

`npm run test` использует встроенный `node:test` для `src/lib/*.test.ts`.
Названия тестов описывают функцию или наблюдаемое поведение.

`admin-plan-api.test.ts` исполняет реальные POST/PATCH handlers, валидацию и
API-клиент с подменённым transport. Контракты backend `v1.17.1` и `v2.0.0`
проверяют создание трёх типов тарифов без снятого поля в browser payload,
server-side совместимость POST и сохранение пропущенных полей PATCH.
Проверяются отказ сессии, неверные локации, upstream `422`/`503`, отсутствие
повторной мутации, сохранение Turnstile/Retry-After и отдельные ответы
`409 duplicate_plan_name` и `422 invalid_plan_name`. Mock моделирует только
эти контракты, не исполняет backend и не подтверждает его бизнес-валидацию.
`admin-plan-errors.test.ts` проверяет отображение этих кодов и иконки в
локализованные сообщения, не скрывая остальные ошибки сохранения.

`moxin-payment.test.ts` проверяет входные данные и allowlist ошибок Moxin, а
`admin-moxin.test.ts` — Shop ID, срок оплаты и readiness карточки провайдера.
`moxin-api.test.ts` исполняет реальные API-модули и маршруты top-up, покупки и
проверки: подтверждает пути `/moxin`, значения `provider=moxin` в настройках,
методах и истории, фильтрацию ошибок и cooldown. Тесты используют фактические
значения `moxin_*` backend-контракта и не создают реальные счета.

`plan-catalog.test.ts` исполняет API-клиент с изолированным transport:
проверяет новое название при следующем запросе, передачу языка интерфейса,
авторизацию и статусы ошибок. `subscription-renewal.test.ts` проверяет, что
отображаемое название не меняет подбор периода и дополнительных устройств.
`subscription-catalog.test.ts` на синтетическом backend исполняет реальную
страницу `/subscription` и `GET /plans` с повтором GET: проверяет нейтральное
RU/EN состояние повтора при сбое персонального каталога без уведомления о
недоступном продлении и подмены публичным каталогом, сохранение штатного
уведомления при успешном каталоге без текущего тарифа, обычное продление с
текущим периодом, восстановление после ошибки и прохождение редиректов
auth/maintenance/Turnstile.

`subscription-display.test.ts` проверяет выбор локализованного названия
текущего тарифа с fallback на `current_plan_name`, разбор приостановки
подписки (округление сохранённых дней вверх, отсутствующие и некорректные
поля) и дату сброса трафика: известные режимы, `null`, пустую и неразбираемую
дату. `notification-events.test.ts` проверяет, что переключатель
`payment_dispute` появляется только при ключе из backend и не добавляется
значениями по умолчанию. `balance-history-amount.test.ts` проверяет
отрицательную сумму возврата в рублях и знак у строк в долларах.

`2328pay-api.test.ts` исполняет реальные платёжные API-модули и
frontend-маршруты с подменённым transport, без сети и реальных счетов:
создание счёта, покупка, shortfall, проверка, методы, настройки, история и
платёжная страница обращаются к backend-маршрутам и значениям `2328pay`
без преобразования. Проверяются авторизация, Turnstile, фильтрация ошибок
(включая прежние коды `pay2328_*`) и cooldown без повторного создания.

`anore-api.test.ts` исполняет реальные модули и маршруты Anore для всех
четырёх методов (`sbp`, `card_mir`, `yoomoney`, `crypto`): создание счёта,
покупку, shortfall, настройки провайдера с write-only секретами, создание
методов, историю и общий status-check. Проверяются авторизация, cooldown,
Turnstile и фильтрация неизвестных ошибок. `anore-payment.test.ts` покрывает
канонические ключи и отказ временных алиасов `card`/`mir_card`, а
`admin-anore.test.ts` — Shop ID и форматы ключей. Тесты не создают реальные
счета и не подтверждают доступность API Anore.
`payment-check-reason.test.ts` фиксирует сопоставление известных кодов
`*_payment_amount_mismatch` и `provider_check_failed` с локализованными
сообщениями, а также сохранение причины на cooldown, неизвестной ошибке и
нераспознанном статусе проверки и очистку при определённом ответе провайдера.
`anore-api.test.ts` дополнительно
проверяет, что клиенты владельца и администратора и BFF-маршрут проверки
передают `reason` без преобразования. Тесты не подтверждают фактический ответ
backend и отрисовку страницы в браузере.

`cispay-api.test.ts` проверяет все методы cisPay (`sbp`, `card_mir`, `crypto`)
в top-up, покупке и shortfall, USD-сумму crypto-счёта, write-only credentials и
readback-флаги провайдера, настройку пар методов, историю и общий status-check
путь. Проверяются cooldown, авторизация, allowlist ошибок (включая
`account_changed_retry` и отказ по сумме) и фильтрация неизвестных ошибок. `cispay-payment.test.ts` покрывает валидацию входа, включая отказ
legacy-ключей, а `admin-cispay.test.ts` — UUID и формат ключа. Тесты используют
подменённый transport и не создают реальные счета.
`payment-method-utils.test.ts` фиксирует канонические подписи из backend
(`display_name`/`payment_method_display`) и статическую карту Platega без
удалённых методов; `payment-method-icons.test.ts` проверяет иконки оплаты,
включая Visa для World Card, а `server-action-request.test.ts` — отклонение
POST-запросов к страницам с `Next-Action`, form urlencoded и multipart без
блокировки `/api/**`.

`payment-dispatch.test.ts` проверяет полную runtime-матрицу
provider/method/scenario: topup, purchase, gift, shortfall и public; RollyPay
canonical keys и отказ неподдерживаемых методов, включая prototype-ключи
(`constructor`, `__proto__`, `toString`, `hasOwnProperty`, `valueOf`); unknown
provider, `null` и неверные типы; Platega `sbp`/`card_mir`/`crypto` против
legacy/unknown и inherited-ключей; Heleket `crypto` с явной USDT-опцией и
лимитом длины валюты 32 символа; Stars в поддерживаемых сценариях и отказ в
gift/shortfall и при дополнительных устройствах; stale-выбор вне текущего
каталога; отсутствие implicit Platega fallback. `payment-bff-routes.test.ts`
исполняет реальные Platega/Heleket/RollyPay/shortfall BFF handlers с
подменённым upstream и проверяет `401`, `400 invalid_body` и ноль
upstream-вызовов для malformed/unsupported входа (включая RollyPay
prototype-ключи, снятие `payment_currency` для Platega shortfall и границу
валюты Heleket), точные тела запросов, cooldown и Turnstile на выбранных
handlers, а также прохождение ошибок через общий `apiErrorResponse` (полный
allowlist backend-кодов этими тестами не исчерпывается).
`payment-method-catalog-validation.test.ts` проверяет sanitization JSON
каталога и публичной витрины; `payment-dispatch-contract.test.ts` статически
подтверждает, что оба UI-компонента вызывают общий планировщик с актуальным
`paymentMethods` и не содержат прямого Platega fallback. Интерактивного
DOM/React-тестирования в текущем `node:test`-окружении нет: проверяется
реальный планировщик, реальные BFF handlers и граница вызова компонентов, а не
браузерная отрисовка; внешние сети/платежи не вызываются.

`admin-user-status.test.ts` проверяет отображение статуса бота в списке и
карточке: отсутствие Telegram ID подавляет устаревший флаг, бан имеет
приоритет. `promo-offer.test.ts` проверяет скидку и бесплатный тариф для
привязанных/непривязанных аккаунтов, включая устаревшие статусы, а также
отрисовку персональных уведомлений и общей ссылки сообщества.
`plan-discount.test.ts` проверяет бейдж скидки: процент из каталога вместо
скидки сообщества, отсутствие суммирования, выбор периода и запасной вариант
для backend без `discount_percent`.

`error-number.test.ts` проверяет нормализацию `E####` и добавление номера к
локализованному сообщению; `backend-error-number.test.ts` — извлечение
заголовка из ответа и перенос номера вместе с разобранным `detail` между
копиями серверного bundle. `frontend-log-report.test.ts` проверяет очистку
секретов, warning-only payload и переполнение буфера.
`qr-code.test.ts` проверяет same-origin путь брендового QR, лимит данных и
распознавание `image/png`. Тесты не подтверждают сканируемость конкретного
изображения: для этого нужен ручной сценарий из
[кабинета](manual-testing/cabinet.md#ручная-проверка-подключения-клиента).
`subscription-abuse-query.test.ts` проверяет фильтр по умолчанию, допустимые
статусы, номер страницы и сохранение фильтра в ссылках. Сам экран антишеринга
проверяется сборкой и ручным сценарием
[админ-панели](manual-testing/admin.md#ручная-проверка-антишеринга).
`admin-settings-sections.test.ts` фиксирует, что «Общие настройки» без
параметра `section` открывают первый раздел «Брендинг», а известные разделы
разбираются без изменений.
`admin-backups.test.ts` проверяет разделы панели резервного копирования,
формат времени и диапазоны retention/сжатия, генерацию 32-байтного пароля,
автопереход по пустым курсорным страницам и same-origin download path.
`admin-backup-errors.test.ts` фиксирует allowlist ошибок backend и field
mapping валидации. `admin-backup-routes.test.ts` исполняет реальные proxy
handlers с подменённым transport: проверяет admin-сессию до backend-вызова,
allowlist PATCH-полей, фильтрацию query, валидацию id/имени файла, сохранение
`202/204`, стриминг скачивания с безопасными заголовками и отсутствие
произвольного `detail` в ошибках. Тесты не создают архивы, не обращаются к S3
и не подтверждают реальную доставку.
`branding-appearance.test.ts` проверяет безопасные значения по умолчанию,
независимый разбор полей темы/фона/акцентов/шрифта, обязательность полного
контракта для включения админского блока, нормализацию HEX, legacy-имя
`VPN PROJECT` и CSS-токены. `branding-mark.test.ts` проверяет монограмму,
favicon-SVG и экранирование названия. `constellation.test.ts` фиксирует
разреженную плотность, границы связей и низкую прозрачность новой фоновой
сцены. `branding-fonts.test.ts` закрепляет порядок стека шрифтов и общий
per-character fallback Geist Sans для canvas. Тесты не подтверждают фактическую отрисовку canvas в браузере и
контраст — для этого нужен ручной сценарий. Простые unit-тесты не требуют
сети и backend. `security-sections.test.ts` проверяет допустимые
разделы безопасности, запасной «Антишеринг» и ссылки с `section`.
`auth-consent.test.ts` исполняет реальные login-code и Mini App route handlers:
без `terms_accepted` они отвечают `400 terms_required`, не вызывают backend и
не выставляют `ttx_session`, а с согласием передают его дальше. Cookie
`ttx_terms_consent` больше не выставляется: экран входа не запоминает согласие.
`telegram-mini-app.test.ts` проверяет чтение подписанного `tgWebAppData` из
URL-fragment и `__telegram__initParams`, приоритет `Telegram.WebApp.initData` и
локальный разбор Telegram user id для сверки сессии. Эти проверки не
подтверждают фактическую загрузку Mini App в клиенте Telegram.
`telegram-login.test.ts` проверяет deep link `/start login{CODE}`, нормализацию
имени бота, пустое значение, выбор OAuth/code по доступности провайдера и
связи с Telegram, а также включение автозапроса только для разрешённого
web-режима с ботом. `telegram-login-code.test.ts` фиксирует автозапрос только
при отсутствии активного кода, повторное использование действующего кода,
ожидание `Retry-After` при фокусе и повороте, автоповорот после истечения и
формат таймера. `qr-cache.test.ts` проверяет ограниченный кэш QR и
вытеснение старейшей записи; запись в него только успешного брендового PNG
обеспечивает `QrModal`. Эти тесты проверяют чистые решения, но не
исполняют React-hook, таймеры браузера и сетевой polling; жизненный цикл
панели, Strict Mode, Mini App fallback, кэш QR и подтверждение входа
проверяются в браузере по сценарию из
[ручной проверки](manual-testing/payments-and-auth.md#ручная-проверка-кода-qr-и-telegram-провайдера).
Порядок start-роутов и отклонение `login*` до terms/referral проверяются
bot-тестами `test_login_start.py`. Frontend-тесты покрывают формирование
primary deep link и связанные UI-решения, но не bot-маршрутизацию.
`admin-auth-provider-settings.test.ts` проверяет порядок Telegram первым,
локализованные label-ключи и отсутствие карточки, если backend не вернул
провайдера.
`oauth-callback.test.ts` дополнительно проверяет отказ init-маршрутов без
согласия, финальные и временные исходы привязки `ttx_ref` и отсутствие
привязки до успешного callback. `referral-binding.test.ts` фиксирует список
финальных причин backend. Mock подтверждает контракт frontend, но не запись
согласия или создание профиля на backend.
`support.test.ts` проверяет подписи закрытия тикета (`admin`, `auto`, `user`)
и нормализацию счётчика непрочитанных обращений: отрицательные, дробные,
строковые и отсутствующие значения дают `0`, поэтому badge не показывается.

`payment-method-options.test.ts`, `release-contract.test.ts` и
`payment-errors.test.ts` фиксируют отсутствие локальных минимумов и полей
минимума в админке, локализованное сообщение подтверждённого отказа суммы,
`account_changed_retry` в оплате/балансе/доп. устройствах/провайдерах и
отсутствие удаления тарифов в UI и proxy. `balance-history-display.test.ts` и
`internal-payment.test.ts` проверяют положительные внутренние возвраты
`stars_refund`/`gift_refund` без ссылки на счёт провайдера.
`notification-display.test.ts` и `gift.test.ts` проверяют чистые функции
отображения уведомлений `gift_refunded`/`payment_refunded`, навигацию по ним,
сохранение срока и устройств подарка при `period_id=null`; отсутствие возврата
без данных backend подтверждается только отсутствием UI-элемента для
неизвестного события, не интеграционным тестом. `merge-confirm-error.test.ts`
проверяет helper-сопоставление `user_provisioning_in_progress` и
`account_changed_retry` с сохранением cookie подтверждения; сам route/UI
проверяется статически в `release-contract.test.ts`. `payment-status.test.ts`
и `payment-page.test.ts` фиксируют терминальный статус `refunded`, отсутствие
polling-перехода и скрытие ссылки `/pay/{uuid}` у возвращённых строк. Тесты не
подтверждают реальные ответы backend и требуют отдельной authenticated-приёмки.

## Публичный лендинг и брендинг

`contact-links.test.ts` проверяет, что ссылки поддержки и новостного канала из
публичного брендинга принимаются только как HTTPS-ссылки `t.me`/`telegram.me`
без credentials, fragment и корневого пути. `plan-visibility.test.ts`
фиксирует фильтр публичного каталога: тарифы без visibility-полей сохраняются
для старого backend, `is_public=false`, `is_archived=true` и непустые
`privilege_ids` исключаются. `public-plans.test.ts` проверяет периоды, цены,
форматирование и локации с флагами из каталога; `landing-faq.test.ts` —
удаление вопроса о необновляющейся подписке, определение вопроса об
устройствах и адаптивный ответ по лимитам backend-тарифов на RU/EN;
`public-documents.test.ts` — канонические пути `/terms` и `/privacy`;
`public-routes.test.ts` — публичные SEO-маршруты и исключение `/faq` и
`/news`; `landing-pricing.test.ts` — порог карусели (>3), выбор периода,
границы стрелок, drag-смещение, подсветка и описание тарифа;
`landing-marquee.test.ts` — переполнение по ширине одного полного списка без
дублей; `subscription-selection.test.ts` — только ID в безопасном `next`,
отсутствие ссылки для trial, daily и вариантов без периода, отказ от выбора
при исчезновении периода после входа или некорректных ID;
`subscription-manage.test.ts` — синтетическая страница `/subscription/manage`:
не самый короткий период, отказ без покупки, неизменный `renew=1`;
`oauth-callback.test.ts` — сохранение `next` в OAuth; `route-params.test.ts` —
строгий разбор положительных ID без точек и leading-zero. Медиа новостей
`/api/information/media/{id}` требует сессию и отдаётся с
`Cache-Control: private, no-store`.

После сборки проверьте:

```bash
LOGO_URL=$(curl -fsS http://127.0.0.1:53090/ | grep -o '/api/branding/logo?revision=[0-9]*' | head -1)
curl -fsS -D - -o /dev/null "http://127.0.0.1:53090${LOGO_URL}" | grep -i '^cache-control'
curl -fsS http://127.0.0.1:53090/ | grep -o 'Powered by'
```

Ожидается `cache-control: public, max-age=31536000, immutable` для логотипа и
шрифта с корректной ревизией. На `/` шапка `max-w-6xl` с брендом слева,
навигацией по центру (без ссылок на `/news` и `/faq`), Telegram, входом и
бургер-меню на mobile; подвал содержит реальные site-scope способы оплаты с
иконками модалки, ссылки `/terms` и `/privacy`, copyright, фиксированную
надпись `Powered by TWENTUR` акцентным цветом и переключатель языка.
Переключение языка сразу меняет флаг и `document.documentElement.lang`, тексты
и FAQ перерисовываются на RU/EN. Цвета, шрифт, тема, фон, логотип и название
берутся из брендинга; `news_channel_url` на лендинге не используется.
Hero показывает строку реальных локаций с флагами одним рядом: при полном
списке в контейнере она статична без копий, маски и анимации; при
переполнении включается бегущая строка с дублем; при reduced motion остаётся
один ряд с ручной горизонтальной прокруткой. Визуальные дубли скрыты от
скринридера, названия доступны без флага. FAQ не содержит вопроса «Что делать,
если подписка не обновляется?», а ответ про количество устройств совпадает с
лимитами публичных тарифов. На `/` и `/pricing` отсутствуют тарифы с
`is_public=false`, `is_archived=true` или непустыми `privilege_ids`. При более
чем 3 публичных тарифах переключатель периодов меняет цены из backend, а
карусель листается стрелками и перетаскиванием мышью; при 3 и менее тарифах
стрелок нет. CTA карточки периода передаёт только `plan_id`/`period_id` в
`next`; после входа (в том числе через OAuth) `/subscription/manage` открывает
выбранный тариф и период из персонального каталога и получает цену через quote
без автопокупки; недоступный/некорректный выбор не подменяет тариф, `renew=1`
работает как раньше.

## Публичный SEO-слой

После сборки проверьте публичные и приватные сигналы индексации:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' https://vpn-dev.twentur.net/
curl -fsS https://vpn-dev.twentur.net/robots.txt
curl -fsS https://vpn-dev.twentur.net/sitemap.xml
curl -fsS https://vpn-dev.twentur.net/pricing | grep -o '<meta name="robots"[^>]*>'
curl -fsS https://vpn-dev.twentur.net/terms | grep -o '<meta name="robots"[^>]*>'
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' https://vpn-dev.twentur.net/faq
curl -fsS https://vpn-dev.twentur.net/login | grep -o '<meta name="robots"[^>]*>'
```

Ожидается: `/`, `/pricing`, `/terms`, `/privacy`, `/documents`, `/about` и
`/contacts` отвечают `200` без сессии; публичные страницы не содержат
`noindex`; `/documents/terms` и `/documents/privacy` отвечают `308` на
`/terms` и `/privacy`; `/faq` и `/news` без сессии отвечают `307` на
`/login?next=...`; `/login` содержит `noindex, follow`; кабинет, админка и
авторизованные `/faq`/`/news` — `noindex, nofollow`; `robots.txt` и
`sitemap.xml` не требуют сессии и не проходят через Turnstile. Дополнительно
проверьте, что sitemap содержит `/terms` и `/privacy` и не содержит
приватных URL, `/faq` и `/news`, а `/information?tab=faq` ведёт на `/faq`
(и без сессии — на `/login`). Проверка development не подтверждает production
deployment.

## Проверка конфигурации

`env-config.test.ts` проверяет обязательные значения, placeholders, boolean
и telemetry-флаги, диапазоны `FRONTEND_PORT`/`PORT`, backend URL, прежние пустые
defaults и отсутствие значений в диагностике. Тест исполняет также реальный
`next.config.mjs` и CLI `scripts/validate-env.mjs` в дочерних Node-процессах.
Сборка проверяет public/build-поля; startup проверяет runtime перед сервером.
`assets.test.ts` проверяет наличие локальных файлов из манифеста и заголовок
кэша `/assets/:path*`.

Для проверки Docker entrypoint соберите отдельный runner с теми же фиктивными
build-аргументами, затем запустите его с искусственным env. Не используйте
рабочий `.env` в fault injection. Неверные значения должны дать код `1` и
имя переменной до `Ready`. Корректный env должен запускать
сервер; health требует изолированный backend с `GET /api/health/ready`.

## Изоляция браузерных проверок

Браузер подключается к отдельному frontend с изолированным backend/mock,
фиктивными аккаунтами и отдельной сетью; без production env, общих volumes и
сети `ttxvpn-network`. Фиксированный `container_name` основного Compose не
позволяет считать смену project name достаточной изоляцией. Для временного
стенда используйте отдельные `docker run` с уникальными именами и портами.
Fault injection и любые изменения данных из сценариев ниже выполняются
только на таком стенде. Проверки OAuth/платежей с mock подтверждают UI и
контракты, но не настоящий OAuth, Siteverify, Telegram или зачисление платежа.
Реальные внешние интеграции проверяет оператор отдельным согласованным действием.
