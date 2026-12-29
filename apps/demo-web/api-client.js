(() => {
  "use strict";
  const config = window.NEXORA_RUNTIME_CONFIG || {};
  let connected = false;
  let latest = null;
  let busy = false;

  const notify = (message) => window.dispatchEvent(
    new CustomEvent("nexora:demo-toast", { detail: message })
  );
  const statusText = (fa, en) => document.documentElement.lang === "fa" ? fa : en;
  const setStatus = (message, connectedState = false) => {
    const node = document.querySelector("#apiConnectionStatus");
    if (node) node.textContent = message;
    const banner = document.querySelector(".demo-banner [data-i18n='demoBanner']");
    const tag = document.querySelector(".demo-banner .banner-tag");
    if (banner) banner.textContent = connectedState ? statusText(
      "اتصال احراز هویت‌شده به API زنده · فقط خواندنی",
      "Authenticated live API connection · read-only"
    ) : statusText("محیط نمایشی — تمام داده‌ها ساختگی هستند", "Demo environment — all data is synthetic");
    if (tag) tag.textContent = connectedState ? "LIVE API" : "SYNTHETIC DATA";
    if (window.NEXORA_API_STATE) window.NEXORA_API_STATE.connected = connectedState;
  };
  const apiRoot = () => {
    const raw = config.apiBaseUrl || window.location.origin;
    const url = new URL(raw, window.location.href);
    if (url.origin !== window.location.origin || url.username || url.password ||
        url.search || url.hash || url.pathname !== "/" || !["https:", "http:"].includes(url.protocol) ||
        (url.protocol === "http:" && !["localhost", "127.0.0.1"].includes(url.hostname))) {
      throw new Error("API must be served through the same HTTPS origin as this dashboard");
    }
    return url.origin;
  };
  const tenant = () => {
    if (typeof config.tenantId !== "string" ||
        !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(config.tenantId)) {
      throw new Error("A valid tenant UUID is required in runtime configuration");
    }
    return config.tenantId;
  };
  const request = async (path, token) => {
    const response = await fetch(apiRoot() + path, {
      method: "GET", credentials: "omit", cache: "no-store", redirect: "error",
      headers: {
        "Accept": "application/json",
        "Authorization": "Bearer " + token,
        "X-NEXORA-Tenant-ID": tenant()
      }
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401) window.NEXORA_AUTH.clear();
      throw new Error(body.error || ("API request failed (" + response.status + ")"));
    }
    return body;
  };
  const connect = async () => {
    if (busy) return;
    busy = true;
    const button = document.querySelector("#apiConnectButton");
    if (button) button.disabled = true;
    try {
      const token = window.NEXORA_AUTH?.getAccessToken();
      if (!token) throw new Error("Sign-in is required; access tokens are memory-only");
      const root = apiRoot();
      const healthResponse = await fetch(root + "/health", {
        method: "GET", credentials: "omit", cache: "no-store", redirect: "error",
        headers: { "Accept": "application/json" }
      });
      const health = await healthResponse.json().catch(() => ({}));
      if (!healthResponse.ok || health.service !== "nexora-api" || health.status !== "ok") {
        throw new Error("NEXORA API health check failed");
      }
      const session = await request("/v1/session", token);
      if (session.tenant_id !== tenant()) throw new Error("Authenticated tenant does not match configured tenant");
      if (!Array.isArray(session.scopes) || !session.scopes.includes("portfolio:read")) {
        throw new Error("The authenticated membership lacks portfolio:read");
      }
      const page = await request("/v1/portfolios?page_size=50", token);
      if (!Array.isArray(page.portfolios) || typeof page.has_more !== "boolean") {
        throw new Error("Portfolio API response failed schema validation");
      }
      latest = { portfolios: page.portfolios, hasMore: page.has_more, nextCursor: page.next_cursor, session };
      connected = true;
      setStatus(statusText("API متصل · داده واقعی و فقط خواندنی", "API connected · live read-only data"), true);
      window.dispatchEvent(new CustomEvent("nexora:api-connected", { detail: latest }));
    } catch (error) {
      connected = false;
      latest = null;
      setStatus(statusText("API متصل نیست", "API not connected"), false);
      window.dispatchEvent(new CustomEvent("nexora:api-error", {
        detail: error instanceof Error ? error.message : "API connection failed"
      }));
    } finally {
      busy = false;
      if (button) button.disabled = false;
    }
  };

  window.NEXORA_API_STATE = { connected: false };
  window.NEXORA_API = Object.freeze({
    connect,
    refresh: connect,
    disconnect: () => {
      connected = false;
      latest = null;
      window.NEXORA_AUTH?.clear();
      setStatus(statusText("اتصال قطع شد", "Disconnected"), false);
      window.dispatchEvent(new CustomEvent("nexora:api-disconnected"));
    },
    getSnapshot: () => latest
  });

  window.addEventListener("nexora:auth-ready", connect);
  window.addEventListener("nexora:api-error", (event) => {
    notify(String(event.detail || "API connection error"));
  });
  window.addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector("#apiConnectButton");
    if (button) button.addEventListener("click", async () => {
      try {
        if (!config.oidcIssuer || !config.oidcClientId || !config.tenantId) {
          throw new Error("Deployment OIDC and tenant configuration is required");
        }
        if (!window.NEXORA_AUTH?.getAccessToken()) await window.NEXORA_AUTH.beginLogin();
        else await connect();
      } catch (error) {
        notify(error instanceof Error ? error.message : "Sign-in could not start");
      }
    });
    setStatus(statusText("حالت نمونه · API پیکربندی نشده", "Demo mode · API not configured"), false);
    const query = new URLSearchParams(window.location.search);
    if (!query.has("code") && !query.has("error") && window.NEXORA_AUTH?.getAccessToken()) connect();
  });
})();
