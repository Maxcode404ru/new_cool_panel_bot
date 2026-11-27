# Требования к серверам

Значения ниже являются стартовой эксплуатационной рекомендацией, а не
гарантией пропускной способности. Точный размер определяется нагрузочными
измерениями, количеством фоновых задач, SSE-подключений и объемом базы.

| Сервис | Минимум для DEV/малого production | Рекомендуемая конфигурация |
|---|---|---|
| Backend | 2 vCPU, 4 GB RAM, 20 GB SSD, 100 Mbps | 4–8 vCPU, 8–16 GB RAM, NVMe от 50 GB, 1 Gbps |
| PostgreSQL | 4 vCPU, 8 GB RAM, NVMe от 50 GB | 8–16 vCPU, 32–64 GB RAM, NVMe от 200 GB с запасом под WAL и backup |
| Frontend | 1 vCPU, 1 GB RAM, 10 GB SSD при static deployment | 2 vCPU, 2–4 GB RAM либо CDN для static deployment |
| Bot | 1 vCPU, 512 MB RAM, 5 GB SSD для логов | 2 vCPU, 2 GB RAM, 10–20 GB SSD |
| Local Bot API | 2 vCPU, 2 GB RAM, SSD под кэш | 4 vCPU, 4–8 GB RAM, быстрый SSD |

Если frontend работает в SSR-режиме, его требования нужно считать как для
отдельного application server, а не как для статической раздачи.

Текущий сервер production — AMD Ryzen 5950X, 128 GB RAM. Для текущих примерно
1000 пользователей это значительный запас. Он не отменяет резервное
копирование и мониторинг PostgreSQL, но не требует сейчас второго backend.

## Сеть между разными хостами

- frontend должен иметь HTTPS-доступ к backend URL;
- backend должен иметь доступ к PostgreSQL, Remnawave, платежным API и Telegram;
- bot должен иметь HTTPS-доступ к backend и общий `INTERNAL_API_KEY`;
- PostgreSQL и внутренние сервисы не должны публиковаться в Интернет;
- при раздельных доменах backend должен содержать адрес frontend в
  `ALLOWED_ORIGINS`;
- webhook URL платежей должен быть доступен извне по HTTPS.
