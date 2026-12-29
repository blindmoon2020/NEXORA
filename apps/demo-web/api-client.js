/* NEXORA live-data adapter.
 * Demo mode remains unchanged. Live mode requires an authenticated host
 * bootstrap; access tokens are fetched on demand and never persisted here.
 */
(() => {
  "use strict";
  const runtime = window.NEXORA_RUNTIME;
  const liveMode = runtime && runtime.mode === "live";
  let requestSequence = 0;

  const emit = (name, detail) => window.dispatchEvent(new CustomEvent(name, { detail }));
  const validText = (value) => typeof value === "string" && value.trim() === value && value.length > 0;

  async function credentials() {
    if (!runtime || typeof runtime.getAccessToken !== "function" ||
        typeof runtime.getTenantId !== "function") {
      throw new Error("authenticated_runtime_not_configured");
    }
    const [token, tenantId] = await Promise.all([
      runtime.getAccessToken(),
      runtime.getTenantId()
    ]);
    if (!validText(token) || !validText(tenantId)) {
      throw new Error("authenticated_runtime_not_ready");
    }
    return { token, tenantId };
  }

  async function getPortfolios(sequence) {
    try {
      const { token, tenantId } = await credentials();
      const response = await fetch("/v1/portfolios?page_size=50", {
        method: "GET",
        headers: {
          "Accept": "application/json",
          "Authorization": "Bearer " + token,
          "X-Tenant-ID": tenantId
        },
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
        referrerPolicy: "no-referrer"
      });
      if (!response.ok) throw new Error("portfolio_api_http_" + response.status);
      const contentType = response.headers.get("content-type") || "";
      if (!contentType.toLowerCase().includes("application/json")) {
        throw new Error("portfolio_api_invalid_content_type");
      }
      const payload = await response.json();
      if (!payload || !Array.isArray(payload.portfolios) ||
          typeof payload.has_more !== "boolean") {
        throw new Error("portfolio_api_invalid_response");
      }
      const portfolios = payload.portfolios.map((item) => {
        if (!item || !validText(item.portfolio_id) || !validText(item.name) ||
            !validText(item.base_currency) || !Number.isInteger(item.version) ||
            !validText(item.created_at) || !validText(item.updated_at)) {
          throw new Error("portfolio_api_invalid_record");
        }
        return {
          portfolio_id: item.portfolio_id,
          name: item.name,
          base_currency: item.base_currency,
          version: item.version,
          created_at: item.created_at,
          updated_at: item.updated_at
        };
      });
      if (sequence === requestSequence) {
        emit("nexora:live-portfolios", { ok: true, portfolios, hasMore: payload.has_more });
      }
    } catch (error) {
      if (sequence === requestSequence) {
        emit("nexora:live-portfolios", {
          ok: false,
          reason: error instanceof Error ? error.message : "portfolio_api_unavailable"
        });
      }
    }
  }

  if (!liveMode) {
    window.NEXORA_API = Object.freeze({ mode: "demo" });
    return;
  }

  const banner = document.querySelector(".demo-banner");
  if (banner) {
    const label = banner.querySelector("[data-i18n='demoBanner']");
    if (label) label.textContent = "حالت زنده — فقط داده‌های مجاز API";
    const tag = banner.querySelector(".banner-tag");
    if (tag) tag.textContent = "LIVE API";
  }
  window.NEXORA_API = Object.freeze({
    mode: "live",
    refreshPortfolios: () => {
      const sequence = ++requestSequence;
      return getPortfolios(sequence);
    }
  });

  window.addEventListener("nexora:page-rendered", (event) => {
    const page = event.detail;
    if (page === "portfolio") {
      window.NEXORA_API.refreshPortfolios();
    } else if (page !== "overview" && page !== "settings") {
      emit("nexora:live-unavailable", {
        page,
        reason: "این بخش تا آماده‌شدن API و سرویس تأییدشده، دادهٔ زنده ندارد."
      });
    }
  });

  emit("nexora:live-unavailable", {
    page: "overview",
    reason: "نمای کلی زنده هنوز API تجمیعی تأییدشده ندارد."
  });
})();
