# Запуск и деплой

Запуск frontend, совместимость с backend и ручное production-обновление.
Подготовка релизной передачи — в [релизах](releases.md).

> **Текущая процедура монорепозитория.** Единый запуск, изоляция и cutover
> описаны в [корневом деплое](../deployment.md), версии и update tracking — в
> [релизах и обновлениях](../releases.md). Разделы ниже сохранены как
> исторический runbook отдельного frontend-репозитория (эпоха `v2.5.0`); их
> команды `docker compose` из каталога сервиса и 40-символьные SHA-1 проверки
> **не являются действующей инструкцией** и не должны выполняться в
> монорепозитории. Старые SHA-1 значения в исторических командах не
> переписываются.
>
> Проверка текущего checkout монорепозитория:
>
> ```bash
> cd /opt/ttxvpn
> test "$(git rev-parse --show-toplevel)" = /opt/ttxvpn
> test "$(git remote get-url origin)" = https://github.com/MXLXTXFF/ttxvpn.git
> test "$(git rev-parse --show-object-format)" = sha256
> read -r -p 'Expected full monorepo commit SHA (64 hex): ' TARGET_SHA
> [[ "$TARGET_SHA" =~ ^[0-9a-f]{64}$ ]]
> test "$(git rev-parse "$TARGET_SHA^{commit}")" = "$TARGET_SHA"
> python3 scripts/release/version.py --check
> docker compose config --quiet
> ```

## Оглавление

- [Штатный Docker-запуск](#штатный-docker-запуск)
- [Ручное production-обновление](#ручное-production-обновление)

## Штатный Docker-запуск

> Не выполнять в монорепозитории: `docker-compose.yml` сервиса удалён при
> консолидации Stage 05. Действующая инструкция — [корневой деплой](../deployment.md).

Frontend собирается в multi-stage образе Next.js `standalone` и запускается
непривилегированным пользователем. Иконки и шрифты входят в образ из
`public/assets` и отдаются тем же frontend-сервисом; отдельный CDN не нужен.

Перед первой сборкой создайте `.env` из шаблона и замените все значения
`<REQUIRED>` (`NEXT_PUBLIC_SITE_URL`, `JWT_SECRET`); незаполненное значение
останавливает сборку или старт контейнера. Переменные и команды проверки — в
[конфигурации](configuration.md).

```bash
install -m 600 .env.example .env
grep -n '=<[A-Z0-9_]*>$' .env | cut -d= -f1
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
docker compose build frontend
docker compose run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
docker compose up -d --no-build --wait --wait-timeout 120 frontend
docker compose ps frontend
docker compose exec -T frontend node -e "fetch('http://127.0.0.1:3000/api/health/ready', {signal: AbortSignal.timeout(5000)}).then(async r => { if (!r.ok || (await r.json()).ok !== true) process.exit(1) })"
```

Образ собирается под именем `ttxvpn-frontend`; прежний
`ttxvpn-frontend-frontend` сохраняйте до завершения проверки и окна отката.
Команды выше предполагают заполненный `.env` и уже готовый backend;
`docker compose config --quiet` проверяет Compose без вывода секретов.
Frontend не имеет базы данных и не использует отдельный volume для ассетов.
Ранее созданный `cdn-cache` больше не монтируется; Compose данные volume
автоматически не удаляет.

Внешний трафик обычно принимает NGINX, а контейнер frontend слушает только
локальный host port. Build нужен после изменения `NEXT_PUBLIC_*`.
Frontend readiness использует backend `/api/health/ready`; состояние Remnawave
проверяется отдельно backend-мониторингом и не должно выводить frontend из
балансировки.

### Маршрутизация `/api` на edge

Основная схема: браузер обращается только к frontend, а весь `/api/**` на
`vpn.twentur.com` идёт в frontend-контейнер (`127.0.0.1:53090`). Frontend
сам вызывает backend server-side по `BACKEND_INTERNAL_URL` из `.env`; браузер
backend-host не знает. Все browser auth-маршруты находятся под `/api/auth/**`:
`/api/auth/telegram/login`, `/api/auth/telegram/callback`,
`/api/auth/{provider}/login`, `/api/auth/{provider}/callback`,
`/api/auth/login-code` и `/api/auth/telegram/webapp`.

Старые `/api/auth/login` и `/auth/**` удалены. Безопасный порядок перехода:

1. Edge должен отправлять весь `/api/**` во frontend.
2. Задеплоить совместимый билд с каноническими маршрутами и старыми
   алиасами (`6ea1329`), проверить `/api/auth/telegram/callback` → `307
   /login?error=generic`, убедиться, что текущий вход работает.
3. Зарегистрировать новые `/api/auth/**` URI в BotFather и консолях
   Google/Yandex/Discord/GitHub.
4. Перевести backend на единый builder из `BACKEND-20261205-002`: задать
   `OAUTH_REDIRECT_BASE_URL=https://<frontend-origin>` (только origin) либо
   первый HTTPS-origin в `ALLOWED_ORIGINS`, убрать
   `TELEGRAM_OIDC_REDIRECT_URI` и `EXTERNAL_AUTH_REDIRECT_BASE_URL`,
   перезапустить backend в тихое окно и проверить канонический вход.
5. Только после этого деплоить билд с удалёнными старыми маршрутами и
   повторить проверки. Прямой запрос к удалённому `/auth/...` или
   `/api/auth/login` теперь попадает в proxy и получает `307` на
   `/login?next=...`, а не обслуживается auth-маршрутом.

Если two-step деплой невозможен, старые маршруты нужно оставить ещё на один
релиз; удалять их одновременно с переключением backend/provider настроек
нельзя.

Платёжные webhook — отдельный входящий поток. Их `webhook_base_url` должен
указывать на backend-host (`https://api-vpn.twentur.net` или внутренний
backend), а не на `vpn.twentur.com`: иначе провайдер попадёт в frontend и
получит `404`. Если webhook обязан идти через frontend-origin, используйте
split-схему ниже; одновременно «весь `/api` в frontend» и webhook на том же
origin несовместимы.

Основной NGINX: общие proxy-настройки держите на уровне `server`, чтобы их
наследовали все locations.

```nginx
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Host $host;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_connect_timeout 10s;
proxy_read_timeout 3600s;
proxy_send_timeout 60s;
proxy_buffering off;
proxy_request_buffering off;
proxy_cache off;

# QR query strings contain subscription/payment URLs; never log them.
location ^~ /api/branding/qr {
    access_log off;
    proxy_pass http://ttxvpn-frontend;
}

location / {
    proxy_pass http://ttxvpn-frontend;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
}
```

Для `Upgrade` нужен `map $http_upgrade $connection_upgrade` в `http {}`;
если WebSocket не используется, можно оставить `Connection ""` и убрать
`Upgrade`.

Проверки:

```bash
test "$(curl -fsS https://<frontend>/api/health/ready)" = '{"ok":true}'
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' \
  'https://<frontend>/api/auth/telegram/callback'
# 307 .../login?error=generic; 307 на /login?next=... означает срабатывание proxy
curl -sS -D - -o /dev/null \
  'https://<frontend>/api/auth/telegram/login?terms_accepted=true' \
  | grep -i '^set-cookie: __Host-ttx_oauth_'
# при Turnstile always init может дать 403 без cookie; тогда доказательство — callback 307
curl -fsS https://<backend-host>/api/version | grep '"backend"'
# QR query (subscription/payment URL) must never reach the edge access log
curl -sS -o /dev/null 'https://<frontend>/api/branding/qr?data=secret&theme=dark'
grep -c secret <edge-access-log>   # expected 0; normal API requests stay logged
```

Перед проверкой журнала примените конфигурацию (`nginx -t` и reload) и
убедитесь, что `<edge-access-log>` — журнал именно этого vhost. Исторические
строки с URL подписки обрабатываются по действующей политике хранения и
ротации.

`/api/version`, `/api/auth/providers`, `/api/health/live` и платёжные webhook
проверяются на backend-host, не на frontend-origin.

Если `webhook_base_url` всё же указывает на frontend-origin, используйте split:

```nginx
# Common proxy headers/timeouts are defined at server level as in the main
# example above. Loopback ports are used directly to keep this snippet
# copy-paste safe without extra upstream declarations.
location ^~ /api/auth/                   { proxy_pass http://127.0.0.1:53090; }
location ^~ /api/cabinet/                { proxy_pass http://127.0.0.1:53090; }
location =  /api/health                  { proxy_pass http://127.0.0.1:53090; }
location =  /api/health/ready            { proxy_pass http://127.0.0.1:53090; }
location =  /api/information/visibility  { proxy_pass http://127.0.0.1:53090; }
location ^~ /api/information/media/      { proxy_pass http://127.0.0.1:53090; }
location =  /api/maintenance             { proxy_pass http://127.0.0.1:53090; }
location ^~ /api/security/               { proxy_pass http://127.0.0.1:53090; }
location ^~ /api/branding/               { proxy_pass http://127.0.0.1:53090; }
location ^~ /api/branding/qr             { access_log off; proxy_pass http://127.0.0.1:53090; }
location =  /api/auth/providers          { proxy_pass http://127.0.0.1:53080; }
location =  /api/system/pitr-config      { return 404; }
location /api/                           { proxy_pass http://127.0.0.1:53080; }
```

Fallback напрямую в backend app обходит защиты backend nginx: PITR-эндпоинт
закрыт явной локацией выше, а лимиты загрузок заданы `client_max_body_size`.
Если нужен полный набор backend-защит, направьте fallback в backend nginx, а
не в app-порт.

[Пример frontend NGINX](examples/nginx-frontend.conf.example) содержит основную
схему; split добавляйте только при webhook на frontend-origin. Не отправляйте
BFF-маршруты в backend и не отправляйте платёжные webhook во frontend.

### Несколько изображений в поддержке

`SUPPORT_MULTI_IMAGE_ENABLED` по умолчанию выключен: пользователи и
администраторы отправляют одно изображение прежним полем `image`. После
релиза backend с миграцией `080` включите `SUPPORT_MULTI_IMAGE_ENABLED=true`
в локальном `.env` frontend и пересоздайте контейнер командой
`docker compose up -d`. Флаг читается во время выполнения; повторная
сборка не нужна. Новые загрузки используют повторяемое поле `images`.

Десять файлов по 10 MiB требуют запаса под multipart framing: Next Proxy
допускает `110mb`; frontend ingress и backend proxy должны допускать
не менее `110m`. [Пример frontend NGINX](examples/nginx-frontend.conf.example)
содержит этот лимит. Backend выпустил миграции `080`–`084` в `v1.14.0`;
его актуальный nginx-пример содержит отдельный support location с `110m`
при общем лимите `12m`. Наличие примера не подтверждает реальный ingress.

Фактические frontend/backend ingress и применённую миграцию подтверждают их
владельцы до включения флага. Ранее зафиксированный frontend-лимит `100m`
требует повторной проверки; текущая конфигурация удалённого ingress здесь не
проверена. Запрос подтверждения хранится в
`/opt/ttxvpn-backend/INFRA_SYNC.md` (read-only legacy contract). До подтверждения флаг остаётся выключенным;
системный NGINX из frontend-сессии не изменяется.

OAuth browser binding включён независимо от этого флага и не требует
backend-релиза. Для отката multi-image достаточно выключить флаг и
пересоздать frontend; существующие `image_ids` продолжают отображаться.

### Совместимость с backend

До frontend должны быть доступны нужные backend-контракты и миграции; их
владелец подтверждает readiness, backup и безопасный порядок обновления.
Минимальные версии, переходы и ограничения отката собраны в
[матрице совместимости](backend-compatibility.md#минимальные-версии-frontend).

### OAuth, bot и порядок обновления

Browser callbacks остаются каноническими:
`https://{domain}/api/auth/{provider}/callback`. Backend формирует их из
`OAUTH_REDIRECT_BASE_URL`, если переменная заполнена, иначе из первого
HTTPS-origin в `ALLOWED_ORIGINS`. Значение `OAUTH_REDIRECT_BASE_URL` — только
origin, без `/api` и без пути. `TELEGRAM_OIDC_REDIRECT_URI` и
`EXTERNAL_AUTH_REDIRECT_BASE_URL` выводятся из эксплуатации; контракт
записан в `BACKEND_SYNC.md` (`BACKEND-20261205-002`).

Telegram и остальные OAuth credentials задаются только в БД через админку;
backend не импортирует их из env и не использует env fallback. Пока Telegram
OAuth не настроен, на `/login` доступен вход по коду для всех пользователей.
После настройки frontend проверяет доступность `oauth.telegram.org` и
показывает OAuth либо код.

Порядок согласованного выката:

1. **Backend.** Проверить `OAUTH_REDIRECT_BASE_URL`/`ALLOWED_ORIGINS`,
   миграции (при наличии), `BOT_TOKEN`, `INTERNAL_API_KEY`, `OWNER_ID`.
   Backend не стартует без этих трёх обязательных значений. Его
   `/api/health/ready` остаётся `503`, пока не получен первый свежий
   heartbeat бота; после первого heartbeat падение бота не делает backend
   unready, но ломает code-login и вызывает алерт.
2. **Bot.** Задеплоить версию, которая отправляет heartbeat и обрабатывает
   `/start login{CODE}` до terms-gate и обычного start-flow
   (`BOT-20261205-001`). Bot `2.3.2` принимает только основной формат и
   отклоняет `login_` и остальные `login*`-payload; уже показанные старые
   QR/ссылки после обновления не подтверждаются, а остаток их TTL (до
   10 минут) — максимальный срок, когда такие ссылки ещё могут встретиться
   у пользователя. Дождаться `ready` backend и проверить code-login.
3. **Frontend.** Собирать после доступности backend/bot контрактов. До
   подтверждения реального сценария QR-автоподтверждение на production не
   включать: кнопка кода может оставаться, но вход по `/start login{CODE}`
   должен быть проверен на DEV.
4. **Provider consoles.** BotFather Web Login и консоли
   Google/Yandex/Discord/GitHub должны содержать точные canonical URI
   `https://{domain}/api/auth/{provider}/callback`. После обновления
   выполнить контрольный вход через OAuth и code-login.

Production выполняет оператор. Frontend readiness проверяется после backend
и bot; если backend отвечает `503 starting`, frontend тоже не готов.

## Ручное production-обновление

> Ниже сохранена процедура отдельного frontend-репозитория с SHA-1 checkout,
> отдельным тегом frontend и сервисным Compose. Это исторический контекст
> совместимости, а не инструкция монорепозитория. Для текущего проекта
> используйте [релизы и обновления](../releases.md) и
> [Stage 07 checklist](../deployment.md#обновление-и-переключение-stage-07).

Требуются Git, Docker, Docker Compose с `up --wait --wait-timeout` и curl.
Команды ниже выполняет оператор в **Bash**, в одной shell-сессии, после
публикации согласованного frontend-тега. Подготовка документов или push ветки
не означает публикацию релиза и не запускает production. Передача текущего
frontend `v2.5.0`, baseline и проверок — в [релизах](releases.md#frontend-v250).
Не подставляйте `main` вместо опубликованного тега.

Оператор вводит конкретный опубликованный тег и полный SHA из передачи;
фактическую версию работающего backend — из передачи его владельца (для перехода
через границу `v2.0.0` совместимые клиенты устанавливаются первыми). Для cisPay
нужен backend `v2.1.0`, до его установки методы cisPay не включаются. Для Anore
нужен backend commit `2a9a43fd249c20bb116c41a768f894c4902d1d87`
(схема `108`) или его потомок; backend устанавливается первым, а ключи Anore
включаются только после контрольной оплаты. Для
полного брендирования нужен backend-релиз с commits
`02aa0261aa6a0d4abaae816e9236b87e858eec1c` и
`3222965660d385d42c585028c5f4b80a8077e888` или их потомком и миграцией `089`;
перед frontend должны быть подтверждены его
публикация, deploy и успешная проверка API владельцем backend. Точная разбивка
скидки quote требует backend с commit `fab74927bdc308c85709f9189a9d55cf1d204481`
или его потомком. Frontend `v2.4.0` и `v2.4.1` требуют backend `v2.5.1`
(`4afdc885cac50cd7fa63efe1dee6af69d3cb5d1f`, патч к `v2.5.0`
`97d11d2d644f2c9da43f721425354958a1a948cf`) с миграциями `093`–`097`,
schema head `097`: канонические ключи `card_mir` и `cispay/crypto`,
публичный `display_name` и `payment_method_display`. Для `v2.5.0` нужен
backend-релиз с контрактами `FRONTEND-20261214-001` и
`FRONTEND-20261212-001/002/003`, а также возможностями `v2.4.1..v2.5.0`
(публичный SEO-сайт, брендинг, Telegram-вход, подарки, Anore, локации по
сквадам, резервное копирование). Точный tag/SHA, schema head, набор миграций
(в рабочем дереве backend присутствуют `115`–`122`), отсутствие
pending/failed, проверенный backup и совместимость отката подтверждает
владелец backend. На старом backend `v2.5.0` сохраняет прежние возможности и
общую обработку ошибок, но новые контракты требуют его обновления. Backend
обновляется первым, затем совместимые клиенты в общем окне; bot и другие
сервисы обновляются своими владельцами по их передачам. Миграции и
восстановление БД выполняются **только backend-владельцем по его runbook**.
Здесь они не запускаются.
У frontend нет своих workers/БД; scheduler, bot и внешние зависимости
проверяются владельцами сервисов. Multi-image включается только после
выполнения [условий флага](#несколько-изображений-в-поддержке).

### Checkout, конфигурация и сборка

```bash
set -euo pipefail
cd /opt/ttxvpn-frontend
test "$(git rev-parse --show-toplevel)" = /opt/ttxvpn-frontend
test "$(git remote get-url origin)" = https://github.com/MXLXTXFF/ttxvpn-frontend.git
git status --short
test -z "$(git status --porcelain --untracked-files=all)"
# Inspect ignored local files too; .env and *_SYNC.md stay on this host.
git ls-files --others --ignored --exclude-standard
TARGET_TAG=v2.5.0
read -r -p 'Expected full frontend commit SHA: ' TARGET_SHA
[[ "$TARGET_SHA" =~ ^[0-9a-f]{40}$ ]]
read -r -p 'Confirmed backend version (without v): ' EXPECTED_BACKEND
[[ "$EXPECTED_BACKEND" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
# Версия backend — из передачи его владельца; для v2.5.0 нужен релиз с
# контрактами FRONTEND-20261214-001 и FRONTEND-20261212-001/002/003.
# Не подставляйте прежнюю 2.5.1: она не содержит новых возможностей.
PREVIOUS_SHA=$(git rev-parse HEAD)
PREVIOUS_CONTAINER=$(docker compose ps -q frontend)
test -n "$PREVIOUS_CONTAINER"
PREVIOUS_IMAGE_REF=$(docker compose config --images frontend)
PREVIOUS_IMAGE=$(docker inspect -f '{{.Image}}' "$PREVIOUS_CONTAINER")
ROLLBACK_IMAGE="ttxvpn-frontend:rollback-$(date -u +%Y%m%dT%H%M%SZ)"
docker image tag "$PREVIOUS_IMAGE" "$ROLLBACK_IMAGE"
RECOVERY_DIR=$(mktemp -d "$PWD/.env.recovery.XXXXXX")
chmod 700 "$RECOVERY_DIR"
cp -p .env "$RECOVERY_DIR/frontend.env"
printf '%s\n' "$PREVIOUS_SHA" "$PREVIOUS_IMAGE" "$ROLLBACK_IMAGE" "$PREVIOUS_IMAGE_REF" > "$RECOVERY_DIR/revisions"
git fetch --no-tags origin "refs/tags/$TARGET_TAG:refs/tags/$TARGET_TAG"
test "$(git rev-parse "$TARGET_TAG^{commit}")" = "$TARGET_SHA"
git switch --detach "$TARGET_SHA"
test "$(git rev-parse HEAD)" = "$TARGET_SHA"
docker network inspect ttxvpn-network >/dev/null
docker compose config --quiet
docker compose build frontend
TARGET_VERSION=${TARGET_TAG#v}
test "$(docker run --rm --network none --entrypoint node ttxvpn-frontend -p "require('./package.json').version")" = "$TARGET_VERSION"
docker compose run --rm --no-deps --entrypoint node frontend scripts/validate-env.mjs
```

До checkout сопоставьте прежнюю передачу с запущенным image ID:
SHA каталога сам по себе не доказывает SHA работающего образа. Для отката
сохраняется именно image ID процесса, не прежнее содержимое mutable tag.
Ожидается чистый checkout, существующая общая сеть, совпадение tag → SHA и
версии package, код `0` у config/build/preflight. Примените необходимые
[изменения env](configuration.md#переход-с-прежней-валидации) **до** сборки;
backup содержит прежний env, не публикуйте его. Если меняются build-поля,
соберите образ заново. Для старого тега, ещё не содержащего `validate-env.mjs`,
сначала сверяйтесь с runbook именно этого релиза; текущий сценарий рассчитан
на теги с новым preflight. При любой ошибке остановитесь: работающий контейнер
до следующего блока не меняется. Git checkout уже может быть новым.

### Запуск и конечные проверки

```bash
DEPLOY_STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ)
docker compose up -d --no-build --no-deps --wait --wait-timeout 120 frontend
CONTAINER=$(docker compose ps -q frontend)
test -n "$CONTAINER"
test "$(docker inspect -f '{{.State.Health.Status}}' "$CONTAINER")" = healthy
RESTARTS=$(docker inspect -f '{{.RestartCount}}' "$CONTAINER")
docker compose exec -T -e EXPECTED_FRONTEND="$TARGET_VERSION" \
  -e EXPECTED_BACKEND="$EXPECTED_BACKEND" frontend node --input-type=module <<'JS'
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
assert.equal(JSON.parse(readFileSync('package.json')).version, process.env.EXPECTED_FRONTEND);
const backend = process.env.BACKEND_INTERNAL_URL ?? 'http://backend:8080';
async function check(url, validate) {
  const r = await fetch(url, { signal: AbortSignal.timeout(5000), cache: 'no-store' });
  assert.equal(r.status, 200);
  assert.ok(validate(await r.json()));
}
await check(`${backend}/api/health/live`, b => b.status === 'alive');
await check(`${backend}/api/health/ready`, b => b.status === 'ready');
await check(`${backend}/api/version`, b => b.backend === process.env.EXPECTED_BACKEND);
await check('http://127.0.0.1:3000/api/health/ready', b => b.ok === true);
await check('http://127.0.0.1:3000/api/maintenance?lang=ru', b => b.active === false);
console.log('frontend/backend versions, live/ready and safe API read: OK');
JS
# Public ingress uses the runtime origin without exporting .env into Bash.
PUBLIC_ORIGIN=$(docker compose exec -T frontend node -p 'new URL(process.env.NEXT_PUBLIC_SITE_URL).origin')
curl --fail --silent --show-error --connect-timeout 5 --max-time 10 \
  "$PUBLIC_ORIGIN/api/health/ready" | \
  docker compose exec -T frontend node -e "let s=''; process.stdin.on('data',d=>s+=d); process.stdin.on('end',()=>{if(JSON.parse(s).ok!==true)process.exit(1)})"
sleep 10
test "$(docker compose ps -q frontend)" = "$CONTAINER"
test "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" = true
test "$(docker inspect -f '{{.State.Health.Status}}' "$CONTAINER")" = healthy
test "$(docker inspect -f '{{.RestartCount}}' "$CONTAINER")" = "$RESTARTS"
docker compose logs --since "$DEPLOY_STARTED" --tail 200 frontend
```

Ожидается HTTP `200`, backend `alive`/`ready`, точные версии, frontend
`{"ok":true}`, безопасное чтение maintenance без секретов и без изменения
данных. `active=true` требует отдельного решения оператора:
автоматически выключать обслуживание нельзя. У frontend нет отдельного
`/api/health/live`; его процесс подтверждают состояние контейнера и успешный
HTTP-запрос, а явная live-проба относится к backend. Alias `/api/health`
защищён сессией, для проверки используйте публичный `/api/health/ready`.
Remnawave degradation проверяется владельцем backend отдельно и не подменяет ready.

Изучите последние логи до признания обновления успешным: новые configuration,
auth, transport errors, crash/restart, failed version report или отсутствующие
ассеты требуют остановки и диагностики. При настроенном `INTERNAL_API_KEY`
ожидается `[version-report] frontend <version> reported`; без ключа допустим
документированный skip, версия подтверждается из самого контейнера. Mock-тест
не заменяет реальные OAuth/платёжные интеграции, в production их здесь не запускают.

### Остановка и откат

Ошибка build/preflight оставляет старый процесс работающим. Ошибка `up --wait`
может оставить новый нездоровый контейнер: не продолжайте обновление зависимых
сервисов. Сохранённые `PREVIOUS_SHA`, `ROLLBACK_IMAGE` и `RECOVERY_DIR` нужны
для отката; не удаляйте старый образ до окончания окна наблюдения.

После подтверждения владельцем backend совместимости прежнего frontend с
текущим API/схемой оператор в той же Bash-сессии выполняет. Перед восстановлением
`.env` убедитесь, что после обновления не было отдельных правок или ротации
секретов: backup не должен затереть их. При расхождении остановитесь и согласуйте
нужный env; не восстанавливайте его автоматически:

```bash
test -z "$(git status --porcelain --untracked-files=all)"
git switch --detach "$PREVIOUS_SHA"
# Restore the previous env only if it changed for this deployment.
cp -p "$RECOVERY_DIR/frontend.env" .env
docker image tag "$ROLLBACK_IMAGE" "$PREVIOUS_IMAGE_REF"
docker compose config --quiet
docker compose up -d --no-build --no-deps --wait --wait-timeout 120 frontend
docker compose logs --since 5m --tail 200 frontend
```

Повторите конечные проверки с прежней frontend-версией и фактической
backend-версией. Схема backend не откатывается от `git switch` frontend;
несовместимые API (UUID, ID 2328pay) требуют согласованного отката backend.
После установки backend `v2.0.0` не возвращайте frontend на `v1.15.1` или
старше: их форма проверяет удалённое поле в ответе сохранения. Для такого
отката сначала нужен согласованный откат backend до `v1.17.1` его владельцем.
Frontend `v2.0.0` можно оставить при откате backend до `v1.17.1`.
Backup БД, downgrade и последствия восстановления данных определяет его
владелец; при отсутствии подтверждения остановитесь до отката. Локальные
ассеты входят в образ, отдельного volume нет. Соседние контейнеры, nginx и
общие volumes не пересоздаются.

Необязательное наблюдение после всех проверок:

```bash
docker compose logs -f --tail 100 frontend
```

`Ctrl-C` завершает только просмотр логов.
