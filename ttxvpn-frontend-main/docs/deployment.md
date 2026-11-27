# Запуск и деплой

Запуск frontend, совместимость с backend и ручное production-обновление.
Подготовка релизной передачи — в [релизах](releases.md).

## Оглавление

- [Штатный Docker-запуск](#штатный-docker-запуск)
- [Ручное production-обновление](#ручное-production-обновление)

## Штатный Docker-запуск

Frontend собирается в multi-stage образе Next.js `standalone` и запускается
непривилегированным пользователем. CDN-ассеты браузер загружает напрямую;
frontend не создаёт локальную копию.

Перед первой сборкой создайте `.env` из шаблона и замените все значения
`<REQUIRED>` (`NEXT_PUBLIC_SITE_URL`, `JWT_SECRET`); незаполненное значение
останавливает сборку или старт контейнера. Переменные и команды проверки — в
[конфигурации](configuration.md).

```bash
cp .env.example .env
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
Frontend не имеет базы данных и не использует CDN-cache volume. Ранее
созданный `cdn-cache` после пересоздания frontend не монтируется; Compose
данные volume автоматически не удаляет.

Внешний трафик обычно принимает NGINX, а контейнер frontend слушает только
локальный host port. Build нужен после изменения `NEXT_PUBLIC_*`.
Frontend readiness использует backend `/api/health/ready`; состояние Remnawave
проверяется отдельно backend-мониторингом и не должно выводить frontend из
балансировки.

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
`/opt/ttxvpn-backend/INFRA_SYNC.md`. До подтверждения флаг остаётся выключенным;
системный NGINX из frontend-сессии не изменяется.

OAuth browser binding включён независимо от этого флага и не требует
backend-релиза. Для отката multi-image достаточно выключить флаг и
пересоздать frontend; существующие `image_ids` продолжают отображаться.

### Совместимость с backend

До frontend должны быть доступны нужные backend-контракты и миграции; их
владелец подтверждает readiness, backup и безопасный порядок обновления.
Минимальные версии, переходы и ограничения отката собраны в
[матрице совместимости](backend-compatibility.md#минимальные-версии-frontend).

## Ручное production-обновление

Требуются Git, Docker, Docker Compose с `up --wait --wait-timeout` и curl.
Команды ниже выполняет оператор в **Bash**, в одной shell-сессии, после
публикации согласованного frontend-тега. Подготовка документов или push ветки
не означает публикацию релиза и не запускает production. Передача текущего
frontend `v2.4.1`, baseline и проверок — в [релизах](releases.md#frontend-v241).
Не подставляйте `main` вместо опубликованного тега.

Оператор вводит конкретный опубликованный тег и полный SHA из передачи;
фактическую версию работающего backend — из передачи его владельца (для перехода
через границу `v2.0.0` совместимые клиенты устанавливаются первыми). Для cisPay
нужен backend `v2.1.0`, до его установки методы cisPay не включаются. Для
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
публичный `display_name` и `payment_method_display`. Backend
обновляется первым, затем совместимые клиенты в общем окне; bot и другие
сервисы обновляются своими владельцами по их передачам. До начала
владелец backend подтверждает применённый набор миграций (`093`–`097`,
включая предшествующие), отсутствие pending/failed,
проверенный backup и совместимость отката. Миграции и восстановление БД
выполняются **только backend-владельцем по его runbook**. Здесь они не запускаются.
У frontend нет своих workers/БД; scheduler, bot и внешние зависимости
проверяются владельцами сервисов. Multi-image включается только после
выполнения [условий флага](#несколько-изображений-в-поддержке).

### Checkout, конфигурация и сборка

```bash
set -euo pipefail
cd /opt/ttxvpn-frontend
test "$(git rev-parse --show-toplevel)" = /opt/ttxvpn-frontend
test "$(git remote get-url origin)" = git@github.com:MXLXTXFF/ttxvpn-frontend.git
git status --short
test -z "$(git status --porcelain --untracked-files=all)"
# Inspect ignored local files too; .env and *_SYNC.md stay on this host.
git ls-files --others --ignored --exclude-standard
TARGET_TAG=v2.4.1
read -r -p 'Expected full frontend commit SHA: ' TARGET_SHA
[[ "$TARGET_SHA" =~ ^[0-9a-f]{40}$ ]]
read -r -p 'Confirmed backend version (without v): ' EXPECTED_BACKEND
[[ "$EXPECTED_BACKEND" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ "$EXPECTED_BACKEND" = 2.5.1 ]]
# 2.5.1 — опубликованный backend-релиз с commit b485c89 (schema head 097),
# подтверждённый передачей его владельца; для потомка сверяйтесь с ней.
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
владелец; при отсутствии подтверждения остановитесь до отката. CDN-volume
сохраняется. Соседние контейнеры, nginx и общие volumes не пересоздаются.

Необязательное наблюдение после всех проверок:

```bash
docker compose logs -f --tail 100 frontend
```

`Ctrl-C` завершает только просмотр логов.
