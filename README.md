# Pareto (Kaspi Tech Studio)

*Точка, где заканчивается переплата.*

Модульное статическое **SPA-приложение (без Node.js и бандлера)** для анализа и сравнения техники Казахстана по **5 магазинам** (**Kaspi.kz**, **DNS-Shop.kz**, **Shop.kz**, **Sulpak.kz**, **Technodom.kz**) и **26 категориям** в 4 группах.

- **Живой сайт:** [https://pareto.showalove.ru](https://pareto.showalove.ru) (алиас: [https://bench.showalove.ru](https://bench.showalove.ru))

## Документация

- [PRODUCT.md](./PRODUCT.md) — продуктовый компас: миссия, анти-busywork правила, roadmap и цикл обратной связи.
- [AGENTS.md](./AGENTS.md) — контракт и инварианты для ИИ-агентов (читать вместе с `PRODUCT.md` перед любой задачей).

## Категории (26 в 4 группах)

- **ПК-комплектующие (10):** `monitors`, `cpus`, `gpus`, `motherboards`, `ram`, `ssds`, `hdds`, `psu`, `coolers`, `cases`
- **Ноутбуки и гаджеты (5):** `laptops`, `smartphones`, `tablets`, `tvs`, `tv_boxes` (Приставки для ТВ / медиаплееры)
- **Периферия (4):** `mice`, `keyboards`, `headphones`, `controllers`
- **Техника для дома и кухни (7):** `fridges`, `washers`, `vacuums`, `robot_vacuums`, `coffee`, `kettles`, `meat_grinders`

## Архитектура

- **App Shell (`web/`):** лёгкий `index.html`, стили (`assets/theme.css`, `assets/app.css`) и 5 ES-модулей (`icons.js`, `utils.js`, `app.js`, `hub.js`, `category.js`) — всего **7 ассетов**, плюс Cloudflare Pages Function `functions/api/report.js` (`POST /api/report` → D1 `pareto-feedback`).
- **Ленивые статические данные (`studio/data/`):** загружаются по требованию:
  - `data/manifest.json` — сводка хаба, 4 группы, количество моделей по магазинам, скидки, кросс-магазинные находки (`top_deals`) и карточки Sweet Spot / Народный выбор.
  - `data/methodology.json` — методики расчёта индекса 0–100 для всех 26 категорий.
  - `data/categories/<slug>.json` — очищенные записи, пресеты, арбитражные находки и аудит каждой из 26 категорий (включая опциональное поле старой цены `op` для бейджей скидок `−N%`).
- **Чистые URL:** `/`, `/monitors`, `/gpus`, `/laptops`, `/coffee` (явные `301`-редиректы со старых `*.html` и `/global_monitors` → `/monitors` через `_redirects`, SPA-фолбэк Cloudflare Pages без `404.html`).
- **Интерфейс (Pareto v4.2):**
  - Тёмная тема **Obsidian** по умолчанию (+ светлая с WCAG AA), шрифты `IBM Plex` / `Inter`, SVG-логотип Logo #3, быстрая палитра `Ctrl+K`.
  - **3-шаговое объяснение Парето прямо на хабе**, живой пример отсечения переплаты и модели-якоря в «Как считается», ориентиры под каждым из 8 баллов в инспекторе.
  - **Deal Radar (5 магазинов):** поиск идентичных моделей с заметной разницей в цене между любыми парами из `Kaspi.kz`, `DNS-Shop.kz`, `Shop.kz`, `Sulpak.kz`, `Technodom.kz` (строгий матч MPN/модельных слов/комплектаций/объёмов и фолбэк на скидки `op`).
  - Крупная **Карта Парето первым экраном без лишних вкладок**: явный переключатель **`Единая линия` | `По магазинам`**, интерактивное полотно (**drag-to-zoom, pan, `Ctrl/Meta+wheel`, pinch-to-zoom, «Фокус: Выгодная зона»**), динамическая «Выгодная зона» от реального `Sweet Spot`, **8-лучевой радар** сравнения.
  - **Режим «Для гиков»:** стабильный базовый индекс на главной полосе (видны только жёсткие ограничения совместимости вроде `AM5 / DDR5`); весовые профили, 8 ручных ползунков, оси, `Только Парето`, `Лог. цена`, экспорт PNG и аудит данных раскрываются по кнопке `Для гиков`.
  - Понятные вердикты (`Топ-N%`, `Лучше N%`, `Нижний сегмент`), тихий флажок `[⚑]` в шапке инспектора с живой отправкой ошибок в Cloudflare D1 (`pareto-feedback`).
  - **Мобильный UX (`<= 680px`):** фиксированная нижняя панель из 3 вкладок (`Парето` по умолчанию | `Находки` | `Каталог`), карусель Deal Radar на хабе, карточка выбранной точки под графиком, логарифмический ползунок бюджета и нижняя шторка фильтров (Bottom-Sheet).

## Импорт данных

Источники для сборки категорий объединяются локально:

- Выгрузки **Kaspi.kz** (`data/*_raw.jsonl` и `kaspi_monitors_*`).
- Офлайн-импорт снимка **DNS-Shop.kz** из локальной SQLite-базы через `dns_sqlite_import.py` (строго `?mode=ro`).
- Вежливый сбор открытых каталогов **Technodom.kz**, **Shop.kz** и **Sulpak.kz** через `store_scrapers/` (без обхода защит, с фильтром уценки/витрин и многопоточным `--workers 1..4`):
  ```bash
  .venv/bin/python -m store_scrapers --stores technodom,shopkz,sulpak --categories all --delay 0.25 --workers 3
  ```

## Структура репозитория

В ветке `main` хранится только исходный код, SPA-оболочка (`web/`), анализаторы и тесты. В `.gitignore` исключены `data/`, `studio/`, `linux_upgrade/` и корневые выгрузки `kaspi_*`.

Публикация выполняется в отдельную **orphan-ветку `deploy`** через `publish.py` (один чистый коммит-снимок без раздувания `main`), из которой Cloudflare Pages разворачивает [https://pareto.showalove.ru](https://pareto.showalove.ru).

## Локальный запуск

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

```bash
# 1. Импортировать свежие данные DNS-Shop.kz из локальной SQLite-базы (при обновлении снимка)
.venv/bin/python dns_sqlite_import.py

# 2. Собрать SPA-оболочку и studio/data/ для хаба и 26 категорий
.venv/bin/python build_studio.py

# 3. Запустить локальный dev/QA-сервер с паритетом Cloudflare Pages
.venv/bin/python serve.py

# 4. Запустить тесты
.venv/bin/python -m unittest discover -s tests
```

## Обновление и деплой

```bash
.venv/bin/python publish.py
```

Скрипт запускает `build_studio.py`, прогоняет тесты, валидирует бандл (`index.html`, `7` ассетов, `manifest.json`, `methodology.json` на `25` ключей, `25` валидных категорий `< 24 МиБ`, отсутствие `404.html`, старых `global_monitors*`/`monitors-db.js`, лишних `*.html` и временных файлов), создаёт чистый orphan-коммит в `deploy` и выполняет `git push --force origin deploy:deploy`.

Полезные флаги:

- `--dry-run` — собрать, проверить и обновить локальный `refs/heads/deploy` без `git push`.
- `--skip-build` — пропустить сборку и опубликовать текущий `studio/`.
- `--skip-tests` — пропустить запуск `unittest`.
