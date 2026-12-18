# Эксплуатация и диагностика

Статус frontend, startup-логи, готовность и диагностика соединения с backend.
Ручное production-обновление и откат описаны в [деплое](deployment.md#ручное-production-обновление).

## Диагностика

```bash
docker compose ps
docker compose logs --since 15m --tail 200 frontend
curl --fail --silent --show-error --connect-timeout 5 --max-time 10 http://127.0.0.1:53090/api/health/ready
```

Рестарт применяется только к своему подтверждённому dev-сервису либо оператором
по production runbook. После runtime env-изменений нужен recreate, а не restart:

```bash
docker compose restart frontend
docker compose build frontend
docker compose run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
docker compose up -d --no-build frontend
```

Healthcheck использует `/api/health/ready`, а не страницу `/login` или probe
внешних зависимостей: при глобальном Turnstile страницы могут редиректиться на
`/turnstile`, но это не должно влиять на статус готовности контейнера.

Проверка способов входа:

- на `/login` кнопка Telegram остаётся основной;
- доступные внешние способы входа сразу показаны под разделителем;
- отключённые или недоступные провайдеры не отображаются;
- нажатие на доступный провайдер начинает его OAuth-вход.

Проверка startup-отчёта версии:

```bash
docker compose logs frontend | grep version-report
```

## Отчёт о предупреждениях frontend

`src/lib/frontend-log-report.ts` устанавливается в Node-runtime из
`src/instrumentation.ts`. Он перехватывает только `console.warn`, очищает текст
от управляющих символов и похожих на секреты значений и раз в 5 минут отправляет
накопленные строки в backend `POST /api/system/errors` с заголовком
`X-Internal-Key`. Payload содержит `service: "frontend"`,
`warning_counts`, `warnings`, `window_started_at`, `window_ended_at` и
`dropped_lines`; warning-only отчёт допустим, прежний error-only контракт не
меняется. Backend пишет строки в `logs/frontend.log` с `service=frontend` и
включает их в дайджест ошибок.

Отправка выполняется только при настроенном `INTERNAL_API_KEY`, совпадающем с
backend. Без ключа отчёт пропускается с одной строкой
`[warning-report] INTERNAL_API_KEY is not configured`; при сетевой ошибке или
`5xx`/`429` буфер сохраняется до следующей попытки, а `4xx` (кроме `408`/`429`)
считается несовместимым отчётом и отбрасывается. Тело ограничено 2 МиБ, поэтому
большой буфер делится на несколько запросов; хранится до 5000 строк по 8000
символов. В отчёт не попадают тела запросов, cookie, заголовки авторизации,
токены и query-секреты.

Сетевые сбои при обращении к backend (`[backend-fetch]`, `[health-probe]` и
ошибки соединения `[version-report]`) пишутся в stdout на уровне `info` и не
входят в отчёт о предупреждениях: рестарт backend и повторное подключение SSE —
ожидаемые события, а его доступность контролируется владельцем сервиса и
отражается в `/api/health/ready` и `/503`. В отчёт попадают только
предупреждения приложения; строки transport по-прежнему видны в
`docker compose logs frontend`.

Проверка:

```bash
docker compose logs --since 1h frontend | grep -E "\[warning-report\]"
```

Строка `delivery failed` или `retrying later` означает, что backend временно
недоступен; `backend rejected warning report` — несовместимый ответ, который
frontend больше не повторяет.

## Номера ошибок

Ошибочные ответы backend содержат `X-Error-Number` (`E####`), а серверные логи —
поле `error_number`. Frontend прикрепляет номер к разобранному `detail`;
основные proxy, переупаковывающие ошибку, возвращают заголовок браузеру, а
формы оплаты, поддержки, промокода, quote и антишеринга дополнительно показывают
номер рядом с локализованным текстом. Отсутствующий или некорректный номер не
меняет прежнюю обработку ошибки.

Для диагностики проверьте заголовок в ответе и сопоставьте номер со
справочником backend `docs/error-codes.md`:

```bash
curl -sS -D - -o /dev/null http://127.0.0.1:53080/api/me
docker compose logs --since 1h frontend | grep -o "E[0-9]\{4\}" | sort | uniq -c
```

Первый запрос к backend без токена покажет только общий номер по HTTP-статусу;
точный номер появляется, когда backend сопоставил `detail` с конкретным кодом.

Frontend не использует Next.js Server Actions. Proxy отклоняет POST с маркером
`Next-Action`, а также POST к страницам (вне `/api/**`) с
`Content-Type: application/x-www-form-urlencoded` или `multipart/form-data` до
внутреннего resolver Next.js: Next.js передаёт такие запросы в обработчик
возможного Server Action и при отсутствии зарегистрированных действий может
писать в лог `Failed to find Server Action`. API-маршруты, включая форму выхода
и загрузки `multipart`, сохраняют штатную обработку:

```bash
curl -sS -o /dev/null -w "%{http_code}\n" \
  -X POST http://127.0.0.1:53090/login \
  -H 'Next-Action: invalid' \
  -H 'Content-Type: text/plain' \
  --data ''
curl -sS -o /dev/null -w "%{http_code}\n" \
  -X POST http://127.0.0.1:53090/login \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data 'a=b'
```

Ожидаемые ответы — `400`, новых строк `Failed to find Server Action` в логе
frontend нет; обычные POST-запросы к `/api/**` без маркера `Next-Action`
должны обрабатываться штатно.

Остановка frontend не должна ждать открытых SSE-потоков: при открытом кабинете
`docker compose stop frontend` завершается за 1–2 секунды с кодом `143`, а не
по SIGKILL (`137`) через 10 секунд. Обрыв SSE-потока при рестарте backend не
должен оставлять в логе frontend ошибок `failed to pipe response`:

```bash
docker inspect -f '{{.State.ExitCode}}' ttxvpn-frontend
docker compose logs --since 1h frontend | grep -c "failed to pipe response"
```

Прерванные клиентом переходы и prefetch (закрытие Mini App, уход со страницы,
пока она ждёт backend) не должны появляться в логе frontend как
`Error: The destination stream closed early.`:

```bash
docker compose logs --since 1h frontend | grep -c "destination stream closed early"
```

Проверка Turnstile после backend `v1.4.0`:

- открыть «Общие настройки → Cloudflare Turnstile» и убедиться, что Secret Key
  после сохранения не появляется в форме или ответах;
- проверить выключенный режим: обычные страницы и API работают без widget;
- включить `on_rate_limit`, получить `429` с challenge и убедиться, что после
  успешной проверки исходный запрос выполняется один раз;
- включить `always` в области `user_interface`, открыть `/login` без clearance,
  пройти проверку и убедиться, что возвращается исходный путь;
- проверить, что повторная отправка или просроченный token не создают бесконечный
  цикл запросов и widget сбрасывается;
- убедиться, что без активной проверки страница не запрашивает
  `challenges.cloudflare.com`: скрипт подключается только при появлении
  widget, а недоступность скрипта закрывает модалку проверки с возвратом
  исходного ответа backend;
- проверить production CSP: разрешены script/frame/connect-запросы к
  `https://challenges.cloudflare.com`.
- при включённом `always` проверить SSE `/api/cabinet/notifications/stream` и
  административные потоки: до подтверждения они возвращают `403` с challenge
  без ошибки Next.js в логах, после clearance подключение открывается с `200`.

`502` на auth обычно означает недоступный upstream backend. Контейнер,
который завершается при старте, следует проверить по обязательным env и логам.
Страница `/503` используется при недоступности backend.

Frontend ждёт заголовки ответа backend не дольше 15 секунд (GET: попытка
10 с и повтор на новом соединении 5 с), поэтому при зависшем соединении кабинет
переходит на `/503` примерно через 15 секунд. HTML-ответы `502`/`503`/`504`
от nginx на стороне backend тоже ведут на `/503`, а не на выход из аккаунта.
Причина каждого сбоя пишется одной строкой:

```bash
docker compose logs --since 1h frontend | grep -E "\[(backend-fetch|health-probe|version-report)\]"
```

Пример: `[backend-fetch] GET /api/me failed after 10003 ms (attempt 1/2,
retrying): TimeoutError Backend response timed out`. Коды `ECONNREFUSED`,
`ENOTFOUND`/`EAI_AGAIN`, `UND_ERR_CONNECT_TIMEOUT`, `UND_ERR_SOCKET`/
`ECONNRESET` и `HTTP 502 from reverse proxy` указывают соответственно на
остановленный backend, DNS, недоступный адрес, оборванное соединение и ответ
nginx без backend.

Соединения с backend держатся открытыми 30 секунд, а адрес backend кешируется
на 60 секунд, поэтому страницы не выполняют DNS-запрос при каждой загрузке.
Если обновить адрес не удалось, frontend до 10 минут использует прежний и пишет
строку `[backend-dns] lookup ... failed: EAI_AGAIN ...; reusing the address
resolved N s ago`. Повторяющиеся строки означают проблему с DNS на сервере
frontend. Параметры resolver в контейнере:

```bash
docker compose exec frontend grep options /etc/resolv.conf
docker compose logs --since 1h frontend | grep -c "\[backend-dns\]"
```

Ожидается `options timeout:5 attempts:10 ...`: потерянный DNS-запрос
повторяется через 0,5 с, а не через 2,5 с.



## Владение transport

`src/lib/api/backend-dispatcher.ts` передаёт process-wide undici `Agent` в
Node built-in `fetch` через `dispatcher`: backendFetch, health и version report
используют его совместно. Connection failure (`ECONNREFUSED`, `EHOSTUNREACH`,
connect timeout) сбрасывает DNS cache до повторного GET. `undici` закреплён
на bundled-версии Node 24 (`node -p process.versions.undici`), находится в
`serverExternalPackages`; версии обновляются вместе.

Ожидание 15 с ограничивает только заголовки ответа, не тело и SSE. Повтор GET
после timeout выполняется только если остаётся не меньше 5 с; после сетевой
ошибки — один раз на новом соединении. Multipart использует 60 с,
Bedolaga backup upload — 300 с, по backend nginx. Backend JSON 401/403,
`maintenance_active` и Turnstile передаются без замены. Каждый сбой попытки,
health или version report логируется без query, токенов, cookie, headers и
body. Отмена запроса браузером не логируется.

### TLS и постквантовый обмен ключами на DEV

10 декабря 2026 года запущенный frontend использовал Node.js 24.23.0,
OpenSSL 3.5.9, встроенный undici 7.30.2 и Next.js 16.4.6. Подключение Node
к `vpn-dev.twentur.net:443` с проверкой сертификата согласовало TLS 1.3,
`X25519MLKEM768`, `TLS_AES_256_GCM_SHA384`. Системный OpenSSL 3.5.10
подтвердил те же параметры и успешную проверку сертификата; принудительный
обычный X25519 также успешно подключился. Это проверка конкретной точки CDN,
а не гарантия всех клиентов, регионов или соединения CDN с origin.

В текущем DEV frontend обращается к backend по внутреннему HTTP, без TLS и
постквантовой защиты транспорта. Переход на TLS между сервисами и параметры
CDN/origin принадлежат инфраструктуре и требуют согласования; не отключайте
проверку сертификатов и не меняйте topology самостоятельно. JWT HS256 и общий
секрет остаются без изменений. ML-KEM защищает обмен ключами, а не подпись
сертификата; ML-DSA здесь не внедрён. AES-128 и старые дайджесты не обнаружены
как явно выбранные в исходном коде frontend; это не подтверждает настройки
внешних сервисов и библиотек. Принудительный AES-256 без проверки клиентов не
включён. Реальный вход, SSE и CDN → origin требуют отдельной живой проверки.
