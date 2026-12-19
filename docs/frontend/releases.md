# Релизная передача

> **Историческая область.** Документ описывает релизную передачу отдельного frontend-репозитория. Действующая версия и модель релизов монорепозитория — в [релизах монорепозитория](../releases.md); текущий cutover — в [корневом деплое](../deployment.md).

Подготовка проверяемой технической передачи frontend отдельно от публикации
заметок и ручного production-деплоя. Владельцем команд развёртывания остаётся
[deployment.md](deployment.md#ручное-production-обновление).

## Идентичность и диапазон

Зафиксируйте service `ttxvpn-frontend`, package version, конкретный target tag,
полный target SHA, предыдущий release tag и его SHA, состояние публикации.
Тег разрешается через `^{commit}`, включая annotated tags. Baseline выбирается
по линии релизов target, не по дате создания тегов. Проверьте ancestry; при
shallow history или отсутствующих refs диапазон сначала восстанавливается
владельцем репозитория. Отсутствие тега не означает первый релиз.

Подготовка изменений не создаёт релиз автоматически и не меняет старые записи
CHANGELOG. Версия package сама по себе не доказывает происхождение образа:
в передаче нужен полный SHA. Baseline и target закрепляются в секции
конкретного релиза после включения всех изменений.
Предлагаемый тег и опубликованный тег
отмечаются разными состояниями; у незавершённой подготовки нет финального SHA.

## Статистика

Из корня проекта, после фиксации **окончательного** target (Bash, Python 3 и Git):

```bash
set -euo pipefail
BASE_SHA=$(git rev-parse 'v2.0.0^{commit}')
TARGET_SHA=$(git rev-parse 'HEAD^{commit}')
python3 scripts/release-stats.py "$BASE_SHA" "$TARGET_SHA"
```

Для другого релизного диапазона замените baseline и target на его закреплённые
refs. Команда ничего не публикует. Ожидается JSON с полными SHA, количеством
коммитов (включая merge commits), итоговыми добавлениями/удалениями application,
tests, scripts, migrations, source и all_text, количеством binary_files.

В основе `git rev-list --count BASE..TARGET` и
`git diff --numstat -z --find-renames BASE TARGET`; per-commit diffs не суммируются.
NUL-разделители сохраняют tabs/newlines в именах и обе стороны rename. Для
перехода между группами добавления относятся к новому пути, удаления — к старому.
Бинарные `-` считаются отдельно и не превращаются в нулевые текстовые строки.

Классификация данного репозитория: рукописные `.ts/.tsx/.js/.jsx/.mjs/.css/.py/.sh`;
`*.test.*`, `*.spec.*`, `tests/` — tests; `migrations/` — migrations (сейчас
собственных миграций нет); `scripts/` — scripts; прочее — application,
включая исполняемую Next-конфигурацию. `public/`, `node_modules/`, `.next/`,
`vendor/`, `generated/` исключены из source. Markdown, locale JSON, lockfiles,
Compose/Dockerfile и прочие текстовые конфигурации входят в all_text.
Это строки Git, включая комментарии и пробелы, а не семантический размер кода.

Для подтверждённого первого релиза отдельно считают все reachable commits и
сравнивают tree с empty tree соответствующего формата Git. Скрипт требует
настоящий baseline commit; выдавать ошибку/отсутствие истории за нули нельзя.

## Состав технической передачи

- Service/version; target tag/SHA; baseline tag/SHA; опубликованы ли ветка,
  тег и GitHub Release. Push ветки не публикует тег/Release автоматически.
- Commits; source `+/-` и четыре подгруппы; all_text `+/-`; binary_files;
  применённая классификация и ограничения доступной истории.
- Docker image ID, выполненные build/unit/negative/startup/browser проверки,
  ограничения mocks. Старый образ не подтверждает новый diff.
- Минимальный backend, набор его миграций, порядок обновления и отдельные
  условия feature flags из [таблицы](backend-compatibility.md#минимальные-версии-frontend).
- Заполненные tag/SHA и входные параметры, последовательные production-команды
  из runbook, ожидаемые результаты, условия остановки и совместимость отката.
- Production и конечные проверки — «ожидают выполнения оператором», пока нет
  его подтверждающих данных. Команды соседних сервисов сюда не переносятся.

## Публикация

Публичный текст формируется из проверенных подходящих `Unreleased` записей
[CHANGELOG](../history/CHANGELOG-frontend.md) отдельным копируемым блоком: название сервиса,
версия, пользовательские изменения. Статистику, SHA, команды и operational
детали в него не включают. Для внутренних изменений без подходящего публичного
эффекта публикация не требуется. Старую историю CHANGELOG не переписывают.

Commit, push ветки, публикация тега/Release и production — отдельные состояния.
Подготовка передачи не разрешает ни одно из последующих внешних действий.

## Frontend v2.0.0

Baseline: `v1.15.1` → `ef378d7e5a7437cb7192f3cde28579ec90ecbcdc`.
Target: `v2.0.0`; полный SHA берётся из опубликованного тега, не из `main`.
Перед выполнением команд оператор сверяет его с SHA релизной передачи.
Package и lockfile: `2.0.0`. Собственных миграций и новых ENV нет.

Проверки: 351 тест в Docker, production builder/runner и TypeScript;
startup с некорректным `PORT` останавливается до синхронизации ассетов.
Полный entrypoint, UID `1001`, readiness `200 {ok:true}` и завершение по SIGTERM
проверены с синтетическими CDN/backend без внешней сети. Сохраняются три
предупреждения Next.js об Edge instrumentation; затронутые Node-вызовы
защищены проверкой runtime. Ссылки, размеры документов и синтаксис Bash
проверены. Production-деплой и его проверки ожидают выполнения оператором.

Изменения: удалён интерфейс настройки и отображения поддержки белых списков;
POST создания тарифа сохраняет совместимость с backend до удаления поля.
Добавлены проверки build/runtime-конфигурации и статистика релизного диапазона;
документация разделена по темам. Публичные заметки — в
[CHANGELOG](../history/CHANGELOG-frontend.md#v200).

Порядок и минимальные версии — в
[таблице совместимости](backend-compatibility.md#минимальные-версии-frontend).
Для согласованного перехода сначала устанавливаются совместимые bot и frontend,
затем backend `v2.0.0`. Backend `v1.17.1` продолжает работать с новым frontend;
после обновления backend до `v2.0.0` повторяются его live/ready/version проверки
из frontend-контейнера. Команды только frontend, включая backup env/образа,
проверку tag → SHA, preflight и откат — в
[едином runbook](deployment.md#ручное-production-обновление).

Перед признанием production-обновления успешным оператор проверяет каталог,
создание и редактирование тарифа, сохранность локаций, доступ обычного пользователя
к админке и логи. Реальные OAuth/платежи и production-ingress требуют отдельной
проверки; изолированные контракты не подтверждают их работу.

## Frontend v2.1.0

Baseline: `v2.0.0` → `2485d02ca3fd7dfa32f17ed7000af96e06bdebe5`.
Target: `v2.1.0`; полный SHA разрешается из опубликованного тега.
Package и lockfile: `2.1.0`. Добавлены cisPay СБП и карта MIR для пополнения,
покупки и shortfall, настройки провайдера и общий UUID status-check.
Собственных миграций и новых ENV нет. Публичные заметки — в
[CHANGELOG](../history/CHANGELOG-frontend.md#v210).

Проверки исходного diff: production Docker builder и TypeScript, 367 тестов
без сети. cisPay-маршруты, схемы, методы и write-only настройки сопоставлены
с исходниками опубликованного backend `v2.1.0`; transport в тестах подменён.
Реальные счета, callback, OAuth и production-ingress не проверялись. Три
предупреждения Edge instrumentation присутствовали до этого релиза.
Финальный runner `2.1.0` проверен с UID `1001`, синтетическими CDN/backend,
полным startup, readiness, отказом без сессии и завершением по SIGTERM.
HTTP без сессии получает существующий redirect proxy на `/login`; unit-тест
самого route handler проверяет `401` до обращения в backend.

Минимум cisPay и порядок перехода — в
[таблице совместимости](backend-compatibility.md#минимальные-версии-frontend); backend
`v2.0.0` не содержит cisPay. Входящая задача backend проверяется по этой
таблице и immutable SHA его релиза. Production-деплой выполняет оператор
по [runbook](deployment.md#ручное-production-обновление). Публикация релиза
сама по себе не подтверждает deployment или реальное зачисление платежа.

## Frontend v2.5.0

Baseline: `v2.4.1` → `4e50a5095556cc12d373bf42f7cdb5ad72d159db`.
Target: `v2.5.0`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.5.0`; собственных миграций и новых ENV нет.
Пользовательские изменения — в [CHANGELOG](../history/CHANGELOG-frontend.md#v250).

Релиз включает публичный SEO-сайт, локальные ассеты и шрифты, брендинг и темы,
Telegram-вход по коду, канонические `/api/auth/**`, согласие и реферальные
retry, подарки, Anore, каталог и порядок локаций по сквадам, резервное
копирование и входящие задачи `FRONTEND-20261214-001`,
`FRONTEND-20261212-001/002/003`. Нужен backend-релиз с этими контрактами и
возможностями `v2.4.1..v2.5.0`; точный tag/SHA, schema head, миграции и backup
подтверждает владелец backend. На момент публикации backend-релиз с
контрактами `FRONTEND_SYNC.md` ещё не выпущен, поэтому production-обновление
условно: backend первым, затем bot и frontend в согласованном окне. На старом
backend новые блоки сохраняют прежнее поведение и общую обработку ошибок.

Проверки: production/TypeScript Docker build и 563/563 изолированных тестов
на релизном дереве; независимое ревью и recheck после исправлений. Три
известных предупреждения Next.js об Edge Runtime сохраняются. DEV-деплой
выполняется после публикации тега; production — оператором по
[runbook](deployment.md#ручное-production-обновление) с `TARGET_TAG=v2.5.0` и версией backend из передачи его владельца.

## Frontend v2.4.1

Baseline: `v2.4.0` → `598bd11412b098e320044958b8e219c7ad1b9c7e`.
Target: `v2.4.1`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.4.1`. Frontend migrations, новые ENV и изменения
исходного кода отсутствуют.

Релиз не добавляет пользовательских функций: он фиксирует опубликованную
совместимость для согласованного production-окна. Минимальный backend —
`v2.5.1` (`4afdc885cac50cd7fa63efe1dee6af69d3cb5d1f`, патч к `v2.5.0`
`97d11d2d644f2c9da43f721425354958a1a948cf`), миграции `093`–`097`,
schema head `097`. Владелец backend опубликовал оба релиза, подтвердил
dev-деплой `2.5.1` (readiness `ready`, backend и scheduler без рестартов,
1720 изолированных тестов) и ожидаемые production-проверки:
`alembic current` → `097 (head)`, `/api/version` → `backend=2.5.1`.
Backend обновляется первым, затем frontend. Новый код
`400 payment_method_unavailable` (`E2037`) для удалённых id Platega
недостижим через UI frontend и не требует его изменений.

Проверки: 400 unit-тестов в verify builder без сети и production Docker
build/TypeScript пройдены повторно на релизном дереве; три известных
предупреждения Next.js об Edge Runtime сохраняются. Development deployment
выполняется после публикации тега; production выполняет оператор по
[runbook](deployment.md#ручное-production-обновление) с `TARGET_TAG=v2.4.1`
и `EXPECTED_BACKEND=2.5.1`.

## Frontend v2.4.0

Baseline: `v2.3.0` → `b40c0f1ea4a4febed2d09ff9a73740d4230b8afb`.
Target: `v2.4.0`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.4.0`. Frontend migrations и новые ENV отсутствуют.

Пользовательские изменения перечислены в [CHANGELOG](../history/CHANGELOG-frontend.md#v240).
Минимальный backend — релиз с commit
`b485c89dddb7a0261202eae59271ce4a5d241791` или его потомком (миграции
`093`–`097`, schema head `097`): канонические ключи `card_mir` и
`cispay/crypto`, публичный `display_name` методов и `payment_method_display`
в истории, деталях платежа, балансе и статистике кампаний. После публикации
`v2.4.0` контракт вышел в backend `v2.5.0`
(`97d11d2d644f2c9da43f721425354958a1a948cf`) и патче `v2.5.1`
(`4afdc885cac50cd7fa63efe1dee6af69d3cb5d1f`); закреплённые версии
production-окна — в секции [v2.4.1](#frontend-v241).
Backend обновляется первым, затем frontend в общем production-окне.
Полная матрица совместимости и безопасного отката — в
[таблице](backend-compatibility.md#минимальные-версии-frontend).

Проверки: Docker production builder/TypeScript build и 400 unit-тестов в
verify builder без сети прошли. Сборка выдаёт три известных предупреждения
Next.js об Edge Runtime в instrumentation и backend dispatcher. Development
backend уже работает на потомке `b485c89`; контрактные проверки cisPay crypto,
`card_mir` и `payment_method_display` выполнены в development по его runtime.
Браузерные OAuth/payment и production-ingress проверок не выполнялись.
Development deployment этого релиза выполняется после публикации тега;
production выполняет оператор по
[runbook](deployment.md#ручное-production-обновление).

## Frontend v2.3.0

Baseline: `v2.2.1` → `ede82296e77862f5bf2fd4aadaa19fdd95758004`.
Target: `v2.3.0`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.3.0`. Frontend migrations и новые ENV отсутствуют.

Пользовательские изменения перечислены в [CHANGELOG](../history/CHANGELOG-frontend.md#v230).
Минимальный backend — `v2.4.0`, tag SHA
`140af8e89d483dad4e728239327ad91a3f3f23e9`, schema head `092` (миграции
`090`–`092`). Backend `v2.4.0` устанавливается первым; bot `v1.11.0` также
зависит от него. Обновления bot и frontend выполняются их владельцами в том же
production-окне. Полная матрица совместимости и безопасного отката — в
[таблице](backend-compatibility.md#минимальные-версии-frontend).

Проверки: Docker production builder/TypeScript build и 397 unit-тестов прошли.
Сборка выдала три известных предупреждения Next.js об Edge Runtime в
instrumentation и backend dispatcher. Backend owner завершил sync-приёмку
`v2.4.0` и миграций `090`–`092`. В текущем development runtime backend ответил
версией `2.4.0`, readiness `ready`, брендовый QR вернул `image/png`.
Runner image `ttxvpn-frontend:2.3.0-verify` собран с синтетическим
`NEXT_PUBLIC_SITE_URL`: preflight прошёл, контейнер запустился под UID `1001`,
неавторизованный `/` вернул `307` на `/login`. Frontend development deployment
и браузерные OAuth/payment, ручные действия антишеринга ещё не выполнялись.
Production выполняет оператор по
[runbook](deployment.md#ручное-production-обновление).

## Frontend v2.2.1

Baseline: `v2.2.0` → `a4901b1b1cbf1407cda85d9a10007f72b53bac91`.
Target: `v2.2.1`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.2.1`. Исправлено открытое чтение логотипа бренда на
странице входа: без сессии точный GET `/api/branding/logo` больше не
перенаправляется на форму входа. Новых backend-контрактов, миграций и ENV нет;
совместимость та же, что у frontend `v2.2.0`.

Проверки: production Docker build, TypeScript, dependency audit во время
`npm ci`, runtime env-preflight и проверка версии собранного образа пройдены;
audit сообщил 0 уязвимостей. Сборка показывает три ранее известные
предупреждения Next.js для Edge instrumentation. Unit-тесты не запускались.
Production-деплой выполняет оператор по
[runbook](deployment.md#ручное-production-обновление).

## Frontend v2.2.0

Baseline: `v2.1.0` → `7ae4a61fa839c93878b3ff8079a957fe4bdae127`.
Target: `v2.2.0`; полный SHA определяется опубликованным тегом.
Package и lockfile: `2.2.0`. Добавлены активация промокода в окне checkout,
отображение скидки по данным quote и настройки бренда проекта. Новых frontend
миграций и ENV нет.

Полное брендирование требует backend-релиз с commit
`02aa0261aa6a0d4abaae816e9236b87e858eec1c` и его потомком
`3222965660d385d42c585028c5f4b80a8077e888`, включая миграцию `089`; точный
tag/SHA должен подтвердить владелец backend. Quote с точной скидкой требует
backend с commit `fab74927bdc308c85709f9189a9d55cf1d204481` или его потомком.
Последний опубликованный backend сейчас — `v2.1.0`; backend-релиз с `089` ещё
ожидается. До публикации и проверки этих контрактов backend `v2.1.0` сохраняет
работу остальных экранов: публичный интерфейс использует стандартное имя,
административный раздел бренда сообщает о несовместимости.

Порядок согласованного обновления: backend-релиз с `089` и его проверки,
затем bot `v1.9.0` и frontend `v2.2.0` в том же окне. Bot `v1.9.0` также
требует backend с публичным `/api/branding`; публикация версий сама по себе не
подтверждает их production deployment. Backend должен подтвердить backup,
отсутствие pending/failed миграций и применение `089` до установки клиентов.

Production Docker builder и TypeScript пройдены; 373 автоматических теста
пройдены. `npm audit --omit=dev` и полный `npm audit` не обнаруживают известных advisory.
Next.js обновлён до `16.4.6`, Undici — до `7.30.2`; lockfile содержит
исправленные Sharp `0.35.5` и `source-map-js 1.2.2`. Изолированный production
runner запустился без backend, оставался running без рестартов, вернул HTTP `200`
на `/login` и перенаправил неавторизованный запрос кабинета на `/login` с
сохранённым `next`-путём; backend-запросы в этой проверке намеренно не
подключались. Сборка показывает три предупреждения Next.js об Edge
instrumentation, уже отмеченные в предыдущей передаче.
Браузерная, live backend/OAuth/payment интеграция и production deployment
ожидают отдельной проверки; production выполняет оператор.
