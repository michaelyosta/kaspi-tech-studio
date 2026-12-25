---
name: add-category
description: >-
  Use this skill when adding a new product category to Pareto or integrating a
  new legal store feed into an existing category, keeping importers, analyzers,
  8-criterion methodology, SPA build, icons, Cloudflare Pages `/api/report`,
  publish validation, tests, and documentation synchronized.
---

# Добавление новой категории (или магазина) в Pareto

## 1. Продуктовая проверка

1. Прочитай `PRODUCT.md`: убедись, что категория (или новый магазин) приносит реальную пользу покупателям в Казахстане и не нарушает раздел *«Что мы ОСОЗНАННО НЕ делаем сейчас»*.
2. Зафиксируй `slug` (`snake_case`, латиница) и группу (`pc`, `devices`, `peripherals`, `home`).

## 2. Импорт данных

- Для офлайн-снимка DNS: найди точные leaf-slugs в `/home/misa/Документы/Проект по умолчанию/dns-shop-parser/data/store.sqlite` строго read-only (`?mode=ro`), добавь запись в `CATEGORY_SPECS` в `dns_sqlite_import.py` и выполни:
  ```bash
  .venv/bin/python dns_sqlite_import.py
  ```
- Проверь, что в выгруженном `data/dns_<slug>_raw.jsonl` есть `specs_by_name` и нет неразрешённых брендов (`MULTI_WORD_BRANDS` при необходимости).
- **Запрещено** читать, импортировать или запускать `dns_parser.py` / `store_crawler.py` или любые обходы Cloudflare. При подключении нового магазина используй только легальные/открытые фиды.

## 3. Анализатор домена

Создай `analyzers/<slug>.py` с соблюдением всех инвариантов:

- Чистый индекс качества `idx` (`0–100`) и **ровно 8 подкритериев** `sc` (никакой цены `p`, `op`, скидок, рейтинга или отзывов в `idx` и `sc`; доверие `tr` — отдельное поле).
- Store-scoped дедупликация через `apply_dedup_and_pareto` (магазины не схлопываются между собой).
- Честная достоверность `cf`: каждая эвристика и каждое отсутствующее поле выставляют флаг на самой модели.
- Жёсткие ограничения пресетов (работают и при включённом фильтре «Избранное»).
- Сохранение результатов через `save_category_outputs()`.

Зарегистрируй анализатор в `analyzers/__init__.py`: добавь импорт и ключ в `ANALYZERS` (а если источник только DNS — также в `DNS_ONLY_SLUGS`).

## 4. Методика (`N × 8`)

Добавь запись в `analyzers/methodology.py`: ровно **8 критериев**, совпадающих 1-в-1 со `score_labels` в `cfg` анализатора (порядок, смысл и непустые пояснения).

## 5. Синхронизировать все точки регистрации

Пройди по каждому файлу — ни один нельзя пропустить:

1. `build_studio.py`: `CATEGORY_GROUPS`, `STUDIO_NAV`, `SVG_PATHS` (иконка Lucide `stroke-width="1.5"`).
2. `web/assets/icons.js`: парная запись в `SVG_PATHS`.
3. `web/functions/api/report.js`: добавь `slug` в `ALLOWED_CATEGORIES`.
4. `serve.py`: добавь `slug` в fallback `_STUDIO_CATEGORY_SLUGS`.
5. `publish.py`: добавь `slug` в `EXPECTED_CATEGORY_SLUGS`.

## 6. Тесты и документация

1. Обнови `tests/test_studio_build.py` (`EXPECTED_SLUGS`, ожидаемое число категорий, групп и правил `_redirects`).
2. Добавь юнит-тесты для `<slug>`: чистота индекса (без цены/рейтинга), жёсткие ограничения пресетов, фильтрация спама/мусора, флаги `cf` при неполных/эвристических полях.
3. Обнови счётчики и список категорий в `PRODUCT.md`, `AGENTS.md` и `README.md`.

## 7. Верификация

```bash
.venv/bin/python -m analyzers <slug> && \
.venv/bin/python build_studio.py && \
.venv/bin/python -m unittest discover -s tests -v
```

Все проверки должны завершиться `OK`, включая выравнивание методики `N × 8`, CSP SHA-256 и права `0o644` в `studio/`. Для выката используй скилл [release-pareto](../release-pareto/SKILL.md).
