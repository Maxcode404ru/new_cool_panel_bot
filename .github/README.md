# CI/CD Prisma VPN

Workflows рассчитаны на один GitHub-репозиторий с тремя каталогами
`ttxvpn-backend-main`, `ttxvpn-bot-main` и `ttxvpn-frontend-main` в корне.
Push в `dev` деплоит на `root@45.15.127.111`. Push в `main` деплоит в
окружение `production`. Оба запуска сперва проверяют все три компонента.
Уведомление в Telegram содержит результаты CI и деплоя, коммит и ссылку
на запуск.

## GitHub

Создайте Environments `dev` и `production`, ограничьте их соответствующими
ветками. Для production можно добавить согласование релизов в настройках GitHub.

| Где | Что настроить |
| --- | --- |
| Environment `dev` и `production` | Secrets `SSH_KEY` и `SSH_KNOWN_HOSTS`, отдельные для каждого сервера |
| Environment `dev` и `production` | Variable `SSH_PORT`, если порт отличается от 22 |
| Environment `production` | Variables `SSH_HOST` и `SSH_USER` |
| Repository Actions Secrets | `TELEGRAM_ALERT_BOT_TOKEN` и `ALERT_CHAT_ID` |

`SSH_KNOWN_HOSTS` содержит строку с проверенным ключом хоста OpenSSH.
Alert-бот должен иметь право отправлять сообщения в выбранный чат.

## Сервер

На чистом Debian или Ubuntu workflow установит Docker Engine, Compose v2 и
Buildx из репозитория Docker. SSH и доступ к `/opt/prisma` нужны до запуска
workflow. Первичная установка пакетов выполняется под root или через `sudo -n`.

Для первого запуска на пустом сервере добавьте в соответствующий Environment
секрет `APP_BOT_TOKEN` и переменные `SITE_DOMAIN` (домен без схемы),
`BOT_USERNAME` (без @), `OWNER_ID` (числовой Telegram ID).
Workflow создаст в `/opt/prisma/shared` три файла окружения, сгенерирует
пароль PostgreSQL и ключи, создаст каталоги логов и резервных копий.
PostgreSQL и Valkey запускаются в контейнерах. Оба окружения используют
отдельных ботов и БД.

При следующих запусках файлы в `shared` сохраняются. Чтобы подключить заранее
настроенный сервер, разместите там `backend.env`, `bot.env`, `frontend.env`,
файл `environment` со строкой `dev` или `production`, каталоги `logs` и `backup`.
DNS, публичный reverse proxy и TLS настраиваются отдельно.

При наличии существующего Compose-проекта `ttxvpn` первый запуск намеренно
останавливается. Для подключения существующего сервера сперва проверьте
проект, тома, резервную копию и перенос постоянных файлов. После проверки
администратор может создать `/opt/prisma/shared/managed-by-ci`.

Код разворачивается в отдельном каталоге релиза. Перед миграциями существующая
БД копируется в `/opt/prisma/shared/release-backups`. Workflow проверяет
читаемость оглавления дампа, readiness backend и frontend и запуск polling бота.
`/opt/prisma/current` указывает на последний успешно проверенный релиз. При
сбое после запуска миграций возможен частичный деплой. Откат выполняется вручную
с учётом совместимости схемы. Старые релизы и копии БД удаляются администратором
по принятой политике хранения.
