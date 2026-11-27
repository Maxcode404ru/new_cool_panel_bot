# Готовность и безопасные публичные чтения

Публичные frontend-маршруты готовности и чтения режима обслуживания, а также соответствующие backend-проверки.

| Метод и путь frontend | Поведение |
|---|---|
| `GET /api/health/ready` | Публичный, `200 {ok:true}` при успешном backend ready, иначе `503 {ok:false,reason}`; без внешнего dependency probe |
| `GET /api/health` | Alias ready; проходит общий session gate, не публичный liveness |
| `GET /api/maintenance?lang=ru` | Публичное чтение `active`, `mode`, `message`, `ends_at`, `updated_at` без секретов |

Самостоятельного `/api/health/live` и публичного version endpoint у frontend
нет. Backend предоставляет `GET /api/health/live` (`status=alive`),
`GET /api/health/ready` (`status=ready`) и `GET /api/version` (`backend`).
Frontend-версия берётся из package работающего образа; отчёт в backend
через `POST /api/system/version` асинхронный и не блокирует startup.
Публичный OpenAPI backend отключён; подробный machine-контракт хранится в
`/opt/ttxvpn-backend/backend/tests/route_contract.json`.
