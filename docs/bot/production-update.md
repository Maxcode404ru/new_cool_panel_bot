# Ручное production-обновление

> **Историческая область.** Runbook отдельного bot-репозитория для `v1.12.1`. Не выполнять в монорепозитории: checkout, сервисный Compose и версия относятся к прежней линии релизов. Текущая модель версий и релизов — [релизы монорепозитория](../releases.md), переключение DEV — [корневой деплой](../deployment.md).

Production-команды выполняет оператор на хосте бота. Runbook описывает
обновление опубликованного `v1.12.1` по стандартной последовательности релиза.

## Предусловия

Каталог deployment — `/opt/ttxvpn-bot`; сервис Compose — `bot`, контейнер и
локально собираемый образ — `ttxvpn-bot`. Нужны Docker Compose v2, Git, `timeout`
и HTTPS-доступ к приватному GitHub-репозиторию через настроенный credential helper.
Не помещайте токены в URL, команды или отчёты. На одном `BOT_TOKEN`
должен работать ровно один poller.

До bot `v1.12.0` backend должен быть опубликован и развёрнут с контрактами из
commit `0582d3b28ca700ca965539223340e3aaa76c2b98` или совместимого successor —
они входят в backend `v2.4.0`; более старый backend их не содержит. Для
canonical-методов оплаты (`card_mir`, cisPay USDT, MIR-only Platega) дополнительно
нужен backend-релиз с commit `b485c89` (схема `097`): до его развёртывания бот
скрывает legacy-строки, остальные способы оплаты работают. Приёмка этих API в
DEV подтверждена. Если backend ещё предстоит выполнить миграцию `088`, до неё
должны быть подтверждены production bot `v1.8.0` или новее и совместимый
frontend. См. [таблицу совместимости](deployment.md#обновление-до-релиза).

Бот не использует базу данных, не выполняет миграции и не меняет `.env`; резервная
копия БД и конфигурации для этого обновления не нужна. `.gitignore` в release tag
защищает `.env`, `.env.*` (включая rollback-копии), `*_SYNC.md` и `/goal-plan.md`
от `git clean -fd`. Другие неотслеживаемые файлы оператор проверяет через dry run.

## Шаги 1–2: checkout и проверка очистки

Tag `v1.12.1` разрешается в commit
`366ff5ac4751fb5f91a73fa430d7630bb9549606`. Если checkout не удаётся из-за
локальных изменений или конфликта, остановитесь; не используйте force, stash
или reset.

```bash
set -euo pipefail
cd /opt/ttxvpn-bot
git fetch --tags https://github.com/MXLXTXFF/ttxvpn-bot.git
git checkout v1.12.1
git clean -nd
```

Проверьте вывод `git clean -nd`. Он не должен включать нужные оператору файлы,
логи или данные. Если есть неизвестные пути, остановитесь и выясните их
назначение. `.env`, rollback-копии `.env.*`, `*_SYNC.md` и `/goal-plan.md`
игнорируются Git и этой очисткой не удаляются.

## Очистка, обновление сервиса и проверка

Запустите следующую команду только после проверки dry-run. Она очищает
подтверждённые неотслеживаемые временные файлы и обновляет только `bot`; Compose
собирает новый локальный образ до замены контейнера. Backend и другие сервисы
не перезапускаются.

```bash
set -euo pipefail
cd /opt/ttxvpn-bot
git clean -fd
docker compose up -d --build --no-deps bot
docker compose logs --since 15m --tail 100 bot
timeout 30 docker compose exec -T bot python - <<'PY'
import asyncio
from services import api
from version import __version__

async def check():
    try:
        assert __version__ == "1.12.1", "unexpected bot version"
        status = await asyncio.wait_for(api.get_system_status(), timeout=10)
        assert status.get("remnawave_online") is True, "backend/VPN status is not healthy"
        name = await asyncio.wait_for(api.get_branding_name(), timeout=10)
        assert isinstance(name, str) and name.strip(), "backend branding is missing"
        assert api.get_cached_public_origin(), "backend public origin is missing"
        image = await asyncio.wait_for(
            api.get_branding_qr("https://example.invalid/ttxvpn-release-check"),
            timeout=10,
        )
        assert image.startswith(b"\x89PNG\r\n\x1a\n"), "backend QR response is not PNG"
        print("Bot 1.12.1, backend, branding, and QR readiness: OK")
    finally:
        await api.close_session()

try:
    asyncio.run(check())
except Exception:
    raise SystemExit("Readiness check failed; inspect the startup logs")
PY
```

Успех требует exit code 0, доступного контейнера `bot`, ожидаемого старта
polling и отсутствия в журнале старта неразрешённых ошибок, traceback, повторных
перезапусков или `409 Conflict`. Проверка доступности подтверждает версию бота,
состояние backend/VPN, публичный бренд и QR endpoint. В личном чате согласованного
тестового пользователя откройте «Мою подписку» и проверьте дату сброса и QR-код,
а также список способов оплаты: с backend `b485c89` он показывает `SBP`,
`CARD MIR` и `CRYPTO` без ЕРИП и международных карт; до его развёртывания
legacy-строки скрыты. Не создавайте платежи и не выполняйте abuse-действия по
legacy-приватным карточкам.
Ошибки и предупреждения проверены в DEV, в production не отправляйте тестовые
отчёты.

Если команда или проверка доступности падает, остановите приёмку и передайте
оператору сервиса команду с ошибкой и соответствующий журнал старта без секретов.
Для отката выберите предыдущий совместимый bot tag и повторите checkout,
проверенный cleanup и `docker compose up -d --build --no-deps bot`. Checkout сам
по себе не меняет образ. Этот runbook не откатывает backend или его миграции.
