# Проверка карт истории

Команды проверки карт происхождения, ограничения и состав раздела. Индекс и итоговые идентификаторы — в [README истории](README.md); алгоритм и формат карт — в [происхождении](provenance.md).

## Как проверить

```bash
# 1. Целостность карт
sha256sum docs/history/commit-mapping.jsonl
# ожидается a5b98cccbe4ca7725a7c6814a7d41791518911466ce2ad6625dca9d763de58b8
sha256sum docs/history/sha256-mapping.jsonl
# ожидается ed2f3d01faea2aa12ff08ef5788e1a86b2c77855e50de670b16a9e916f17c975

# 2. Число записей
wc -l docs/history/commit-mapping.jsonl   # 1194
wc -l docs/history/sha256-mapping.jsonl    # 1200

# 3. Внутренняя согласованность, join двух карт и сверка с локальной историей
python3 scripts/history/verify-sha256-map.py --repo .

# 4. Формат активного репозитория и checkpoint
git rev-parse --show-object-format     # sha256
git rev-parse HEAD
git merge-base --is-ancestor fbba840d6872835119db17cadc236a383dc9b30f893091238c668329f1d5ab23 HEAD && echo checkpoint-ancestor
```

Для каждого исходного сервисного коммита join выполняется по
`original_sha` → `imported_sha` → `source_sha1` → `target_sha256`; примеры
приведены в отчёте миграции. Старые репозитории доступны только для чтения;
их не нужно менять или клонировать заново для проверки уже сохранённых объектов.

## Ограничения проверки

- SHA-1 и SHA-256 OID несравнимы напрямую; эквивалентность доказана
  содержимым (raw-метаданные, сообщения, деревья, blob-байты), а не OID.
- GitHub поддерживает SHA-256 репозитории в Public Preview; поведение
  отдельных интеграций (Actions, GHCR, сторонние клиенты) проверяется отдельно
  и не выводится из успешного локального Git.
- 64-символьный SHA используется как идентификатор целиком; сокращение
  допустимо только для отображения.
- Защищённые локальные архивы и инструменты проверки не публикуются, поэтому
  внешний читатель может проверить карты и историю, но не локальные backup-файлы.

## Файлы раздела

- [`commit-mapping.jsonl`](commit-mapping.jsonl) — историческая карта
  Original service SHA-1 → Imported SHA-1, 1194 записи.
- [`sha256-mapping.jsonl`](sha256-mapping.jsonl) — карта SHA-1 → SHA-256,
  1200 записей root → checkpoint.
- [`CHANGELOG-backend.md`](CHANGELOG-backend.md) — исторические релизные записи
  backend без изменений.
- [`CHANGELOG-frontend.md`](CHANGELOG-frontend.md) — исторические релизные
  записи frontend без изменений.
- [`CHANGELOG-bot.md`](CHANGELOG-bot.md) — исторические релизные записи bot без
  изменений.
- [`../../scripts/history/verify-sha256-map.py`](../../scripts/history/verify-sha256-map.py) —
  компактная read-only проверка карт без внешних зависимостей.
