---
name: triage-reports
description: >-
  Use this skill when checking, triaging, reproducing, fixing, or closing
  user-submitted data, price, duplicate, or specification error reports in
  Pareto's Cloudflare D1 database `pareto-feedback` (`reports` table).
---

# Триаж жалоб пользователей (Cloudflare D1 `pareto-feedback`)

Перед правками сверься с `PRODUCT.md` — чистый индекс качества `idx`, честная достоверность `cf` и запрет на обходы антибот-защит остаются в силе.

## 1. Выгрузить открытые жалобы

Через Cloudflare MCP (`cloudflare_cloudflare`: `d1_studio` / `execute`), Account ID `0baaa2f66f3e446333cd202f719d625d`, D1 Database `pareto-feedback` (`c8406335-a577-4b2c-bf71-94901e99010a`):

```sql
SELECT id, created_at, category, item_id, item_title, store, price,
       reason, field_name, current_value, suggested_value, note, page_url
FROM reports
WHERE status = 'open'
ORDER BY created_at DESC
LIMIT 50;
```

## 2. Классифицировать и сгруппировать

Раздели по `category` и `reason` (`price_outdated`, `wrong_spec`, `duplicate`, `scam_spam`, `other`):

- **Воспроизводимые баги парсинга / скоринга / арбитража** — исправляем в коде анализаторов или `build_studio.py::compute_cross_store_deals()`.
- **Устаревшие цены снимка** — фиксируем как известное ограничение снимка (`dismissed` с пояснением либо плановое обновление офлайн-источника). Не запускай `kaspi_scraper.py` без явного запроса пользователя.
- **Спам / невалидные / неподтверждаемые жалобы** — закрывай со статусом `dismissed` и короткой причиной.

## 3. Воспроизвести локально

1. Найди карточку по `item_id` / `item_title` в `studio/data/categories/<slug>.json`.
2. Проверь исходные данные в `data/` (для DNS-дампа открывай `/home/misa/Документы/Проект по умолчанию/dns-shop-parser/data/store.sqlite` строго read-only `?mode=ro`).
3. **Запрещено** читать, импортировать или выполнять `dns_parser.py`, `store_crawler.py` или любой код обхода Cloudflare.

## 4. Исправить первопричину и защитить тестом

- Правь нужный модуль: `analyze_monitors.py`, `analyzers/<slug>.py`, `analyzers/common.py` или `build_studio.py::compute_cross_store_deals()`.
- Сохраняй инварианты:
  - `idx` (`0–100`) и 8 подкритериев `sc` не содержат цену (`p`), `op`, скидки, рейтинг и отзывы;
  - Kaspi.kz и DNS-Shop.kz не схлопываются друг в друга при дедупликации;
  - эвристики и пропущенные поля ставят флаг на самой модели, снижая `cf`.
- Добавь целевой регрессионный тест в `tests/`.

## 5. Пересобрать, проверить и выкатить

```bash
# Для мониторов:
.venv/bin/python analyze_monitors.py
# Для остальных категорий:
.venv/bin/python -m analyzers <slug>
# Сборка и полный прогон тестов:
.venv/bin/python build_studio.py && .venv/bin/python -m unittest discover -s tests -v
```

Затем опубликуй изменения по скиллу [release-pareto](../release-pareto/SKILL.md).

## 6. Закрыть обработанные записи в D1

```sql
-- После исправления и выката:
UPDATE reports
SET status = 'fixed', resolution_note = '<краткое описание фикса и хэш коммита>'
WHERE id = <ID>;

-- Если жалоба не подтвердилась / устарел снимок / спам:
UPDATE reports
SET status = 'dismissed', resolution_note = '<краткая причина>'
WHERE id = <ID>;
```

Убедись контрольным `SELECT COUNT(*) FROM reports WHERE status = 'open';`, что разобранные ID закрыты.
