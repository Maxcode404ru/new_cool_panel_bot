# Безопасность и секреты

Владельцы секретов, границы передачи, доступ и ротация. Полные параметры
переменных окружения находятся в [конфигурации](configuration.md), а правила
авторизации и запросов — в [архитектуре](architecture.md).

## Владение секретами

| Данные | Владелец и хранение | Передача и ротация |
|---|---|---|
| `JWT_SECRET` | Runtime `.env` frontend и backend; общий ключ подписи/проверки сессий и OAuth browser binding | Хранить только на серверах; менять согласованно, затем пользователи входят заново |
| `INTERNAL_API_KEY` | Runtime `.env` frontend и backend; необязательный ключ отчётов версии и предупреждений frontend | Передаётся только между сервисами в `X-Internal-Key`; синхронно заменить на обоих сервисах |
| Ключи Telegram, S3, OpenID, платежей, Remnawave и updates | Backend, в его хранилище интеграций | Менять через соответствующие backend-настройки; frontend формы передают только изменённые значения |
| Пароль архива резервного копирования | Backend, write-only; исходные архивы шифруются 7z AES-256 | Генерируется в браузере Web Crypto и отправляется только изменённым; прежние пароли нужны для старых архивов |
| Cloudflare Turnstile Secret Key | Backend | Используется при server-side Siteverify и не передаётся frontend |
| Сессионные, OAuth binding и Turnstile clearance cookies | Браузер пользователя; владелец проверки — frontend/backend по назначению | `HttpOnly`; не читать из клиентского JavaScript и не помещать в логи или отчёты |

Файл `.env` хранится локально на соответствующем сервере. Он исключён из Git
и Docker build context; `.env.example` содержит только безопасные имена и
placeholder-значения. Реальные значения не копируют в документацию,
тестовые данные, образы, issue/PR или диагностические артефакты.

## Границы передачи

- `NEXT_PUBLIC_*` встраивается в клиентскую сборку. `NEXT_PUBLIC_SITE_URL`
  не должен содержать userinfo; build/runtime-проверка отклоняет username и
  password. `INTERNAL_API_KEY` и `JWT_SECRET` остаются runtime-only.
- Браузер вызывает same-origin `/api/**`. Frontend передаёт backend Bearer и
  `X-Internal-Key` только server-side. Raw browser forwarded headers не
  доверяются; детали request context описаны в [архитектуре](architecture.md).
- Секретные поля админки не возвращаются из GET: backend отдаёт только
  configured-флаги. Frontend держит парольное поле вне React state,
  отправляет только изменённое значение и очищает его после запроса. Полный
  UI-контракт — в [настройках админки](admin-settings.md#write-only-секреты).
- Диагностика показывает имена переменных и ограничения, но не значения.
  Логи не должны содержать секреты, cookie, bearer-токены или заголовки
  авторизации; команды диагностики см. в [эксплуатации](operations.md).

## Ротация и восстановление доступа

- При смене `JWT_SECRET` обновите frontend и backend согласованно. Текущие
  session JWT и OAuth binding cookies, подписанные старым ключом, перестанут
  проходить проверку; пользователям потребуется новая сессия.
- При смене `INTERNAL_API_KEY` синхронно обновите runtime-конфигурацию обоих
  сервисов. Без совпадения ключей frontend пропускает или не проходит отчёт
  версии и отчёт предупреждений; остальные пользовательские запросы используют
  отдельную session-авторизацию.
- Смена backend-owned integration credentials выполняется владельцем
  backend. Frontend не хранит копию, не показывает прежнее значение и не
  управляет его восстановлением. Провайдерские требования описаны в
  [настройках админки](admin-settings.md) и [контрактах оплат](payment-providers.md).

После изменения runtime-секрета пересоздайте затронутый сервис по
[runbook деплоя](deployment.md); не передавайте значение через shell history,
логи или чат.


## Передача IP клиента

Frontend передаёт backend-у `X-Forwarded-For` и `X-Real-IP` только из
request-контекста, который Next middleware получает от внешнего edge. Сырые
клиентские значения этих заголовков удаляются перед внутренним запросом, а
`X-Forwarded-Proto` и `X-Forwarded-Host` нормализуются и сохраняются для
публичного контекста. Вызовы без browser request не получают искусственный IP.

Внешний NGINX должен перезаписывать forwarded-заголовки, а не добавлять к ним
значения браузера. Используйте пример
[`nginx-frontend.conf.example`](examples/nginx-frontend.conf.example); ключевая часть —
`proxy_set_header X-Forwarded-For $remote_addr`. Если перед NGINX есть ещё один
доверенный балансировщик, сначала настройте `real_ip` только для его сетей.
Backend должен доверять forwarded-заголовкам только от egress-сети frontend
через `TRUSTED_PROXY_NETWORKS`; прямой доступ к backend не должен считаться
доверенным proxy-источником.

## Cloudflare Turnstile

Frontend поддерживает backend-контракт Turnstile начиная с backend `v1.4.0`.
Публичные запросы к widget и server-side Siteverify проходят через frontend
proxy; Secret Key хранится только в backend. Для режима `always` frontend
перенаправляет страницу на `/turnstile`, а для `on_rate_limit` открывает
проверку после ответа backend с challenge-полями. Скрипт Cloudflare
подключается не в корневом layout, а по требованию при появлении widget; при
недоступности скрипта модалка проверки закрывается, и браузер получает
исходный ответ backend.

После успешной проверки backend clearance сохраняется во frontend как
HttpOnly-cookie и автоматически передаётся только server-side proxy. Вручную
добавлять clearance-заголовки в browser requests нельзя.

Telegram MiniApp получает отдельный подписанный `client_context` в session JWT.
Frontend не принимает одноимённый browser header: server-side proxy проверяет
подпись сессии и только затем передаёт backend `X-Twentur-Client-Context`.
Настройка `telegram_mini_app_enabled=false` отключает только `always` challenge
для этого контекста, но не отключает обычное ограничение частоты запросов и не
убирает captcha challenge после сброса рейт-лимита.
Переключатель и signed MiniApp context поддерживаются backend начиная с
`v1.4.0`; при недоступной конфигурации frontend использует безопасное значение
по умолчанию `false`.
