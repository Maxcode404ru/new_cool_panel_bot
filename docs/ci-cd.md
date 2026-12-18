# CI/CD, GHCR и ручной DEV-деплой

Единственный авторитетный runbook по проверке изменений (GitHub Actions), приватным образам GHCR, неизменяемой идентичности сборки, кандидатному manifest и ручному одноразовому DEV-деплою через CLI. GitHub Actions остаётся CI-only и не подключается к серверу. Публичный релиз `v1.0.0` не выпускается, PROD этим документом не управляется и остаётся полностью ручным.

## Оглавление

- [Состояния и границы](#состояния-и-границы)
- [GitHub Actions: workflow](#github-actions-workflow)
- [SHA-256 идентичность](#sha-256-идентичность)
- [Реестр GHCR](#реестр-ghcr)
- [Кандидатный manifest](#кандидатный-manifest)
- [Ручной DEV-деплой](#ручной-dev-деплой)
- [Доступ к Git и GitHub](#доступ-к-git-и-github)
- [Ручные операции](#ручные-операции)
- [Backup, restore proof и схема](#backup-restore-proof-и-схема)
- [Rollback](#rollback)
- [Operator handoff](#operator-handoff)
- [Диагностика](#диагностика)
- [Историческая справка](#историческая-справка)
- [Ресурсы и стоимость](#ресурсы-и-стоимость)

## Состояния и границы

| Состояние | Что доказывает | Чего не доказывает |
|---|---|---|
| Исходники в `main` | Код опубликован | Ничего о сборке и runtime |
| Успешный CI run | Проверки прошли для точного `head_sha` | Что образы собраны и развёрнуты |
| Образ в GHCR с digest | Точный неизменяемый артефакт существует | Что он прошёл smoke и допущен |
| Кандидатный manifest (artifact) | Финальный job связал exact run и digest'ы после всех gates | Что DEV обновлён |
| DEV dry-run (`--plan`) | Candidate валиден и план вычислен | Что выполнена запись |
| One-shot `--once` | Один контролируемый переход выполнен | Что автоматизация включена навсегда |
| Повторный `--once` | Здоровье backend/frontend проверено, кандидат уже установлен (`no-op`) | Новую выкладку |

Push не считается деплоем, успешный CI не считается live-приёмкой. CI, сборка/публикация образов, GHCR pull, backup/restore, rollout и no-op различаются явно.

## GitHub Actions: workflow

Единственный orchestrating workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml). Он не содержит серверного деплоя, SSH-подключений, deployment jobs и environment.

- Триггеры: `push` в `main` и `pull_request` (только проверки). Ручной `workflow_dispatch`, `workflow_run` и `pull_request_target` не используются.
- `permissions: {}` на верхнем уровне; каждая job объявляет минимальные права. `packages: write` есть только у `images`, и только для push в `main`.
- Только GitHub-hosted `ubuntu-latest`; self-hosted runners на DEV/PROD не используются.
- `concurrency: ci-${{ github.ref }}`; для pull request предыдущий run отменяется, для push - нет: отмена посреди публикации недопустима.
- Ровно восемь jobs: `verify`, `backend`, `backup`, `frontend`, `bot`, `security`, `images`, `manifest`. Любая попытка вернуть job деплоя, environment, SSH-раннер или DEV-секреты блокируется `scripts/security/check_workflows.py` и тестами workflow.
- Path-фильтров нет: docs-only изменение проходит тот же обязательный gate, а не обходит его. `images`/`manifest` выполняются для любого push в `main`, поэтому и docs-only push собирает и проверяет образы этого SHA; отдельного no-deploy ярлыка по diff нет.

### Граф jobs

```text
verify (identity, history, config, workflows, deploy tests)
  ├── backend   (PostgreSQL 18, полный pytest)
  ├── backup    (два одноразовых PostgreSQL, backup/restore)
  ├── frontend  (npm ci, unit tests, build, tsc)
  ├── bot       (network-none suite)
  └── security  (secret scan, dependency audit, workflow rules)
        └── images   (только push main: build -> scan -> publish -> smoke)
              └── manifest (только push main: candidate artifact)
```

`images` и `manifest` требуют успеха предыдущих jobs через `needs`. На pull request, fork, тегах, других ветках и ручном запуске публикация образов и manifest не выполняются.

### Обязательные проверки

`verify`:

- полный SHA-256 identity: `git rev-parse HEAD == GITHUB_SHA`, ровно 64 lowercase hex, object format `sha256`;
- `git fsck --full` на полном клоне;
- checksum двух карт истории и `scripts/history/verify-sha256-map.py --repo .` (checkpoint prefix и ancestry);
- `scripts/release/version.py --check` и тесты version/env инструментов;
- `scripts/env/check-compose-env.py`, `docker compose ... config --quiet`, полная проверка изолированного manifest через `scripts/env/test-stack.py`;
- единственный head миграций `128`;
- `git diff --check`, отсутствие `.env` в build contexts;
- `scripts/security/check_workflows.py` (pinning, permissions, запрещённые триггеры, CI-only без deploy jobs/environments/SSH, запрет секретов вне push/main-gated step env, неотменяемая concurrency);
- `scripts/deployment/test_deploy.py`, `test_candidate_manifest.py`, `test_smoke.py`, `test_publish_image.py`.

`backend`: полный suite на одноразовом PostgreSQL 18 в `compose.performance.yml`, без retries. Два skip - backup-тесты, которым нужна вторая БД; они обязательны в отдельном job `backup` (`compose.backup-test.yml`).

`frontend`: `npm ci`, `npm test`, production build с синтетическими public-значениями, затем `tsc --noEmit`.

`bot`: test target образа, `--network none`, docs/шаблон read-only; в `images` кандидат бота собирается из `target: runtime` (как в Compose), а не из test-стадии.

`security`: gitleaks (полная история, redacted, pinned image digest), `pip-audit` для backend/bot, `npm audit --package-lock-only --audit-level=high`, проверка workflow. Ошибка сканера или недоступность базы - это FAIL, не PASS; «0 vulnerabilities» не заявляется, если сканер/база недоступны.

`images`: сборка точных образов, Trivy scan (`CRITICAL,HIGH`, только исправимые), публикация digest'ов, smoke опубликованных digest'ов на изолированном стеке. Только после этого `manifest`.

### Секреты и зависимости

Secret scan - gitleaks с default-правилами по всей истории (redacted, pinned image digest). `.gitleaks.toml` освобождает только два подтверждённых исторических false positive: синтетический тестовый ключ `2328-invoice-api-key-test` в старом `services/backend/backend/tests/test_pay2328_invoice.py` (commit `ca7fb61e...`) и прозу документации о категориях ключей в `services/backend/AGENT.md` (commit `c8ce3acd...`). Остальные коммиты сканируются обычными правилами.

Зависимости Python закреплены точными версиями в `services/backend/requirements.txt` и `services/bot/requirements.txt`; frontend использует `package-lock.json`. Подтверждённо уязвимые зависимости обновляются минимальными совместимыми стабильными версиями отдельным изменением с повторным сканированием. `scripts/security/dependency_audit.py` сверяет отчёты `pip-audit` с точным `scripts/security/audit-baseline.json`: новый ID, новая версия или устаревшая запись блокируют CI, ошибка сканера - FAIL, не PASS. После Stage 09C baseline пуст: Pillow `13.0.0`, PyJWT `2.15.0`, pytest `9.0.3` (с совместимым pytest-asyncio `1.4.0`) и aiohttp `3.14.4` закрыли все 76 записей Stage 09; `npm audit` frontend - 0 находок. `PYSEC-2026-4146` (PyJWT options-dict mutation) затрагивает `2.11.0`–`2.13.0` и закрыт в `2.14.0+`; в `2.15.0` все актуальные advisory закрыты. Это не утверждение о будущем отсутствии уязвимостей.

Trivy (`CRITICAL,HIGH`, только исправимые) сканирует пять итоговых образов. `scripts/security/image_scan.py` сверяет отчёт с `scripts/security/image-scan-baseline.json`: новая пара `(service, package, version, ID)` блокирует публикацию; устаревшие записи печатаются предупреждением и не блокируют публикацию, но сводка отдельно показывает matched/stale/new, а baseline обновляется отдельным reviewed изменением. После Stage 09C baseline пуст: все пять образов дали 0 fixed HIGH/CRITICAL находок при Trivy `0.77.0` и базе от 2026-12-18. В Stage 09B исходные 212 записей содержали 74 устаревших в database/pgbackrest; повторное сканирование выявило также 9 новых записей busybox `CVE-2026-124747`, закрытых обновлением Alpine-пакетов. Ошибка сканера или недоступность базы Trivy - FAIL, не PASS. SBOM не публикуется.

### Остаточные риски и решения до релиза

- `pip-audit` backend/bot и fixed-only Trivy для пяти итоговых образов после обновлений: 0 находок. `setuptools` в Python-образах не установлен: прежняя находка происходила из вендоренного SBOM-файла `pip/_vendor/bom.cdx.json`; в Stage 09C `pip` удалён из итоговых образов как ненужный build-tool, поэтому ложная запись ушла вместе с ним.
- Node/npm: `tar` `7.5.22` входил в npm CLI `11.21.3` образа `node:24-alpine` (не в зависимости приложения). Исправленного npm CLI с `tar` 8.x нет (npm `12.2.3` также несёт `tar` `7.5.22`), поэтому npm/npx удалены из финального runner-слоя frontend; runtime использует только Node. Build-стадии `deps`/`builder` по-прежнему используют официальный `node:24-alpine` с npm только во время сборки и не публикуются.
- Python-образы: обновлены точечно системные `login.defs`/`passwd` (`1:4.17.4-2` → `1:4.17.5-0+deb13u1`) из Debian security. В Debian 13.8 остаются HIGH-находки без исправления в Trivy DB (backend 16 уникальных advisory/58 пар пакетов, bot 13/49; общие 13): `CVE-2025-69720`, `CVE-2026-119373`, `CVE-2026-119374`, `CVE-2026-119379`, `CVE-2026-119586`, `CVE-2026-16742`, `CVE-2026-54369`, `CVE-2026-76642`, `CVE-2026-78408`, `CVE-2026-78409`, `CVE-2026-78410`, `CVE-2026-91094`, `CVE-2026-9538`; дополнительно backend: `CVE-2026-137717`, `CVE-2026-14266`, `CVE-2026-48095`. Исправлений у поставщика пока нет (`affected`/`fix_deferred`); компенсация - непривилегированный uid 1000, отсутствие публичных сервисов ОС и минимальный runtime-периметр. До релиза владельцу нужно решение: принять риск и обновить базовый слой после выхода Debian-патчей.
- PostgreSQL/pgBackRest: Alpine busybox обновлён до `1.38.0-r13`, gosu `1.20` пересобран из проверенного официального исходника с Go `1.27.5` (вместо встроенного Go `1.24.6`); fixed-only HIGH/CRITICAL и unfixed HIGH/CRITICAL - 0. Единственная LOW-находка `CVE-2026-39824` (`golang.org/x/sys` v0.1.0, Windows-код) не входит в HIGH/CRITICAL scope и не используется на Linux.
- Наблюдаемый `valkey/valkey:9-alpine` digest `sha256:ae04a502...` (не пересобирается и не пересоздаётся в app rollout) содержит `CVE-2026-124747` busybox `1.38.0-r9` с исправлением в `1.38.0-r12`; более нового официального digest на 2026-12-18 нет. Это отдельное инфраструктурное окно/решение владельца, не часть обновления приложений.

### Защита ветки и environment

Правило защиты ветки `main` (обязательные checks, запрет force-push, review для PR) не применялось; это отдельное решение владельца. GitHub environment `dev` и связанные с ним переменные/секреты, если они существуют, workflow больше не использует; они не удаляются без отдельного поручения владельца. Идея отдельного ограниченного `ttxvpn-dev-deploy` вынесена в [RoadMap](roadmap.md).

### Pinned actions

Действия закреплены полным commit SHA action-репозитория с комментарием версии. Action-репозитории GitHub остаются SHA-1 - это их формат, а не ошибка нашего проекта.

| Action | Версия |
|---|---|
| `actions/checkout` | v7.0.1 |
| `actions/setup-python` | v7.1.0 |
| `actions/setup-node` | v7.2.0 |
| `actions/upload-artifact` | v7.0.2 |
| `docker/setup-buildx-action` | v4.4.1 |
| `docker/login-action` | v4.8.0 |
| `docker/build-push-action` | v7.4.0 |
| `aquasecurity/trivy-action` | v0.36.0 (Trivy v0.77.0) |

Точные SHA - в workflow. Новые действия добавляются только с проверенным полным SHA.

## SHA-256 идентичность

- Монорепозиторий использует Git object format `sha256`: identity - полный 64-символьный lowercase hex SHA. Сокращение недопустимо для идентичности; локальные rollback-теги и каталоги backup используют 12-hex префикс только как метку, не как идентичность.
- `GITHUB_SHA`, `git rev-parse HEAD`, OCI label `org.opencontainers.image.revision`, manifest и проверки используют одно полное значение. Сокращение до 40 hex запрещено.
- `actions/checkout` поддерживает SHA-256 репозитории с v6.0.3+; выбран проверенный v7.0.1. Успешный probe Stage 03A (`MXLXTXFF/ttxvpn-sha256-probe`, run `49860565652`) - доказательство совместимости probe, а не замена проверке основного repo ID `1498528414`.
- `org.opencontainers.image.version=v1.0.0` - версия проекта, не доказательство свежести; для идентичности нужен полный revision.
- `org.opencontainers.image.source=https://github.com/MXLXTXFF/ttxvpn`.

## Реестр GHCR

Namespace: `ghcr.io/mxlxtxff/`.

| Package | Назначение |
|---|---|
| `ttxvpn-backend` | backend; scheduler переиспользует тот же digest (тот же Dockerfile/context, различие только в Compose command) |
| `ttxvpn-bot` | bot |
| `ttxvpn-frontend` | frontend, отдельный DEV flavor |
| `ttxvpn-database` | PostgreSQL 18 + PITR scripts |
| `ttxvpn-pgbackrest` | pgBackRest и планировщик PITR |

Правила:

- Все packages private; потребители тянут их read-only, доступ привязан к репозиторию `MXLXTXFF/ttxvpn` (repository ID `1498528414`). Публикация выполняется только из workflow.
- Публикация из workflow использует `GITHUB_TOKEN` с `packages: write`; PAT в workflow не передаётся.
- Публичный `valkey/valkey` и `aiogram/telegram-bot-api` не дублируются в GHCR. Только фактический digest Valkey фиксируется в manifest как `observed`; `telegram-bot-api` не входит в manifest и включается лишь профилем `local-bot-api`.
- Тег неизменяемый: `git-<64hex>`; frontend DEV flavor: `git-<64hex>-dev`; rerun попытки: суффикс `-r<run_attempt>`. Существующий тег никогда не перезаписывается: guard проверяет отсутствие тега непосредственно перед push и падает при конфликте.
- `latest` не используется как источник deploy; ретег `v1.0.0` не создаётся.
- Ручной `--plan`/`--once` на DEV принимает только временный токен через stdin (`--token-stdin`) с необходимыми read-правами (Actions API, artifacts и private packages); токен не передаётся аргументом процесса, не пишется в постоянные файлы, а временный `DOCKER_CONFIG` создаётся с `0700` и удаляется на выходах.
- Отказ доступа (`denied`/`permission_denied`) не выдаётся за отсутствие пакета. Read-only Git Deploy Key доступ к GHCR packages не даёт; для pull нужна отдельная авторизация учётной записи, запускающей `deploy.py`.

## Кандидатный manifest

Создаётся только финальным доверенным job `manifest` после успешных `images` (включая smoke точных digest'ов). Схема: [`scripts/deployment/candidate_manifest.py`](../scripts/deployment/candidate_manifest.py).

Содержит: schema version, canonical repository (ID/name/HTTPS URL), полный commit SHA, branch, версию `1.0.0`, DB head `128`, checksum миграций, workflow file/run ID/run attempt, architecture, public config flavor и fingerprint (без секретов), точный mapping service → allowlisted `registry/image@sha256:digest`, observed infrastructure digest, флаги tests/smoke/provenance, UTC timestamp.

DEV fingerprint строго фиксирован: `flavor=dev`, `site_url=https://vpn-dev.twentur.net`, `bot_username=TTXVPNDEVbot`, `telemetry_disabled=1`, `disable_csp=false` и вычисленный SHA-256 fingerprint. Manifest с другим flavor/именем бота/сайтом или изменённым fingerprint отклоняется.

Artifact: `ttxvpn-candidate-<64hex>-<run_id>-<run_attempt>`, retention 30 дней, скачивается только из exact run этого репозитория. Manifest не коммитится обратно в `main`.

Отклоняются: malformed JSON, лишние/недостающие services или ключи, чужой repository ID/имя, неполный SHA, отсутствующий/неверный digest, mutable tag, foreign host/path, public config mismatch, expired/stale artifact, failed checks, scheduler с другим digest, изменённый Valkey ref, лишние/неожиданные файлы в zip и архивы сверх лимита.

## Ручной DEV-деплой

Реализация: `scripts/deployment/deploy.py` (выбор завершённого успешного run, strict manifest, plan/execute, host lock, state, backup/restore, no-op health, rollback), `scripts/deployment/candidate_manifest.py` (схема). Одноразовый серверный SSH-обработчик и GitHub Actions job автодеплоя удалены в Stage 09C; их идея отложена в [RoadMap](roadmap.md).

Один цикл ручного CLI:

1. **Выбор run.** Команда `--plan`/`--once` проверяет через GitHub API repository ID, workflow ID/path/name, `push` в `main`, head repository, полный 64-hex SHA, `completed/success` и выбирает последнюю успешную попытку для текущего `origin/main`. PR, fork, чужие run/commit, незавершённые и неуспешные попытки отклоняются.
2. **Удалённый main.** `origin/main` читается через HTTPS API при выборе и непосредственно перед остановкой сервисов (или перед rollout, если писатели не обновляются). Устаревший кандидат отклоняется до мутации; после начала окна приоритет у безопасного завершения/восстановления.
3. **Artifact и manifest.** Для exact run выбирается единственный unexpired artifact с точным именем и ID, проверяются срок (`expires_at`) и SHA-256 `digest` по API, затем SHA-256 скачанного zip, ровно один `candidate.json`, схема, migrations checksum/head `128`, DEV fingerprint и allowlisted digests. Содержимое artifact - только данные; shell/compose/env из него не исполняются.
4. **Trusted checkout и план.** Root-owned clean checkout `/opt/ttxvpn` должен быть на `main`, совпадать с exact commit кандидата, иметь HTTPS push URL `https://github.com/MXLXTXFF/ttxvpn.git` и SSH fetch URL `git@github-ttxvpn:MXLXTXFF/ttxvpn.git` (alias на read-only ключ `~/.ssh/ttxvpn-deploy`); `deploy.py` не делает `git reset --hard` и не меняет рабочее дерево. Снимается runtime snapshot и строится read-only план; обновляются только `backend`/`scheduler` (парой), `bot`, `frontend` при изменении digest. Инфраструктура (PostgreSQL, Valkey, pgBackRest) не пересоздаётся.
5. **Сеть до окна.** Временный Docker config `0700`, логин GHCR по `--password-stdin`, pull точных digest'ов, проверка architecture/OCI revision/version/source и точного digest; временный config удаляется. Проверяются preflight 124 до окна, manifest `.env` public values (включая `NEXT_PUBLIC_BOT_USERNAME`), лимиты и отсутствие незавершённых операций.
6. **Окно.** Сохраняются rollback-образы/теги, останавливаются только запланированные writers (scheduler → backend → bot), повторно проверяются схема `128`, pending-операции и preflight 124 после остановки писателей, снимается свежий backup (`pg_dump -Fc` + globals, `0600/0700`) и проверяется restore на одноразовом PostgreSQL 18 с `--network none`, схемой и агрегатами. `docker compose up --no-deps --no-build --pull never` выполняется по одному digest; проверяются backend live/ready и heartbeat бота, frontend ready, scheduler, публичная DEV-страница и ссылка `https://t.me/TTXVPNDEVbot`.
7. **Post-checks.** Версия `1.0.0`, схема `128`, фактические digest'ы запланированных сервисов, неизменность контейнеров инфраструктуры и незапланированных app-сервисов по ID/состоянию, Redis policy, агрегаты пользователей/платежей, отсутствие рестартов и `ERROR` в bounded-окне логов; spool обязан совпадать, если был пуст (для непустого сохраняется after-hash). Только после этого пишется `last_successful`.
8. **Провал/rollback.** При безопасном отказе до записи успеха возвращаются записанные прежние совместимые образы; перед остановкой и запуском rollback-образов проверяются схема `128` и отсутствие pending-операций, иначе состояние помечается `unsafe` без дальнейших изменений. БД автоматически не восстанавливается. Неясные побочные эффекты помечают state `unsafe` и блокируют повтор до решения владельца. Возврат к схеме `127` запрещён.
9. **Повтор.** Тот же artifact/commit проверяет здоровье backend liveness и frontend readiness без повторной выкладки (`no-op`) и не меняет прежний успешный rollout. Сохранённые `hold`/`unsafe` не сбрасываются.

Защищённые локальные файлы:

- `/opt/ttxvpn/.deploy/config.json` (0600 root) - конфигурация без секретов; пример: [`scripts/deployment/config.example.json`](../scripts/deployment/config.example.json);
- `/opt/ttxvpn/.deploy/state/` (0700 root, ignored, вне build contexts и публичных mounts) - `state.json`, lock, generated overrides, `backups/<commit12>/`;
- `/opt/ttxvpn/.deploy/logs/deploy.log` (0600 root) - безопасный вывод последнего запуска без секретов.

При последующих push доверенные локальные скрипты, Compose, конфигурация и миграции берутся из root-owned clean checkout `/opt/ttxvpn`: уполномоченный оператор (по отдельному решению владельца разовую выкладку DEV может выполнять агент) заранее обновляет его fast-forward до exact commit кандидата, а deploy проверяет clean `main`, точное равенство HEAD коммиту и неизменность tracked-файлов (без `reset --hard` и без изменения рабочего дерева). Несовместимые изменения инфраструктуры или миграций требуют отдельной ручной процедуры; deploy не пересоздаёт инфраструктуру.

## Доступ к Git и GitHub

Git fetch/pull выполняется по SSH через alias `github-ttxvpn` и существующий read-only Deploy Key `~/.ssh/ttxvpn-deploy`; push в `MXLXTXFF/ttxvpn` выполняется только по HTTPS `https://github.com/MXLXTXFF/ttxvpn.git`. Ключ `ttxvpn-deploy` не даёт доступа к приватным GHCR packages и не является ключом входа на DEV. Не меняйте права Deploy Key, не перемещайте закрытый ключ, не выводите секреты и значения токенов. Для GitHub API и GHCR pull используется существующая авторизация учётной записи, запускающей `deploy.py`, с read-доступом к Actions/artifacts и private packages; отсутствие доступа является блокером, а не поводом ослабить проверки или собрать локальную замену.

## Ручные операции

```bash
sudo python3 scripts/deployment/deploy.py --status --config /opt/ttxvpn/.deploy/config.json
sudo python3 scripts/deployment/deploy.py --plan --token-stdin --config /opt/ttxvpn/.deploy/config.json
sudo python3 scripts/deployment/deploy.py --once --token-stdin --config /opt/ttxvpn/.deploy/config.json
sudo python3 scripts/deployment/deploy.py --rollback --config /opt/ttxvpn/.deploy/config.json
sudo python3 scripts/deployment/deploy.py --resolve-unsafe --reason "..." --config /opt/ttxvpn/.deploy/config.json
```

Для `--plan`/`--once` оператор передаёт краткоживущий токен только через stdin (`--token-stdin`), без аргументов, постоянных файлов, истории shell и печати; токену нужны read-доступ к Actions/artifacts репозитория и private GHCR packages (временный Docker config `0700` удаляется). `--status`, `--rollback`, `--resolve-unsafe` токен не требуют. `--plan` не изменяет deployment state и ничего не перезапускает (может создать каталог state/lock). Коды: `0` успех/no-op, `2` отказ или провал с безопасным состоянием, `4` unsafe/hold - требуется решение владельца. `--once` - один цикл под host lock. `--rollback` возвращает записанные прежние app-образы (immutable local rollback-теги, проверка image ID и health) только при схеме `128` и отсутствии pending-операций, ставит деплой на hold; при неудаче сохраняет hold+unsafe; решение о restore БД принимает оператор. `--resolve-unsafe` доступен только после ручной проверки стека и данных и требует причину.

## Backup, restore proof и схема

- Ручной deploy не меняет миграции: manifest обязан нести exact checksum миграционных файлов и head `128`; расхождение блокирует окно.
- Перед переходом с обновлением writers обязателен свежий реальный backup в `/opt/ttxvpn/.deploy/state/backups/<commit12>/` (0700/0600) и restore proof на одноразовом PostgreSQL 18: revision и агрегаты совпадают; реальные credentials на восстановленную БД не попадают.
- `preflight_migration_124.py` выполняется до окна и повторно после остановки писателей; коды 1/2 блокируют, 0 на схеме 128 - N/A.
- После новых записей или платежей автоматический restore/downgrade запрещён. Нужен оператор, backup и сверка данных.
- Существующий PGDATA `/var/lib/postgresql/18/docker` и external volume `ttxvpn_postgres_data_pg18` не меняются.

## Rollback

1. Code-only rollback допустим только к образу, совместимому со схемой `128`, и при безопасном состоянии (нет новых платежей/side effects).
2. Автоматический rollback выполняется deploy-инструментом при провале rollout health gate до записи `last_successful` и только при схеме `128`/нулевых pending; результат фиксируется в `last_failed`. Отказ health gate на no-op (повтор того же успешного artifact) не является rollout: state полностью сохраняется, `last_poll` не обновляется, `last_successful` остаётся прежним; команда завершается кодом 2.
3. Если схема/данные неоднозначны: остановить автоматизацию, сохранить данные, не запускать второй scheduler/poller, вызвать владельца. Restore БД - только ручное решение оператора.
4. Не откатываться на Stage 07 schema 127.
5. Rollback-образы Stage 07/08/09A и их теги сохраняются; старые локальные backup/state не удаляются вслепую.

## Operator handoff

Открытые внешние пункты Stage 08 сохраняются и не снимаются: DEV test accounts user/staff/admin для authenticated smoke; sandbox creds/official test setup для Heleket/Platega/Moxin/2328 Pay/cisPay/Anore/RollyPay/Stars; GitHub release token приложения (write-only admin settings, отдельно от CI/deploy); S3/PITR dedicated test prefix; Remnawave mutation acceptance только на изолированных test profiles; edge subscription URL access-log redaction; Moxin callback; PQC/CDN; HTTP/2/default nginx page/multi-image ingress; INFRA volumes; TTXWEB cross-linking. Без owner credentials - `PENDING_OPERATOR`/`BLOCKED_EXTERNAL` с точным сценарием и критериями.

Для ручного обновления DEV нужен краткоживущий токен с `actions:read`/`contents:read` и `packages:read` (или GITHUB_TOKEN успешного run), переданный через stdin. Возврат автоматического `ttxvpn-dev-deploy` не входит в текущий workflow и описан в [RoadMap](roadmap.md).

## Диагностика

- CI: `gh run list --workflow .github/workflows/ci.yml`, `gh run view <id> --log-failed`.
- GHCR: `docker buildx imagetools inspect ghcr.io/mxlxtxff/<package>:<tag>`; ошибка `denied`/`permission_denied` - это permission, не отсутствие пакета.
- Deploy state: `python3 scripts/deployment/deploy.py --status --config /opt/ttxvpn/.deploy/config.json`, файл `/opt/ttxvpn/.deploy/state/state.json`, безопасный лог `/opt/ttxvpn/.deploy/logs/deploy.log`.
- State `unsafe` или `in_progress` после падения: не запускать повторно; проверить `docker compose ps`, схему, журналы, затем решить rollback/resume.
- Секреты не печатать: логи redacted; token values никогда не передаются в чат, артефакты или постоянные файлы (временный Docker config удаляется).

## Историческая справка

В Stage 09 ранее рассматривался локальный systemd timer с постоянными root PAT; шаблоны `scripts/deployment/systemd/` удалены в Stage 09B, таймер не устанавливался. В Stage 09B был добавлен выключенный job `deploy-dev` и ограниченный SSH-обработчик `ssh_protocol.py`/`ssh_entry.py`/`ssh_runner.py`; в Stage 09C job и серверные части удалены из CI, идея отложена в [RoadMap](roadmap.md). Environment `dev` и переменная `TTXVPN_DEV_DEPLOY_ENABLED` в workflow не используются; существующие настройки GitHub не удаляются без отдельного поручения владельца. PROD остаётся ручным.

## Ресурсы и стоимость

- GitHub-hosted runners: минуты расходуются из квоты private-репозитория; фактический balance/квота через доступный API не подтверждены. Оценка одного push-run: backend ~25 мин, images ~20 мин, остальные ~15 мин.
- Кешируются только npm-зависимости (lockfile); секреты и runtime `.env` не кешируются и не попадают в artifacts.
- GHCR storage: пять небольших private packages на один candidate; старые кандидаты удаляются владельцем отдельно (удаление пакетов требует согласования).
- DEV: deploy использует существующие контейнеры/тома; дополнительный idle PVC не создаётся; состояние и backup лежат в ignored `.deploy`.
