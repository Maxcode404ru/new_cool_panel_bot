# Эксплуатация и диагностика

Состояние, логи и диагностика работающего бота. Запуск тестов описан в
[тестировании](testing.md).

## Состояние и логи

```bash
docker compose ps
docker compose logs -f bot
docker compose restart bot
```

Логи бота выводятся в stdout контейнера. Они предназначены для локальной
диагностики; бот не пересылает лог-файлы или backup-файлы в Telegram.
Сообщения уровней `ERROR` и `WARNING` собираются в памяти и передаются backend
через `POST /api/system/errors`. Строки имеют временные метки UTC RFC 3339 и не
содержат пользовательские ID или сырые детали ответов backend; полный формат
описан в [дизайн-системе журналов](design-system/logging.md). Для API-ошибок в
строке сохраняется безопасный `X-Error-Number` backend (`E####`) — этот номер
можно назвать поддержке.

Для проверки polling guard и восстановления после временного сбоя:

```bash
docker compose ps
docker compose logs --since 10m bot | rg "polling guard|rate limit|polling failed|connection restored|409 Conflict"
```

В рабочем deployment должен быть один контейнер `bot`. Запись `rate limit`
должна содержать задержку, полученную от Telegram; `polling failed` для DNS,
timeout или `Bad Gateway` должен сменяться `connection restored`, а не
остановкой контейнера. Запись `409 Conflict` означает второй активный poller и
требует остановить дублирующий экземпляр.

## Проверка после деплоя

Единственная последовательность приёмки с таймаутами, проверкой версии,
устойчивого polling, backend и свежего heartbeat —
[ручное production-обновление](production-update.md). Нельзя проверять
heartbeat ручным POST: это скрывает отказ фонового цикла.

Обычный `/start` в личном чате согласованного тестового аккаунта без payload,
профиль и Mini App — отдельный ручной smoke. Он может менять профиль и статус
предложения сообщества. Создание счетов, платежи, проверки старых платежей и
рассылки не входят в smoke production-обновления; для них нужен отдельный
разрешённый sandbox-сценарий. Не имитируйте backend-сбой на production.
