# Безопасность и секреты

Состояние и ограничения перехода на постквантовую криптографию описаны в
[отдельном документе](post-quantum-migration.md).

Где хранятся секреты, как они шифруются, что остаётся в `.env`, что перенесено в
БД и какие внутренние ключи защищают служебные endpoints. Доверенные proxy и
адрес клиента описаны в [конфигурации](configuration.md#frontend-прокси-и-ip-пользователя).

## Правило хранения

Интеграционные секреты хранятся в PostgreSQL в таблице
`application_secrets`. Значение шифруется AES-256-GCM до записи. API админки
никогда не возвращает секрет, а показывает только признак настройки.

Для каждой категории используется отдельный ключ:

| Переменная | Категория |
|---|---|
| `APP_ENCRYPTION_KEY_AUTH` | внешние OpenID-учетные данные |
| `APP_ENCRYPTION_KEY_TELEGRAM` | технический бот |
| `APP_ENCRYPTION_KEY_PAYMENTS` | Heleket, Platega, Moxin, 2328 Pay, cisPay и Anore |
| `APP_ENCRYPTION_KEY_STORAGE` | S3 и логические backup-файлы |
| `APP_ENCRYPTION_KEY_INTEGRATIONS` | GitHub, Remnawave и Secret Key Cloudflare Turnstile |
| `APP_ENCRYPTION_KEY_SESSION` | копия `JWT_SECRET` для совместимости с откатом |

Сгенерировать ключи DEV или нового окружения:

```bash
openssl rand -base64 32
```

Каждый ключ создается отдельной командой и записывается только в `.env`.
Один ключ нельзя использовать для всех категорий. Все шесть ключей обязательны:
без них backend не запускается и не применяет миграции. Версия и категория
шифротекста сохраняются вместе с записью для последующей ротации.

`JWT_SECRET` — общий секрет backend и frontend: backend подписывает им сессии
кабинета, а frontend проверяет подпись тем же значением. Переменная обязательна,
значение должно совпадать в обоих `.env` и содержать не меньше 32 символов
(`openssl rand -hex 32`). Без неё backend останавливается до миграций. При запуске
backend сохраняет копию значения в категории `session`, чтобы откат на v1.3.0–v1.3.1
продолжал подписывать сессии тем же секретом. Смена `JWT_SECRET` завершает все
активные сессии.

Контейнер `postgres` получает только явно перечисленные параметры PostgreSQL
и PITR, без общего `env_file`. Ключи `APP_ENCRYPTION_KEY_*`, `JWT_SECRET`,
`INTERNAL_API_KEY`, `BOT_TOKEN` и `PITR_CONFIG_API_KEY` в его окружение не
передаются. S3-учётные данные для WAL остаются в общем read-only для PostgreSQL
файле `pitr_config`: это предусмотренный доступ PITR, без ключей расшифрования
категорий backend.

## Остается в `.env`

- доступ к PostgreSQL;
- ключи категорий шифрования;
- `BOT_TOKEN` пользовательского бота;
- `OWNER_ID`;
- `OAUTH_REDIRECT_BASE_URL` — только публичный origin callback'ов, не секрет;
- `INTERNAL_API_KEY` для межсервисных вызовов;
- `JWT_SECRET`, общий с frontend;
- `PITR_CIPHER_PASS` для pgBackRest;
- runtime-параметры Docker, workers и WAL/PITR.

## Переехало в БД

- токен технического бота;
- GitHub API token;
- Remnawave API key;
- S3 Access/Secret;
- Heleket и Platega Merchant ID/API Key;
- cisPay shop UUID и API Key (`cispay_merchant_id`, `cispay_api_key`), только БД;
- 2328 Pay project UUID и API key (`2328pay_merchant_id`, `2328pay_api_key`), только БД;
- Anore API Key и webhook secret (`anore_api_key`, `anore_webhook_secret`), только БД; shop_id хранится как несекретное поле;
- RollyPay API Key и signing secret (`rollypay_api_key`, `rollypay_webhook_secret`), только БД;
- Moxin public_key/API Key/webhook secret (`moxin_public_key`, `moxin_api_key`, `moxin_webhook_secret`, `moxin_cash_key`), только БД; shop_id хранится как несекретное поле;
- Telegram/Google/Yandex/Discord/GitHub OAuth credentials;
- пароль логического backup-архива;
- Secret Key Cloudflare Turnstile;
- webhook paths и шаблоны платежных описаний;
- курс Telegram Stars.

OAuth-credentials Telegram, Google, Yandex, Discord и GitHub больше не читаются
из ENV и не импортируются автоматически. Действующие записи хранятся в
`auth_provider_settings`; перед удалением старых ENV-значений оператор
проверяет или вводит credentials в `/api/admin/auth-providers` (Telegram —
вручную после первого входа по коду). Остальные старые ENV-значения
импортируются при запуске, если записи в БД нет или в ней осталось стартовое
значение миграции, которое администратор не менял. Удалять их из `.env` можно
только после проверки статусов в админ-панели и если откат на v1.2.0 не нужен.
`AUTH_PROVIDER_ENCRYPTION_KEY` требуется только как legacy-ключ, пока
OpenID-секреты, сохранённые до v1.3.0, не пересохранены через админ-панель.

Не записывайте реальные секреты в README, AGENT, контракты, логи, changelog
или git history.

`users.remnawave_profile_snapshot` и внутренние снимки panel delivery
содержат учётные данные VPN-профилей
(`short_uuid`, `vless_uuid`, `trojan_password`, `ss_password` и другие поля
панели), необходимые для восстановления подписки. Они не возвращаются через API
и не логируются; колонка попадает только в зашифрованный архив восстановления
БД и защищается вместе с ним. Не включайте дампы и архивы в незащищённые
хранилища.

Единственный внутренний exception — `GET /api/system/pitr-config`: он доступен
только по отдельному `PITR_CONFIG_API_KEY` (заголовок `X-PITR-Config-Key`) и
отдаёт расшифрованные S3-реквизиты pgBackRest sidecar. Общий `INTERNAL_API_KEY`
бота к нему доступа не даёт. Ключ передаётся только контейнерам `backend` и
`pgbackrest`; nginx отвечает `404` на этот путь. Endpoint не входит в
frontend/bot contract и не должен публиковаться наружу. Если раньше
`INTERNAL_API_KEY` был у сторонних сервисов, после перехода на отдельный ключ
смените S3-ключ резервных копий в админ-панели.

Backend не запускается, если `INTERNAL_API_KEY` пустой, начинается с
`change_me` или остался placeholder `<REQUIRED>`, и предупреждает в логе, если
ключ короче 32 символов.
