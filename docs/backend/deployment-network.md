# Сеть деплоя и reverse proxy

Подключение frontend к backend на отдельных серверах, nginx, DNS Only и
Cloudflare proxy. Порядок запуска и обновления — в [основном runbook](deployment.md).

## Поток запросов

Frontend можно разместить на отдельном хосте. Рабочий поток должен выглядеть
так:

```text
Browser → frontend reverse proxy/Next.js → backend API → PostgreSQL
```

Пользователь не обращается к backend напрямую. Frontend server-side proxy должен
перезаписывать и передавать backend заголовки `X-Forwarded-For` и `X-Real-IP`,
а также сохранять `X-Forwarded-Proto` и `X-Forwarded-Host`. Нельзя без проверки
проксировать значения этих заголовков, полученные от браузера.

На backend-сервере в `.env` задайте IP/CIDR исходящего соединения frontend в
`TRUSTED_PROXY_NETWORKS`. Если между серверами есть NAT, укажите адрес, который
фактически видит backend. Если перед контейнером стоит nginx, сохраните также
частные диапазоны Docker (значение из `.env.example`). Forwarded-заголовки
разбирает приложение по этому списку; при отсутствии доверия backend сохраняет
адрес peer.

`ALLOWED_ORIGINS` остаётся настройкой для прямых browser → backend клиентов.
При обычном same-origin frontend proxy CORS не участвует в пользовательском
запросе. Bot также может быть на отдельном сервере и использует тот же
`INTERNAL_API_KEY`.

### nginx на backend-сервере

Эталонная конфигурация: [examples/nginx-backend.conf.example](examples/nginx-backend.conf.example).
Замените `203.0.113.10/32` исходящим IP frontend-сервера и пути к
сертификату, затем выполните `nginx -t && systemctl reload nginx`. Не включайте
`real_ip_header` и `set_real_ip_from`: адрес клиента по цепочке разбирает
backend. Firewall пропускает TCP 80 и 443 от всех: webhooks платёжных систем и
Telegram приходят со своих адресов. `BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS`
должен быть больше `keepalive_timeout` в upstream nginx (по умолчанию 75
против 60 с), иначе nginx может отправить запрос в соединение, которое
Uvicorn уже закрывает, и вернуть `502`.

nginx передаёт `X-Twentur-Client-Context` (контекст Telegram Mini App) только
от адресов из `geo $ttxvpn_context_source`. Docker-шлюз nginx входит в
`TRUSTED_PROXY_NETWORKS`, поэтому любой, кто обращается к nginx напрямую,
иначе считался бы доверенным источником и мог бы заявить контекст Mini App,
чтобы обойти Turnstile в режиме `always`.

Запросы `/api/branding/qr` содержат URL подписки или оплаты в query-строке.
Эталонная конфигурация отключает для них `access_log`; frontend-сервер с
собственным nginx должен сделать то же самое. Backend дополнительно редактирует
эту query-строку в access-логах Uvicorn.

Frontend подключается к backend одним из двух способов.

### Напрямую (DNS Only)

Запись backend-домена в DNS указывает на сам сервер. Так работает production
`api-vpn.twentur.net` с 2026-09-28.

1. Сертификат выпущен публичным CA (например, Let's Encrypt) и продлевается
   без Cloudflare. `Cloudflare Origin CA` без proxy не принимают ни frontend,
   ни webhooks.
2. `.env` backend: `CLOUDFLARE_PROXY_ENABLED=false`. Со значением `true`
   backend доверяет `CF-Connecting-IP` от любого адреса Cloudflare, а запрос из
   Cloudflare Workers приходит с этих адресов и может подменить IP клиента;
   кроме того, запуск зависит от доступности `www.cloudflare.com`.
3. В `geo $ttxvpn_context_source` только IP frontend.

IP сервера публичен и не защищён от DDoS на уровне сети; лимиты запросов и
Turnstile backend продолжают работать.

### Через Cloudflare proxy

Запись backend-домена проксируется Cloudflare (оранжевое облако).

1. `.env` backend: `CLOUDFLARE_PROXY_ENABLED=true`. Backend загружает
   официальные IPv4/IPv6 ranges Cloudflare при старте; при их изменении нужен
   перезапуск. Frontend остаётся в `TRUSTED_PROXY_NETWORKS`, потому что
   `CF-Connecting-IP` в этой схеме содержит адрес frontend-сервера, а IP
   пользователя приходит в цепочке `X-Forwarded-For`.
2. Диапазоны Cloudflare для nginx; раскомментируйте `include` в
   `geo $ttxvpn_context_source`. Backend принимает контекст Mini App через
   Cloudflare, только если перед Cloudflare в цепочке стоит IP frontend.
   Диапазоны обновляйте той же командой:

   ```bash
   install -d -m 755 /etc/nginx/ttxvpn
   { curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6; } | awk 'NF {print $1" 1;"}' > /etc/nginx/ttxvpn/cloudflare-ips.geo
   ```

3. Порядок переключения с DNS Only: `CLOUDFLARE_PROXY_ENABLED=true` и
   перезапуск backend, файл диапазонов и reload nginx, затем оранжевое облако.
   Обратно: серое облако, затем `false` и перезапуск.

Frontend в России: домашние и мобильные провайдеры блокируют подключения к
Cloudflare, поэтому пользовательский домен frontend не проксируется через
Cloudflare. Облачные хостинги обычно пропускают подключения и к Cloudflare, и к
Hetzner, но перед включением proxy проверьте путь с frontend-сервера.

DNS на frontend-сервере в России. С DNS-резолверами Cloudflare (`1.1.1.1`,
`1.0.0.1`) запросы периодически терялись: поиск адреса backend занимал 2,5 с
(повтор musl в Alpine-контейнере frontend), изредка 5 с с ошибкой
`EAI_AGAIN`, после которой frontend показывает `/503`. Смена резолверов на
`77.88.8.8`, `77.88.8.1`, `8.8.8.8` уменьшила число сбоев, но не убрала их.
Надёжное решение — закрепить адрес backend в контейнере frontend файлом
`docker-compose.override.yml` в каталоге frontend (Compose читает его
автоматически, `git checkout <tag>` его не трогает):

```yaml
services:
  frontend:
    extra_hosts:
      - "api-vpn.twentur.net:ORIGIN_IP"
```

После `docker compose up -d frontend` проверьте
`docker exec ttxvpn-frontend grep api-vpn /etc/hosts`. При смене IP
backend-сервера этот файл нужно обновить. С закреплённым адресом на
production 2026-09-29 за 13 часов наблюдения задержек DNS не было, p95
нового соединения снизился с ~380 до ~87 мс.

### Диагностика с frontend-сервера

Тридцать запросов тем же Node.js, что и frontend, с паузами, после которых
соединение открывается заново:

```bash
docker exec ttxvpn-frontend node -e 'const u="https://api-vpn.twentur.net/api/health/ready";(async()=>{for(let i=1;i<=30;i++){const t=Date.now();try{const r=await fetch(u,{signal:AbortSignal.timeout(20000)});await r.arrayBuffer();console.log(i,r.status,Date.now()-t+"ms")}catch(e){console.log(i,"ERR",e.cause?.code||e.name,Date.now()-t+"ms")}await new Promise(r=>setTimeout(r,i%3?300:6000))}})()'
```

Ожидаются строки `200`; новое соединение занимает около 100 мс, повторное
около 25 мс. Строка `ERR` показывает код сетевой ошибки
(`UND_ERR_CONNECT_TIMEOUT`, `ECONNRESET`, `EAI_AGAIN` и т. п.).

Десять запросов документа (~12 КБ) по одному соединению выявляют обрыв
соединения после первых килобайт: при нём вывод останавливается, и curl
завершается по `--max-time`. Ожидаются десять строк `200` и `connects=1` в
первой.

```bash
URL=https://api-vpn.twentur.net/api/information/documents/terms
curl -s --max-time 30 -w '%{stderr}%{http_code} connects=%{num_connects} bytes=%{size_download} t=%{time_total}\n' $(for i in $(seq 10); do printf '%s ' "$URL"; done) > /dev/null
```
