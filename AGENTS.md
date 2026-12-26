# AGENTS.md — Контракт для ИИ-агентов (Pareto)

## Правило №1 — Прочитай `PRODUCT.md` первым

> **Перед началом любой задачи** (планирование, проектирование, новые фичи, дизайн, рефакторинг) **ОБЯЗАТЕЛЬНО прочитай [`PRODUCT.md`](./PRODUCT.md)**.

- Сверяй любую идею (включая предложения пользователя) с разделом *«Что мы ОСОЗНАННО НЕ делаем сейчас»* в `PRODUCT.md`.
- Если задача ведёт к «мартышкиному труду», преждевременной монетизации, нарушению чистоты индекса или раздуванию интерфейса — **прямо и аргументированно возрази**, предложи более здравую альтернативу и не выполняй бессмысленную работу молча.
- При изменении продуктовых решений, домена, состава категорий или дорожной карты обновляй `PRODUCT.md` в том же коммите.

---

## Архитектура и карта файлов

- **Zero-Node стек:** Python (`.venv/bin/python`) + чистые ES-модули (`web/`) + Cloudflare Pages & Pages Functions + Cloudflare D1. Node.js не установлен и не нужен.
- **Ключевые модули:**
  - `store_scrapers/` — вежливые скраперы без обхода защит для `Technodom.kz`, `Shop.kz` и `Sulpak.kz` (честный `User-Agent`, `BlockedError` на `403`/challenge, `--workers 1..4`, фильтр уценок/витринных `(SN:...)`/`RDU`).
  - `dns_sqlite_import.py` — офлайн-импорт снимка DNS-Shop.kz из локальной SQLite-базы.
  - `analyze_monitors.py` — анализатор мониторов (Kaspi.kz + DNS-Shop.kz).
  - `analyzers/*.py` — анализаторы остальных категорий; `analyzers/__init__.py` (реестр 25 категорий), `analyzers/common.py` (общая математика, дедупликация, `cf`), `analyzers/methodology.py` (методика `25×8`).
  - `build_studio.py` — сборщик SPA-оболочки в `studio/`, расчёт `compute_cross_store_deals()`, синхронизация `web/functions/` → `studio/functions/`, генерация динамического CSP SHA-256.
  - `web/index.html` и `web/assets/{theme.css,app.css,icons.js,utils.js,app.js,hub.js,category.js}` — 7 ассетов App Shell.
  - `web/functions/api/report.js` — Cloudflare Pages Function `POST /api/report` (запись жалоб в `env.DB`).
  - `serve.py` — локальный dev/QA-сервер с паритетом Cloudflare Pages (блокирует `/functions/*` с `404` и эмулирует `POST /api/report`).
  - `publish.py` — валидация бандла и публикация в orphan-ветку `deploy`.
  - `tests/` — автотесты (`unittest`).

---

## Инварианты данных и скоринга (нарушать запрещено)

1. **Чистый индекс качества (`idx`, `0–100`):** **НИКОГДА** не включать цену (`p`), старую цену (`op`), скидку, рейтинг или количество отзывов в `idx` и 8 подкритериев `sc`. Доверие (`tr`) — отдельное поле.
2. **Методика `25 × 8`:** в `analyzers/methodology.py` ровно 25 категорий × 8 критериев, совпадающих 1-в-1 со `score_labels`. При добавлении категории синхронно обновлять `analyzers/__init__.py`, `analyzers/methodology.py`, `build_studio.py` и `ALLOWED_CATEGORIES` в `web/functions/api/report.js`.
3. **Store-scoped дедупликация:** карточки разных магазинов (`Kaspi.kz`, `DNS-Shop.kz`, `Technodom.kz`, `Shop.kz`, `Sulpak.kz`) не схлопываются друг в друга. Кросс-магазинный арбитраж по всем парам выполняется строго в `build_studio.py::compute_cross_store_deals()`. Уценки и витринные образцы (`+` в ID, `(SN:...)`, `(Витрина)`, `RDU`, `восстановленный`, `б/у`) отсекаются на уровне скрапера и `load_extra_store_raws()`.
4. **Честная достоверность (`cf`):** эвристики и отсутствующие поля обязаны ставить флаги на самой модели (не только в счётчиках аудита), чтобы `compute_spec_confidence` не завышал `cf`.
5. **Жёсткие ограничения пресетов:** несовместимые товары исключаются всегда, включая активный фильтр «Избранное».
6. **Источники и безопасность данных:**
   - Kaspi-скрапер (`kaspi_scraper.py`) не запускать и не менять без явного запроса; сохранять защиту от обнуления каталога и подмены даты свежести цен.
   - Локальную SQLite DNS (`/home/misa/Документы/Проект по умолчанию/dns-shop-parser/data/store.sqlite`) открывать строго read-only (`?mode=ro`).
   - **ЗАПРЕЩЕНО** читать, импортировать или выполнять `dns_parser.py`, `store_crawler.py` или любой код обхода Cloudflare/антибот-защит.

---

## Инварианты UI/UX и безопасности

- **Тема и типографика:** тёмная тема Obsidian (`#0d0e10`, `#141518`, `#1a1b1f`) по умолчанию + светлая с контрастом WCAG AA (`>= 4.5:1`); зафиксированная пара шрифтов `IBM Plex Sans` + `IBM Plex Mono` (без `Inter`, без кнопки переключения шрифта, без серифных заголовков), веса `400/500/600`; SVG-логотип Logo #3 (`paretoLogoSvg` в `web/assets/icons.js`).
- **Unslop:** ноль эмодзи, ноль CSS-градиентов, ноль `transition: all`, иконки Lucide `stroke-width="1.5"`, тихий монохромный флажок `[⚑]` только в шапке инспектора.
- **Мобильный UX (`<= 680px`):** без горизонтального скролла; 3 вкладки в фиксированной нижней панели (`Парето` [default] | `Находки` | `Каталог`); однослойный стек `Escape`: `#cmdPaletteModal` → `#filterSheet` → `#methodologyModal` → `#compareModal`/`#auditModal` → `#reportPopover` → `#inspectorDrawer`.
- **Чистота интерфейса (v4.2):** на ПК ноль вкладок видов анализа — крупная Карта Парето (`clamp(480px, 60vh, 660px)`) первым экраном, тумблер `Единая линия | По магазинам`; весовые профили, 8 ползунков, оси и аудит спрятаны в `#geekPanel` (`Для гиков`), на главной полосе только жёсткие ограничения совместимости (`constraints`).
- **XSS / CSV / CSP:** обязательны `esc()`, `safeUrl()`, `csvCell()`. Запрещён `'unsafe-inline'` в `script-src` — использовать динамический SHA-256 хеш в `build_studio.py`.

---

## Инфраструктура Cloudflare и триаж жалоб (D1)

- **Account ID:** `0baaa2f66f3e446333cd202f719d625d`
- **Pages Project:** `kaspi-tech-studio` (`production_branch: "deploy"`, `uses_functions: true`)
- **Домены:** `https://pareto.showalove.ru` (основной), `https://bench.showalove.ru` (алиас)
- **D1 Database:** `pareto-feedback`, UUID `c8406335-a577-4b2c-bf71-94901e99010a`, binding `DB`, таблица `reports` (`reason` ∈ `price_outdated | wrong_spec | duplicate | scam_spam | other`).
- **При правке `web/functions/api/report.js`:** сохранять проверку `Origin`, honeypot (`website`), rate limits (`1/10s`, `15/h`), параметризованные SQL-запросы и сверяться с правилом `cloudflare/rules/workers.md`.
- **Готовые SQL для триажа через Cloudflare MCP (`cloudflare_cloudflare`):**
  ```sql
  -- Просмотр открытых жалоб
  SELECT id, created_at, category, item_id, item_title, store, price, reason, field_name, current_value, suggested_value, note
  FROM reports
  WHERE status = 'open'
  ORDER BY created_at DESC;

  -- Закрытие жалобы после правки и деплоя (или status = 'dismissed')
  UPDATE reports
  SET status = 'fixed', resolution_note = 'Краткое описание правки'
  WHERE id = <ID>;
  ```

---

## Сборка, тестирование, Git и деплой

```bash
.venv/bin/python build_studio.py
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python serve.py
.venv/bin/python publish.py
```

- **Запрещено коммитить в `main`:** `data/`, `studio/`, `.venv/`, `linux_upgrade/`, корневые `kaspi_monitors_*`, `kaspi_catalog_raw.json`.
- **Запрещено в `studio/`:** `404.html`, редиректы `/index.html / 301` или `/* /index.html 200`, права отличные от `0o644`.
- **Деплой Cloudflare Pages:** `publish.py` делает force-push orphan-ветки `deploy`, что не всегда автоматически триггерит webhook. После `publish.py` явно запустить деплой:
  `POST /accounts/0baaa2f66f3e446333cd202f719d625d/pages/projects/kaspi-tech-studio/deployments` с телом `{"branch": "deploy"}`, затем проверить живые маршруты и API через `curl`.
- **Коммуникация:** отвечать пользователю кратко на русском языке, со ссылками `file://` на затронутые файлы.
- **Проектные runbook-скиллы:** [triage-reports](./.agents/skills/triage-reports/SKILL.md), [add-category](./.agents/skills/add-category/SKILL.md), [release-pareto](./.agents/skills/release-pareto/SKILL.md).
