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

Требуются Linux, Docker с Compose v2, SSH и `flock`.
Пользователь деплоя должен иметь доступ к Docker и записи в `/opt/prisma`.
Разместите в `/opt/prisma/shared` три индивидуальных файла настроек
`backend.env`, `bot.env`, `frontend.env` с правами 600, файл
`environment` с единственной строкой `dev` или `production`,
а также каталоги `backup` и `logs` с правами записи для UID контейнера backend.
В backend и bot должны совпадать ключ внутреннего API и токен веб-входа
соответствующего окружения. Ключ подписи сессий должен совпадать в backend и frontend.
Согласуйте настройки публичного домена frontend
и backend. Dev и prod используют разные токены ботов и базы данных.
Публичный reverse proxy и TLS настраиваются на сервере отдельно.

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
