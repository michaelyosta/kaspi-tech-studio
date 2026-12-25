---
name: release-pareto
description: >-
  Use this skill when building, testing, verifying Git hygiene, publishing the
  orphan `deploy` branch, triggering Cloudflare Pages deployment, and running
  live production smoke checks for Pareto (`https://pareto.showalove.ru`).
---

# Релиз и деплой Pareto (`https://pareto.showalove.ru`)

Используй только когда изменились данные, анализаторы, `web/`, `web/functions/` или `build_studio.py` (для правок только в `*.md` / `.agents/` деплой не нужен).

## 1. Сборка и полный прогон тестов

```bash
.venv/bin/python build_studio.py && .venv/bin/python -m unittest discover -s tests -v
```

Убедись, что:
- все тесты завершились `OK`;
- в `studio/` нет `404.html`, циклических редиректов и прав отличных от `0o644`;
- динамический CSP SHA-256 хеш в `studio/_headers` совпадает с inline-скриптом `studio/index.html` (без `'unsafe-inline'` в `script-src`).

## 2. Проверка чистоты `main` и пуш

```bash
git status -sb
git ls-files | grep -E '^(data/|studio/|\.venv/|linux_upgrade/|kaspi_monitors_|kaspi_catalog_raw\.json)' || echo "CLEAN"
```

Должно вывести `CLEAN`. Закоммить только исходники/тесты/доки и отправь `git push origin main`.

## 3. Публикация orphan-ветки `deploy`

При сомнениях сначала прогони `--dry-run`, затем боевой запуск:

```bash
.venv/bin/python publish.py --dry-run
.venv/bin/python publish.py
```

`publish.py` валидирует структуру SPA, `functions/api/report.js`, манифест, методику, размеры JSON (`< 24 МиБ`), собирает чистый orphan-коммит и делает force-push `origin deploy:deploy`.

## 4. Обязательный триггер деплоя Cloudflare Pages

Force-push orphan-ветки `deploy` не всегда автоматически запускает webhook Pages. Явно запусти деплой через Cloudflare MCP (`cloudflare_cloudflare::execute`):

- `POST /accounts/0baaa2f66f3e446333cd202f719d625d/pages/projects/kaspi-tech-studio/deployments` с телом `{"branch": "deploy"}`.
- Дождись успеха, опрашивая `GET /accounts/0baaa2f66f3e446333cd202f719d625d/pages/projects/kaspi-tech-studio/deployments/<id>` до `latest_stage.status == "success"`.

## 5. Живая проверка продакшена (`curl`)

```bash
for path in "/" "/monitors" "/gpus" "/laptops" "/data/manifest.json" "/data/categories/monitors.json"; do
  printf "%s -> " "$path"
  curl -sS -o /dev/null -w "%{http_code}\n" "https://pareto.showalove.ru${path}"
done
printf "bench alias -> "
curl -sS -o /dev/null -w "%{http_code}\n" "https://bench.showalove.ru/"

# Проверка Pages Function без записи в D1 (honeypot должен вернуть 400 invalid_request):
curl -sS -w "\nHTTP %{http_code}\n" -X POST "https://pareto.showalove.ru/api/report" \
  -H "Content-Type: application/json" \
  -H "Origin: https://pareto.showalove.ru" \
  -d '{"website":"smoke","category":"monitors","item_id":"x","item_title":"x","reason":"other"}'
```

Если менялся `web/functions/api/report.js`, дополнительно отправь реальный smoke-запрос (без `website`), убедись в `HTTP 201` и появлении строки в D1 `pareto-feedback`, затем сразу удали её:

```sql
DELETE FROM reports WHERE id = <SMOKE_ID>;
```
