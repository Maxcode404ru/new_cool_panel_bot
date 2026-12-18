# Устойчивость внешних зависимостей

Backend обращается к Remnawave, Telegram Bot API, платёжным системам и другим
внешним сервисам. Временный сбой DNS или исходящей сети не должен приводить к
долгим зависаниям кабинета или бесконечному циклу повторных запросов.

## Remnawave

Для GET-запросов backend использует отдельные таймауты подключения, чтения,
записи и получения соединения из пула. Временные ошибки DNS, подключения,
таймаута и сети повторяются ограниченное число раз с exponential backoff и
jitter. POST, PATCH и DELETE автоматически не повторяются, чтобы не дублировать
изменяющие операции; их транспортная ошибка логируется с видом сбоя и
пробрасывается как недоступность Remnawave того же вида.

При недоступности Remnawave:

- ответ с ошибкой самого провайдера остаётся `502`;
- DNS/transport/timeout failure возвращается как `503` с `Retry-After: 5`;
- для списка устройств используется короткий кэш успешного ответа;
- после открытия circuit новые запросы к устройствам не отправляются до
  успешного health probe;
- устаревший кэш устройств может использоваться ограниченное время, чтобы
  кабинет и бот не теряли последний известный результат.

Настройки находятся в `.env.example`. Значения по умолчанию рассчитаны на
короткий сетевой сбой и не заменяют исправление DNS на хосте:

```env
REMNAWAVE_CONNECT_TIMEOUT_SECONDS=2.0
REMNAWAVE_READ_TIMEOUT_SECONDS=8.0
REMNAWAVE_WRITE_TIMEOUT_SECONDS=5.0
REMNAWAVE_POOL_TIMEOUT_SECONDS=2.0
REMNAWAVE_MAX_RETRIES=2
REMNAWAVE_RETRY_BASE_DELAY_SECONDS=0.25
REMNAWAVE_RETRY_MAX_DELAY_SECONDS=5.0
REMNAWAVE_DEVICES_CACHE_TTL_SECONDS=10
REMNAWAVE_DEVICES_STALE_TTL_SECONDS=300
REMNAWAVE_DEVICES_CACHE_MAX_ENTRIES=2048
```

## Health endpoints

`GET /api/health/live` показывает, что процесс backend жив.

`GET /api/health/ready` проверяет готовность самого backend и PostgreSQL. После
старта он также ждёт первый heartbeat бота (`503 bot_heartbeat_pending`), но
после него не зависит ни от бота, ни от Remnawave и не должен использоваться
как проверка внешнего провайдера.

`GET /api/health/dependencies` показывает состояние внешних зависимостей и
возвращает `200`, даже если Remnawave временно недоступен:

```json
{
  "status": "degraded",
  "remnawave": "down",
  "checked_at": "2026-09-19T11:53:00Z",
  "last_failure_kind": "dns",
  "consecutive_failures": 3
}
```

Этот endpoint предназначен для отдельного мониторинга, а не для удаления
backend из балансировщика. Внутренний `GET /api/system/status` сохраняет прежний
краткий контракт для bot и служебных проверок.

## Диагностика

При повторении инцидента проверяйте состояние с хоста и из каждого контейнера:

```bash
docker compose ps -a
docker compose logs --tail 200 backend scheduler
docker exec ttxvpn-backend cat /etc/resolv.conf
docker exec ttxvpn-backend getent ahosts api.telegram.org
docker exec ttxvpn-backend getent ahosts REMNAWAVE_HOST
docker network inspect ttxvpn-network
```

Если `getent` отсутствует в образе, используйте эквивалентную проверку через
`socket.getaddrinfo` в Python. Для bot и frontend проверку нужно повторить в их
контейнерах: успешный DNS на хосте не доказывает исправность Docker resolver.

Не фиксируйте IP-адреса Telegram или Remnawave в `extra_hosts`: это ломает
ротацию адресов, TLS и диагностику. Исправляйте upstream DNS хоста и Docker
только после сохранения журналов и проверки `systemd-resolved`, Docker daemon,
маршрутов и packet loss.

## Операционные критерии

- не должно быть tight loop после `429` или network failure;
- `Retry-After` должен соблюдаться клиентами;
- временный сбой Remnawave не должен делать `/api/health/ready` красным;
- алерт должен различать DNS, TCP/TLS, timeout и HTTP-ответ провайдера;
- после восстановления health probe должен закрыть circuit и возобновить обычные
  запросы автоматически.
