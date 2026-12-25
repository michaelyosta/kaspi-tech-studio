# Kaspi Tech Studio

Модульное статическое **SPA-приложение (без Node.js и бандлера)** для анализа и сравнения комплектующих/техники Kaspi и DNS, а также единой международной базы мониторов.

- **Живой сайт:** [https://bench.showalove.ru](https://bench.showalove.ru)

## Архитектура

- **App Shell (`web/`):** один лёгкий `index.html`, общие стили (`assets/theme.css`, `assets/app.css`) и нативные ES-модули (`icons.js`, `utils.js`, `app.js`, `hub.js`, `category.js`, `monitors-db.js`).
- **Ленивые статические данные (`studio/data/`):** каждая категория и единая база мониторов загружаются по требованию:
  - `data/manifest.json` — сводка хаба, группы и карточки Sweet Spot / Народный выбор.
  - `data/methodology.json` — методики оценки всех 18 разделов.
  - `data/categories/<slug>.json` — 17 категорий Kaspi/DNS.
  - `data/global_monitors.json` — объединённый индекс Open DB + Kaspi/DNS.
- **Чистые URL:** `/`, `/gpus`, `/meat_grinders`, `/global_monitors` (с явными `301`-редиректами со старых `*.html` через `_redirects` и нативным SPA-фолбэком Cloudflare Pages без `404.html`).
- **Интерфейс:** светлая и тёмная темы «Лабораторный даташит», переключение шрифтов `IBM Plex` / `Inter`, быстрая палитра `Ctrl+K`, прозрачный индекс 0–100 без цены, границы Парето, полная адаптация под мобильные экраны.

## Структура репозитория

В ветке `main` хранится только исходный код, SPA-оболочка (`web/`), анализаторы и тесты. В `.gitignore` исключены:

- `data/` — локальные сырые датасеты и кэши парсеров.
- `studio/` — собранный SPA-бандл (`index.html`, `assets/`, `data/`, `_redirects`, `_headers`, `robots.txt`).
- `linux_upgrade/` — несвязанный локальный каталог.
- Корневые выгрузки и артефакты анализа мониторов (`kaspi_catalog_raw.json`, `kaspi_monitors_*`).

Публикация идёт в отдельную **orphan-ветку `deploy`** через `publish.py` (всегда ровно один коммит-снимок, без раздувания истории `main`), из которой Cloudflare Pages разворачивает [https://bench.showalove.ru](https://bench.showalove.ru).

## Локальный запуск

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Экспорт данных, сборка SPA и локальный сервер:

```bash
# 1. Экспортировать studio/data/global_monitors.json и meta (офлайн)
.venv/bin/python global_monitors.py --offline

# 2. Собрать SPA-оболочку и studio/data/ для хаба и 17 категорий
.venv/bin/python build_studio.py

# 3. Запустить локальный dev/QA-сервер с паритетом Cloudflare Pages
.venv/bin/python serve.py

# 4. Запустить все тесты
.venv/bin/python -m unittest discover -s tests
```

## Обновление и деплой одной командой

```bash
.venv/bin/python publish.py --with-global
```

Скрипт при `--with-global` сначала пересобирает `global_monitors.json` и `data/global_monitors_meta.json`, затем запускает `build_studio.py`, прогоняет тесты, валидирует структуру SPA (наличие `index.html`, `assets/*`, `data/*`, `_redirects`, `_headers`, `robots.txt`, отсутствие `404.html`, лишних `*.html`, `_probe_*`/`_shot_*` и файлов > 24 МиБ), создаёт чистый orphan-коммит в `deploy` и делает `git push --force origin deploy:deploy`.

Полезные флаги:

- `--with-global` — предварительно пересобрать `global_monitors.json` через `global_monitors.py --offline`.
- `--dry-run` — собрать, проверить и обновить локальный `refs/heads/deploy` без `git push`.
- `--skip-build` — пропустить сборку и опубликовать текущий `studio/`.
- `--skip-tests` — пропустить запуск `unittest`.
