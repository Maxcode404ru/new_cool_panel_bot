# RoadMap

Незавершённые межпроектные и инфраструктурные работы монорепозитория. Сервисные планы ведутся отдельно: [backend](backend/roadmap.md) и [frontend](frontend/roadmap.md). Выполненные пункты сюда не попадают; их история — в [CHANGELOG](../CHANGELOG.md).

## Planned

- **Возврат ограниченного `ttxvpn-dev-deploy`.** В Stage 09C GitHub Actions переведён в CI-only: job `deploy-dev`, серверный SSH-обработчик и runner удалены из workflow, чтобы CI не подключался к DEV. Если владелец отдельно решит вернуть автоматический разовый DEV-деплой, потребуются отдельное решение и проверяемая схема: выделенный пользователь и ключ без shell/Docker-группы, root-owned обработчик с ограниченным протоколом и host lock, явный enable-переключатель, проверка exact run/attempt/artifact/digest, backup/restore proof и безопасный rollback. Идея не распространяется на PROD: production всегда выполняет человек. Существующие GitHub environment `dev` и неиспользуемые настройки не удаляются без отдельного поручения владельца.
