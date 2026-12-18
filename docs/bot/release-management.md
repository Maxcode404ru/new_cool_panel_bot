# Управление релизами

> **Историческая область.** Документ описывает релизы отдельного bot-репозитория. Действующая версия и модель релизов монорепозитория — в [релизах монорепозитория](../releases.md); текущий cutover — в [корневом деплое](../deployment.md).

Техническая передача сопровождает проверенный commit и релиз отдельно
от пользовательского [CHANGELOG](../history/CHANGELOG-bot.md). Production выполняет
оператор по [runbook](production-update.md).

## Состояние релиза

- Сервис: `ttxvpn-bot`, ветка разработки `main`.
- Последний опубликованный GitHub Release: `v1.12.1`; на момент отдельного
  bot-репозитория версия `version.py` была `2.3.3` (DEV; GitHub Release для
  2.x не создавался). Текущая версия монорепозитория — `1.0.0` из корневого
  `VERSION`, см. [релизы монорепозитория](../releases.md).
- DEV `fi-dev-01` deployed `2.3.3` on 2026-12-08 from implementation commit
  `1aac69bf66b092367e3e8f1598ad62f407ece733` and docs commit
  `96438bd7dab582cec24132e84e8ec5ef40fbeac4`: runtime reports `2.3.3`,
  polling/backend/branding/QR and Telegram `getMe` readiness passed, restart
  count 0, startup logs contain no ERROR/WARNING records. Production deployment
  and the live 15-minute backend outage, forced Telegram reset and real provider
  `502 E2023` acceptance remain pending.
- GitHub Release v1.12.1:
  [v1.12.1](https://github.com/MXLXTXFF/ttxvpn-bot/releases/tag/v1.12.1),
  опубликован как обычный release без draft/prerelease.
- Target tag `v1.12.1` разрешается в commit
  `366ff5ac4751fb5f91a73fa430d7630bb9549606`; используйте этот SHA, не HEAD.
- Предыдущий релиз: `v1.12.0`, commit
  `dbb6f9998050859948243942ccbefa10f0414fc0`.
- Production-деплой не выполнен. Контракты bot `v1.11.0` (QR, сброс трафика,
  abuse-действия по legacy-приватным карточкам, отчёты предупреждений)
  опубликованы в backend `v2.4.0`;
  canonical-методы оплаты требуют backend-релиз с commit `b485c89`
  (схема `097`) — опубликован в backend `v2.5.0`, актуальный патч `v2.5.1`
  (добавлен `400 payment_method_unavailable`, `E2037`). Сам production-деплой
  и реальные `/start`/heartbeat проверки выполняет оператор.

## Статистика неизменяемого диапазона

### Результат v1.12.1

Диапазон: `v1.12.0` → `v1.12.1`; target — tag commit
`366ff5ac4751fb5f91a73fa430d7630bb9549606`.

| Категория | Добавлено | Удалено |
|---|---:|---:|
| application | 8 | 2 |
| tests | 35 | 1 |
| scripts | 0 | 0 |
| migrations | 0 | 0 |
| source | 43 | 3 |
| all tracked text | 109 | 35 |
| binary files | 0 | 0 |

В диапазоне 3 коммита. Строки — endpoint diff; они включают комментарии,
пробелы и документацию только в `all tracked text`.

### Результат v1.12.0

Диапазон: `v1.11.0` → `v1.12.0`; target — tag commit
`dbb6f9998050859948243942ccbefa10f0414fc0`.

| Категория | Добавлено | Удалено |
|---|---:|---:|
| application | 95 | 64 |
| tests | 269 | 39 |
| scripts | 0 | 0 |
| migrations | 0 | 0 |
| source | 364 | 103 |
| all tracked text | 723 | 505 |
| binary files | 0 | 0 |

В диапазоне 6 коммитов. Строки — endpoint diff; они включают комментарии,
пробелы и документацию только в `all tracked text`.

### Результат v1.11.0

Диапазон: `v1.10.0` → `v1.11.0`; target — tag commit
`2afc18145588d6979827179b640fdaa4fb1af5fa`.

| Категория | Добавлено | Удалено |
|---|---:|---:|
| application | 428 | 53 |
| tests | 647 | 1 |
| scripts | 0 | 0 |
| migrations | 0 | 0 |
| source | 1075 | 54 |
| all tracked text | 1360 | 125 |
| binary files | 0 | 0 |

В диапазоне 9 коммитов. Строки — endpoint diff; они включают комментарии,
пробелы и документацию только в `all tracked text`.

### Результат v1.10.0

Диапазон: `v1.9.0` → `v1.10.0`, статистика фиксируется для тега после финализации.

| Категория | Добавлено | Удалено |
|---|---:|---:|
| application | 61 | 3 |
| tests | 82 | 1 |
| scripts | 0 | 0 |
| migrations | 0 | 0 |
| source | 143 | 4 |
| all tracked text | 229 | 39 |
| binary files | 0 | 0 |

Строки показывают endpoint-разницу Git вместе с комментариями и пробелами;
документация и данные включены только в `all tracked text`.

Скрипт использует только стандартную библиотеку Python и локальный Git;
сетевых запросов и записи в репозиторий нет:

```bash
python3 scripts/release_stats.py v1.9.0 v1.10.0
```

Оба ref сначала разрешаются в commit SHA, включая annotated tags; baseline
должен быть предком target. Число коммитов — `git rev-list --count base..target`,
включая merge. Строки — endpoint diff `git diff --numstat -z --find-renames`,
не сумма diff отдельных коммитов. Учтены пробелы, табуляции, переводы строк
в путях и обе стороны rename. Каждая запись учитывается один раз.

| Категория | Классификация в этом репозитории |
|---|---|
| application | Рукописные `.py` вне следующих категорий, включая `config.py` |
| tests | `.py`, `.sh`, `.sql` в `tests/` |
| scripts | `.py`, `.sh`, `.sql` в `scripts/` |
| migrations | `.py`, `.sh`, `.sql` в `migrations/`; у бота сейчас нет миграций |
| source | Сумма четырёх категорий выше; при rename приоритет migrations → tests → scripts → application |
| all_text | Все tracked текстовые файлы: также docs, JSON-локали, зависимости, Dockerfile и Compose |
| binary_files | Количество изменённых binary-записей; исключены из строковых сумм |

Документация, JSON-данные, requirements, Docker/Compose и lockfiles не входят
в source. В проекте нет tracked generated/vendor/build source. При появлении
таких каталогов или новых языков обновите классификацию до следующего расчёта.
Цифры отражают Git-строки вместе с комментариями/пробелами, не смысловой объём
кода и не прирост производительности. Неполная история или неясный baseline
требуют уточнения; отсутствие локального тега не означает первый релиз.

## Состав технической передачи

Перед публикацией релиза зафиксируйте:

1. Сервис, версию, целевой тег, полный target SHA, baseline tag/SHA,
   подтверждённое состояние публикации. Проверьте tag → SHA, не branch HEAD.
2. Для одного диапазона: число коммитов, source `+/-` с четырьмя подытогами,
   all_text `+/-`, binary_files, классификацию и ограничения истории.
3. Изолированный Docker suite для `v1.12.1` прошёл (`501 passed`), включая
   регрессионную проверку раздельных ERROR/WARNING отчётов, canonical MIR-only
   Platega, cisPay USDT, отклонение удалённых id с отдельным сообщением и
   маппинг `payment_method_unavailable` (`E2037`). `git diff --check`,
   JSON локалей, Compose-конфигурация, runtime build и `python -m config`
   preflight прошли. Интеграционная приёмка canonical-методов ждёт
   развёртывания backend `v2.5.1` в production (релиз опубликован, DEV
   подтверждён backend-сессией); контракты `v1.11.0` входят в опубликованный
   backend `v2.4.0`. Bot production deployment остаётся за оператором.
   Не запускайте второй poller.
4. Совместимость и порядок: Bot `v1.12.1` требует backend-релиз, содержащий
   commit `0582d3b28ca700ca965539223340e3aaa76c2b98` (входит в backend
   `v2.4.0`) или совместимый successor, и полностью активируется с
   backend-релизом, содержащим commit `b485c89` (схема `097`; рекомендуемый
   тег — `v2.5.1`), для canonical `card_mir`, MIR-only Platega id `2`/`11`/`13`
   и cisPay `crypto`/USDT; backend обновляется первым в общем production-окне,
   затем Bot.
   Предыдущие условия сохраняются: Bot `v1.10.0` использует `public_origin`
   из `GET /api/branding`; Bot `v1.9.0` требует backend-релиз с
   `GET /api/branding` и миграцией `089`, реализованными в commit
   `02aa0261aa6a0d4abaae816e9236b87e858eec1c`; backend обновляется первым.
   Если миграция `088` ещё предстоит, сначала подтвердите Bot `v1.8.0` или
   новее и совместимый frontend. Входящий контракт backend
   `/opt/ttxvpn-backend/BOT_SYNC.md` (read-only legacy) остаётся открытым до подтверждения
   оператором production-развёртывания и каталога без `white_lists_enabled`.
   CisPay требует backend `v2.1.0` или новее, SHA
   `29587dbf101423cdd1700a1ebdd5fbd58e66b31b`; методы остаются выключены до
   обновления backend и бота. Исходящий контракт на backend-релиз с `b485c89`
   зафиксирован в `BACKEND_SYNC.md`.
   См. [таблицу и порядок](deployment.md#обновление-до-релиза).
   Бот не имеет БД и миграций; backup БД и миграции относятся к backend.
5. Env-действия: явно заполнить `BOT_USERNAME`, если раньше использовался
   default; сохранить токен/ключ и `BACKEND_URL`; удалить placeholders.
   `STARS_MIN_AMOUNT`, heartbeat и публичный origin задаются в backend.
6. [Последовательные production-команды](production-update.md): HTTPS fetch
   release tag, проверенный dry-run очистки, обновление только сервиса `bot`,
   журнал старта и ограниченная по времени проверка версии/backend/QR. Backup БД
   и `.env` не нужны: Bot не меняет схему или конфигурацию. Откат bot release не
   откатывает backend.
7. Состояния push, выпуска тега и production-деплоя по отдельности. Не
   записывайте production success без подтверждающих результатов оператора.

Public changelog содержит пользовательские изменения, Devlog — только
значимые обобщённые эксплуатационные улучшения. SHA, статистика, секреты,
внутренние проверки, миграция env и команды деплоя в public-блок не входят.
