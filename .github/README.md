# Prisma VPN • выпуск монорепозитория

Ветки feature/** и PR проходят проверки без доступа к окружениям. Перед первым слиянием в dev подготовьте тестовый сервер. Push в dev запускает проверки и SSH-деплой. Push в main запускает только проверки. Для production после успешного dev выберите Actions → Prisma deploy (production) → Run workflow → main. Проверьте SHA. Ограничьте GitHub Environment production веткой main и настройте рецензента при необходимости. При ручном запуске проверки повторятся.

Сохранены SSH_KEY, SSH_KNOWN_HOSTS, SSH_PORT, production SSH_HOST/SSH_USER и прежний адрес dev в upload.sh. Для уведомлений используются TELEGRAM_ALERT_BOT_TOKEN и ALERT_CHAT_ID уровня репозитория. Сверьте адрес dev перед пушем. Бот получает токен только из серверного файла. CI не публикует образы в реестр TWENTUR. scripts/deployment и docs/deployment.md описывают чужую инфраструктуру.

## Первое переключение каждого сервера

Сценарий рассчитан на работающую установку Prisma с четырьмя контейнерами приложений и PostgreSQL проекта ttxvpn. Прежняя установка с нуля через bootstrap отключена. Проверьте /opt/prisma/shared/environment (dev либо production), managed-by-ci, доступность Python 3, flock, Docker Compose, запас места и работающий Redis. Не переключайте трафик до проверки на dev.

Из корня подготовленного исходного дерева на соответствующем сервере выполните в Bash

    shared=/opt/prisma/shared
    python3 scripts/env/prisma.py "$shared"/{backend,frontend,bot}.env --output "$shared/monorepo.env" --dry-run

Сверьте выведенные устаревшие имена с настройками админки. Старый EXTERNAL_AUTH_REDIRECT_BASE_URL переносится в OAUTH_REDIRECT_BASE_URL. Проверьте HTTPS origin, callback Telegram, правила согласия, CAPTCHA, Stars, секреты и ключи шифрования. Повторите команду без --dry-run. Файл не перезаписывается. Укажите DATABASE_BACKUP_DIR=/app/backups/database для файловых резервных копий. Сеть кабинета по умолчанию ttxvpn-frontend-main_cabinet. Если dev отличается, задайте PRISMA_CABINET_NETWORK в серверном файле.

    docker compose --env-file "$shared/monorepo.env" config -q
    docker network inspect ttxvpn-network ttxvpn-frontend-main_cabinet >/dev/null
    docker volume inspect ttxvpn_postgres_data_pg18 ttxvpn_postgres_socket ttxvpn_pitr_config >/dev/null

Не создавайте пустой том вместо отсутствующего PostgreSQL. Отдельно подготовьте ttxvpn_backup_data, ttxvpn_log_data и ttxvpn_bot_state. Перенесите содержимое shared/backup и shared/logs в первые два тома, проверьте контрольные суммы, права записи UID 1000 и финальную синхронизацию при остановке писателей. Проверьте /app/state у старого бота. Если есть квитанции Stars, перенесите весь каталог после остановки polling, включая quarantine. Не запускайте два poller. На обследованном production этот каталог отсутствовал. Сохраните старые файлы.

До первого деплоя проверьте восстановление свежей резервной копии на отдельной БД, сохраните старый релиз и образы, согласуйте техническое окно и повтор вебхуков. Только после подготовки создайте маркер на нужном сервере

    touch /opt/prisma/shared/monorepo-ready

## Выпуск и восстановление

Сборка выполняется до остановки приложений. Проверяются идентичность БД и версия. После остановки четырёх контейнеров создаётся shared/release-backups/<release>.<suffix>/db.dump с ID старых образов. Чтение архива через pg_restore не заменяет тест восстановления. Для Prisma 103 запускается scripts/migrations/prisma103.py в одной транзакции. Для остальных ревизий применяется alembic upgrade head. Не запускайте start.sh на исходной 103 напрямую. PostgreSQL, Redis и pgBackRest при обычном выпуске не пересоздаются. Их обновление планируется отдельно. После проверки API, frontend и polling обновляется current.

Ошибка после остановки может оставить сервисы выключенными. Закройте трафик, остановите оставшихся писателей, проверьте текущую ревизию, current и каталог восстановления. При неизменившейся схеме можно вернуть старые образы по сохранённым ID и предыдущие Compose-файлы. Старые bot и frontend при смене проекта переименовываются с суффиксом релиза. Сначала освободите их исходные имена и убедитесь, что другие процессы polling выключены. При изменившейся схеме восстановите проверенный дамп в отдельную БД, сверьте пользователей, баланс и платежи. Перед переключением сохраните текущее состояние и согласуйте все новые операции. Не выполняйте слепой downgrade или down -v. Восстановление требует оператора.
