# Kaspi Tech Studio

Модульное статическое **SPA-приложение (без Node.js и бандлера)** для анализа и сравнения техники Казахстана на **Kaspi.kz** и **DNS-Shop.kz** по **25 категориям** в 4 группах.

- **Живой сайт:** [https://bench.showalove.ru](https://bench.showalove.ru)

## Категории (25 в 4 группах)

- **ПК-комплектующие (10):** `monitors`, `cpus`, `gpus`, `motherboards`, `ram`, `ssds`, `hdds`, `psu`, `coolers`, `cases`
- **Ноутбуки и гаджеты (4):** `laptops`, `smartphones`, `tablets`, `tvs`
- **Периферия (4):** `mice`, `keyboards`, `headphones`, `controllers`
- **Техника для дома и кухни (7):** `fridges`, `washers`, `vacuums`, `robot_vacuums`, `coffee`, `kettles`, `meat_grinders`

## Архитектура

- **App Shell (`web/`):** лёгкий `index.html`, стили (`assets/theme.css`, `assets/app.css`) и 5 ES-модулей (`icons.js`, `utils.js`, `app.js`, `hub.js`, `category.js`) — всего **7 ассетов**.
- **Ленивые статические данные (`studio/data/`):** загружаются по требованию:
  - `data/manifest.json` — сводка хаба, 4 группы, количество моделей по магазинам, скидки и карточки Sweet Spot / Народный выбор.
  - `data/methodology.json` — методики расчёта индекса 0–100 для всех 25 категорий.
  - `data/categories/<slug>.json` — очищенные записи, пресеты и аудит каждой из 25 категорий (включая опциональное поле старой цены `op` для бейджей скидок `−N%`).
- **Чистые URL:** `/`, `/monitors`, `/gpus`, `/laptops`, `/coffee` (явные `301`-редиректы со старых `*.html` и `/global_monitors` → `/monitors` через `_redirects`, SPA-фолбэк Cloudflare Pages без `404.html`).
- **Интерфейс:**
  - Светлая и тёмная темы «Лабораторный даташит», шрифты `IBM Plex` / `Inter`, быстрая палитра `Ctrl+K`.
  - Раздельные **цветные кривые Парето по магазинам** (`Kaspi.kz` красный `#dc2626`, `DNS-Shop.kz` синий `#2563eb`) + пунктирная общая граница и бейджи скидок `−N%` со старой ценой `op`.
  - **Decision-First мобильный UX (`<= 680px`):** сегментные вкладки `Ступени Парето` (по умолчанию) / `Каталог` / `График`, логарифмический ползунок бюджета, пара карточек «Оптимум в бюджет» + «Шаг вверх», вертикальная **Лестница Парето** (доступна и на десктопе через переключатель `Карта 2D` / `Лестница Парето`) и нижняя шторка фильтров (Bottom-Sheet).

## Импорт данных

Источники для сборки категорий объединяются локально:

- Выгрузки **Kaspi.kz** (`data/*_raw.jsonl` и `kaspi_monitors_*`).
- Офлайн-импорт снимка **DNS-Shop.kz** из локальной SQLite-базы через `dns_sqlite_import.py` (без сетевых запросов в анализаторах).

## Структура репозитория

В ветке `main` хранится только исходный код, SPA-оболочка (`web/`), анализаторы и тесты. В `.gitignore` исключены `data/`, `studio/`, `linux_upgrade/` и корневые выгрузки `kaspi_*`.

Публикация выполняется в отдельную **orphan-ветку `deploy`** через `publish.py` (один чистый коммит-снимок без раздувания `main`), из которой Cloudflare Pages разворачивает [https://bench.showalove.ru](https://bench.showalove.ru).

## Локальный запуск

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

```bash
# 1. Импортировать свежие данные DNS-Shop.kz из локальной SQLite-базы (при обновлении снимка)
.venv/bin/python dns_sqlite_import.py

# 2. Собрать SPA-оболочку и studio/data/ для хаба и 25 категорий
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
