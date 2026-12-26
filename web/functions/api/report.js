/**
 * Cloudflare Pages Function: POST /api/report
 * Stores lightweight user data-error reports in Cloudflare D1 binding `env.DB`.
 */

const ALLOWED_CATEGORIES = new Set([
  "monitors",
  "cpus",
  "gpus",
  "motherboards",
  "ram",
  "ssds",
  "hdds",
  "psu",
  "coolers",
  "cases",
  "laptops",
  "smartphones",
  "tablets",
  "tvs",
  "mice",
  "keyboards",
  "headphones",
  "controllers",
  "fridges",
  "washers",
  "vacuums",
  "robot_vacuums",
  "coffee",
  "kettles",
  "meat_grinders",
]);

const ALLOWED_REASONS = new Set([
  "price_outdated",
  "wrong_spec",
  "duplicate",
  "scam_spam",
  "other",
]);

const ALLOWED_EXACT_ORIGINS = new Set([
  "https://pareto.showalove.ru",
  "https://bench.showalove.ru",
  "https://kaspi-tech-studio.pages.dev",
]);

const MAX_BODY_BYTES = 8192;
const RATE_LIMIT_HOUR_MAX = 15;

function jsonResponse(payload, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      ...extraHeaders,
    },
  });
}

function isAllowedOrigin(origin) {
  if (!origin) return true;
  if (ALLOWED_EXACT_ORIGINS.has(origin)) return true;
  try {
    const u = new URL(origin);
    if (u.protocol === "https:" && u.hostname.endsWith(".kaspi-tech-studio.pages.dev")) {
      return true;
    }
    if (
      (u.protocol === "http:" || u.protocol === "https:") &&
      (u.hostname === "127.0.0.1" || u.hostname === "localhost")
    ) {
      return true;
    }
  } catch {
    return false;
  }
  return false;
}

function corsHeaders(origin) {
  if (!origin || !isAllowedOrigin(origin)) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function cleanStr(val, maxLen) {
  if (typeof val !== "string") return "";
  return val.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "").trim().slice(0, maxLen);
}

async function hashIp(ip) {
  const raw = `${ip || "unknown"}|pareto-report-v1`;
  const data = new TextEncoder().encode(raw);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export function onRequestGet() {
  return jsonResponse(
    { ok: false, error: "method_not_allowed" },
    405,
    { Allow: "POST, OPTIONS" }
  );
}

export function onRequestOptions(context) {
  const origin = context.request.headers.get("Origin") || "";
  if (origin && !isAllowedOrigin(origin)) {
    return jsonResponse({ ok: false, error: "forbidden_origin" }, 403);
  }
  return new Response(null, {
    status: 204,
    headers: {
      "Cache-Control": "no-store",
      ...corsHeaders(origin),
    },
  });
}

export async function onRequestPost(context) {
  const { request, env } = context;
  const origin = request.headers.get("Origin") || "";
  if (origin && !isAllowedOrigin(origin)) {
    return jsonResponse({ ok: false, error: "forbidden_origin" }, 403);
  }
  const ch = corsHeaders(origin);

  const ct = (request.headers.get("Content-Type") || "").toLowerCase();
  if (!ct.includes("application/json")) {
    return jsonResponse({ ok: false, error: "invalid_content_type" }, 415, ch);
  }

  const contentLen = Number(request.headers.get("Content-Length") || 0);
  if (Number.isFinite(contentLen) && contentLen > MAX_BODY_BYTES) {
    return jsonResponse({ ok: false, error: "payload_too_large" }, 413, ch);
  }

  let rawText = "";
  try {
    rawText = await request.text();
  } catch {
    return jsonResponse({ ok: false, error: "read_failed" }, 400, ch);
  }
  if (!rawText || new TextEncoder().encode(rawText).length > MAX_BODY_BYTES) {
    return jsonResponse({ ok: false, error: "payload_too_large" }, 413, ch);
  }

  let body;
  try {
    body = JSON.parse(rawText);
  } catch {
    return jsonResponse({ ok: false, error: "invalid_json" }, 400, ch);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return jsonResponse({ ok: false, error: "invalid_payload" }, 400, ch);
  }

  // Silent honeypot check
  if (typeof body.website === "string" && body.website.trim().length > 0) {
    return jsonResponse({ ok: false, error: "invalid_request" }, 400, ch);
  }

  const category = cleanStr(body.category, 64);
  const itemId = cleanStr(body.item_id, 128);
  const itemTitle = cleanStr(body.item_title, 250);
  const reason = cleanStr(body.reason, 48);

  if (!ALLOWED_CATEGORIES.has(category)) {
    return jsonResponse({ ok: false, error: "invalid_category" }, 400, ch);
  }
  if (!itemId || !itemTitle) {
    return jsonResponse({ ok: false, error: "missing_item" }, 400, ch);
  }
  if (!ALLOWED_REASONS.has(reason)) {
    return jsonResponse({ ok: false, error: "invalid_reason" }, 400, ch);
  }

  const store = cleanStr(body.store, 64);
  const fieldName = cleanStr(body.field_name, 120);
  const currentValue = cleanStr(body.current_value, 240);
  const suggestedValue = cleanStr(body.suggested_value, 240);
  const note = cleanStr(body.note, 500);
  const pageUrl = cleanStr(body.page_url, 300);
  if (pageUrl && !/^https?:\/\//i.test(pageUrl)) {
    return jsonResponse({ ok: false, error: "invalid_page_url" }, 400, ch);
  }

  let price = null;
  if (body.price !== null && body.price !== undefined && body.price !== "") {
    const p = Number(body.price);
    if (Number.isFinite(p) && p >= 0 && p <= 1000000000) {
      price = Math.round(p);
    }
  }

  if (!env || !env.DB) {
    return jsonResponse({ ok: false, error: "db_unavailable" }, 503, ch);
  }

  try {
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    const ipHash = await hashIp(ip);

    const recent = await env.DB.prepare(
      "SELECT COUNT(*) AS cnt FROM reports WHERE ip_hash = ? AND created_at >= datetime('now', '-10 seconds')"
    )
      .bind(ipHash)
      .first();
    if (recent && Number(recent.cnt) >= 1) {
      return jsonResponse({ ok: false, error: "rate_limited" }, 429, ch);
    }

    const hourly = await env.DB.prepare(
      "SELECT COUNT(*) AS cnt FROM reports WHERE ip_hash = ? AND created_at >= datetime('now', '-1 hour')"
    )
      .bind(ipHash)
      .first();
    if (hourly && Number(hourly.cnt) >= RATE_LIMIT_HOUR_MAX) {
      return jsonResponse({ ok: false, error: "rate_limited" }, 429, ch);
    }

    const res = await env.DB.prepare(
      `INSERT INTO reports (
        category, item_id, item_title, store, price, reason,
        field_name, current_value, suggested_value, note, page_url, ip_hash, status
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')`
    )
      .bind(
        category,
        itemId,
        itemTitle,
        store,
        price,
        reason,
        fieldName,
        currentValue,
        suggestedValue,
        note,
        pageUrl,
        ipHash
      )
      .run();

    const id = res && res.meta ? res.meta.last_row_id ?? null : null;
    return jsonResponse({ ok: true, id }, 201, ch);
  } catch (err) {
    console.error(JSON.stringify({ level: "error", event: "report_insert_failed", msg: String(err) }));
    return jsonResponse({ ok: false, error: "server_error" }, 500, ch);
  }
}
