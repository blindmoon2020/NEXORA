(() => {
  "use strict";
  const copy = {
    fa: {
      subtitle: "نمای عملیاتی نمونه با داده‌های ساختگی و بدون اتصال بیرونی",
      note: "تمام ارقام، سناریوها، اشخاص، منابع و رویدادها ساختگی‌اند؛ این محیط برای ارزیابی تجربه کاربری است.",
      portfolio: {title:"پورتفولیو و دارایی‌ها",sub:"نمای تجمیعی سبدها، موقعیت‌ها، وزن‌ها و نقدشوندگی",cards:[["ارزش نمونه سبد","€2.45M"],["تعداد موقعیت","12"],["نقد نمونه","€184K"],["تمرکز بزرگ‌ترین موقعیت","14.2%"]],heading:"موقعیت‌های دارایی",desc:"ارزش‌گذاری‌ها و تغییرات صرفاً نمایشی‌اند.",headers:["نماد","دارایی","طبقه","وزن","ارزش نمونه","وضعیت داده"],rows:[["EUGB","اوراق دولتی اروپا","درآمد ثابت","14.2%","€347,900","نمونه"],["GLBX","شاخص سهام جهانی","سهام","12.8%","€313,600","نمونه"],["UST5","اوراق خزانه ۵ساله","درآمد ثابت","11.5%","€281,750","نمونه"],["GOLD","طلای تخصیصی","کالا","9.4%","€230,300","نمونه"],["EURO","وجه نقد یورو","نقد","7.5%","€183,750","نمونه"],["EMEQ","سهام بازارهای نوظهور","سهام","6.8%","€166,600","نمونه"]],side:"کنترل‌های پرتفوی",items:[["وزن دارایی","در محدوده نمونه"],["تمرکز صادرکننده","نیازمند بازبینی"],["نقدشوندگی ۵روزه","اطلاعات ساختگی"],["تطبیق با سیاست","در انتظار تأیید"]]},
      risk: {title:"مرکز ریسک و آزمون تنش",sub:"اندازه‌گیری مواجهه، سناریوهای تنش و کنترل‌های مستقل",cards:[["VaR روزانه ۹۵٪","1.8%"],["Expected Shortfall","2.6%"],["بیشترین افت نمونه","−4.7%"],["کنترل‌های نیازمند بررسی","2"]],heading:"سناریوهای Stress Testing",desc:"خروجی‌های زیر فقط اعداد ساختگی برای نمایش رابط‌اند؛ مدل ریسک اجرا نشده است.",headers:["سناریو","شوک سهام","شوک نرخ","اثر نمونه","وضعیت"],rows:[["تنش بازار جهانی","−20%","+150 bps","−8.4%","نیازمند بررسی"],["شوک نرخ بهره","−6%","+250 bps","−5.1%","نیازمند بررسی"],["گسترش اعتباری","−12%","+180 bps","−4.3%","نمایشی"],["شوک ارز","−8%","—","−2.2%","نمایشی"]],side:"Risk Gate",items:[["Limit breach","هیچ نتیجه واقعی ثبت نشده"],["Model validation","تأیید نشده"],["Human approval","الزامی"],["Execution permission","مسدود"]]},
      investor: {title:"پروفایل سرمایه‌گذار و Suitability",sub:"نمای فرایند شناخت مشتری، رضایت، شواهد و بازبینی انسانی",cards:[["پروفایل‌های نمونه","4"],["رضایت ثبت‌شده","3 / 4"],["در انتظار بازبینی","2"],["سیاست فعال","نسخه 1.2"]],heading:"شاخص‌های پروفایل نمونه",desc:"این صفحه ارزیابی واقعی، تشخیص روان‌شناختی یا توصیه سرمایه‌گذاری انجام نمی‌دهد.",headers:["بُعد","وضعیت نمونه","شواهد","بازبینی"],rows:[["افق سرمایه‌گذاری","بلندمدت","پاسخ ساختگی","ثبت‌شده"],["ظرفیت تحمل زیان","متوسط","فرم نمونه","نیازمند بازبینی"],["دانش مالی","متوسط","آزمون ساختگی","ثبت‌شده"],["نیاز نقدینگی","بالا","اظهار نمونه","نیازمند بازبینی"],["هدف سرمایه‌گذاری","حفظ سرمایه","انتخاب نمایشی","ثبت‌شده"]],side:"Consent & Governance",items:[["Policy version","SUITABILITY-1.2"],["Consent","نمونه؛ غیرقابل استناد"],["Evidence provenance","شناسه ساختگی"],["Human reviewer","تأیید نشده"]]},
      research: {title:"Research و Data Provenance",sub:"ردیابی منبع، کیفیت، تازگی و زنجیره تبدیل داده",cards:[["رکوردهای نمونه","1,284"],["کیفیت ساختگی","98.2%"],["رکوردهای Stale","7"],["منابع نمایشی","6"]],heading:"ثبت منشأ داده (Data Lineage)",desc:"نام‌ها و شناسه‌ها نمونه‌اند و به هیچ ارائه‌دهنده یا فید واقعی متصل نیستند.",headers:["شناسه","منبع نمونه","نوع داده","زمان نمونه","کیفیت","زنجیره"],rows:[["SRC-001","Public Macro (mock)","Macro","08:30 UTC","Synthetic","Raw → Normalize"],["SRC-002","Exchange Feed (mock)","Prices","08:31 UTC","Synthetic","Raw → Validate"],["SRC-003","FX Reference (mock)","FX","08:32 UTC","Synthetic","Normalize → Store"],["SRC-004","Issuer Filing (mock)","Fundamental","27 Dec","Synthetic","Parse → Review"],["SRC-005","Internal Scenario","Scenario","08:45 UTC","Synthetic","Generate → Tag"]],side:"Quality & Freshness",items:[["Schema validation","نمایشی"],["Timestamp / timezone","UTC · ساختگی"],["Missing values","2 رکورد نمونه"],["License / rights","تأیید نشده؛ استفاده واقعی ممنوع"]]},
      reports: {title:"گزارش‌ها، Audit و مدیریت دسترسی",sub:"ردپای قابل حسابرسی، گزارش‌های نمونه و کنترل چرخه دسترسی",cards:[["رویدادهای Audit","248"],["گزارش‌های نمونه","12"],["درخواست دسترسی","2"],["بازبینی دوره‌ای","در انتظار"]],heading:"Audit Trail نمونه",desc:"شناسه‌ها، هش‌ها و کاربران ساختگی‌اند؛ هیچ رخداد واقعی یا سند قابل استنادی ثبت نشده است.",headers:["Event ID","زمان UTC","عامل نمونه","رویداد","Digest نمونه","نتیجه"],rows:[["EVT-00842","09:42:11","analyst.demo","Data quality review","sha256: a91f…","ثبت نمونه"],["EVT-00841","09:18:04","reviewer.demo","Suitability referral","sha256: 77b2…","در انتظار"],["EVT-00840","08:55:32","risk.demo","Stress scenario","sha256: 10cd…","ثبت نمونه"],["EVT-00839","08:31:09","system.demo","Policy version read","sha256: 4e8a…","ثبت نمونه"]],side:"مدیریت کاربران و نقش‌ها",items:[["Portfolio analyst","Read · Synthetic portfolios"],["Risk reviewer","Review · Risk scenarios"],["Compliance auditor","Read · Audit records"],["Tenant administrator","Admin · Disabled in demo"]]}
    }
  };
  const en = {
    subtitle:"Illustrative operating view using synthetic data with no external connections",
    note:"All figures, scenarios, people, sources and events are synthetic; this environment is for UX evaluation.",
    portfolio:{title:"Portfolio & holdings",sub:"Consolidated view of mandates, positions, weights and liquidity",cards:[["Sample portfolio value","€2.45M"],["Open positions","12"],["Illustrative cash","€184K"],["Largest position","14.2%"]],heading:"Asset positions",desc:"Valuations and changes are illustrative only.",headers:["Ticker","Instrument","Asset class","Weight","Sample value","Data state"],rows:[["EUGB","European government bonds","Fixed income","14.2%","€347,900","Synthetic"],["GLBX","Global equity index","Equity","12.8%","€313,600","Synthetic"],["UST5","5Y Treasury notes","Fixed income","11.5%","€281,750","Synthetic"],["GOLD","Allocated gold","Commodity","9.4%","€230,300","Synthetic"],["EURO","Euro cash","Cash","7.5%","€183,750","Synthetic"],["EMEQ","Emerging market equities","Equity","6.8%","€166,600","Synthetic"]],side:"Portfolio controls",items:[["Asset weights","Within sample range"],["Issuer concentration","Review required"],["5-day liquidity","Synthetic estimate"],["Policy alignment","Awaiting approval"]]},
    risk:{title:"Risk center & stress testing",sub:"Exposure measurement, stress scenarios and independent controls",cards:[["Daily VaR 95%","1.8%"],["Expected shortfall","2.6%"],["Illustrative max drawdown","−4.7%"],["Controls for review","2"]],heading:"Stress testing scenarios",desc:"Outputs are synthetic UI examples; no risk model has been executed.",headers:["Scenario","Equity shock","Rate shock","Sample impact","State"],rows:[["Global market stress","−20%","+150 bps","−8.4%","Review"],["Interest-rate shock","−6%","+250 bps","−5.1%","Review"],["Credit spread widening","−12%","+180 bps","−4.3%","Illustrative"],["FX shock","−8%","—","−2.2%","Illustrative"]],side:"Independent Risk Gate",items:[["Limit breach","No real result recorded"],["Model validation","Not approved"],["Human approval","Required"],["Execution permission","Blocked"]]},
    investor:{title:"Investor profile & suitability",sub:"Illustrative KYC workflow, consent, evidence and human review",cards:[["Sample profiles","4"],["Consent records","3 / 4"],["Awaiting review","2"],["Active policy","Version 1.2"]],heading:"Illustrative profile dimensions",desc:"This screen does not conduct a real assessment, psychological diagnosis or investment recommendation.",headers:["Dimension","Sample state","Evidence","Review"],rows:[["Investment horizon","Long term","Synthetic response","Recorded"],["Loss capacity","Medium","Sample form","Review required"],["Financial knowledge","Medium","Mock quiz","Recorded"],["Liquidity needs","High","Sample declaration","Review required"],["Investment objective","Capital preservation","Illustrative choice","Recorded"]],side:"Consent & governance",items:[["Policy version","SUITABILITY-1.2"],["Consent","Illustrative; not legally valid"],["Evidence provenance","Synthetic identifier"],["Human reviewer","Not approved"]]},
    research:{title:"Research & data provenance",sub:"Traceability of source, quality, freshness and transformation lineage",cards:[["Sample records","1,284"],["Illustrative quality","98.2%"],["Stale records","7"],["Mock sources","6"]],heading:"Data provenance register",desc:"Names and identifiers are examples and are not connected to any provider or live feed.",headers:["ID","Mock source","Data type","Sample time","Quality","Lineage"],rows:[["SRC-001","Public Macro (mock)","Macro","08:30 UTC","Synthetic","Raw → Normalize"],["SRC-002","Exchange Feed (mock)","Prices","08:31 UTC","Synthetic","Raw → Validate"],["SRC-003","FX Reference (mock)","FX","08:32 UTC","Synthetic","Normalize → Store"],["SRC-004","Issuer Filing (mock)","Fundamental","27 Dec","Synthetic","Parse → Review"],["SRC-005","Internal Scenario","Scenario","08:45 UTC","Synthetic","Generate → Tag"]],side:"Quality & freshness",items:[["Schema validation","Illustrative"],["Timestamp / timezone","UTC · synthetic"],["Missing values","2 sample records"],["License / rights","Not approved; real use prohibited"]]},
    reports:{title:"Reports, audit & access management",sub:"Auditable trail, sample reports and access lifecycle controls",cards:[["Audit events","248"],["Sample reports","12"],["Access requests","2"],["Periodic review","Pending"]],heading:"Illustrative audit trail",desc:"IDs, hashes and users are synthetic; no real event or evidentiary record is stored.",headers:["Event ID","UTC time","Sample actor","Event","Sample digest","Result"],rows:[["EVT-00842","09:42:11","analyst.demo","Data quality review","sha256: a91f…","Synthetic"],["EVT-00841","09:18:04","reviewer.demo","Suitability referral","sha256: 77b2…","Pending"],["EVT-00840","08:55:32","risk.demo","Stress scenario","sha256: 10cd…","Synthetic"],["EVT-00839","08:31:09","system.demo","Policy version read","sha256: 4e8a…","Synthetic"]],side:"Users & roles",items:[["Portfolio analyst","Read · Synthetic portfolios"],["Risk reviewer","Review · Risk scenarios"],["Compliance auditor","Read · Audit records"],["Tenant administrator","Admin · Disabled in demo"]]}
  };
  let active = "overview";
  let apiSession = null; // bearer token is memory-only and is cleared on disconnect/reload
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  function setApiBanner(lang) {
    const message = $(".demo-banner [data-i18n='demoBanner']");
    const tag = $(".demo-banner .banner-tag");
    if (!message || !tag) return;
    if (apiSession) {
      message.textContent = lang === "fa"
        ? "اتصال API فعال — فقط فهرست پورتفولیو زنده است؛ سایر بخش‌ها نمایشی‌اند"
        : "API connected — only the portfolio list is live; other modules remain synthetic";
      tag.textContent = "MIXED DATA";
    } else {
      message.textContent = lang === "fa"
        ? "محیط نمایشی — تمام داده‌ها ساختگی هستند"
        : "Demo environment — all data is synthetic";
      tag.textContent = "SYNTHETIC DATA";
    }
  }

  async function fetchTenantPortfolios() {
    if (!apiSession) throw new Error("API session is not connected");
    const response = await fetch(new URL("/v1/portfolios?page_size=50", apiSession.baseUrl), {
      method: "GET",
      headers: {
        "Accept": "application/json",
        "Authorization": `Bearer ${apiSession.token}`,
        "X-Tenant-ID": apiSession.tenantId
      },
      cache: "no-store",
      credentials: "omit",
      redirect: "error"
    });
    if (!response.ok) throw new Error(`API request failed (${response.status})`);
    const payload = await response.json();
    if (!payload || !Array.isArray(payload.portfolios)) throw new Error("API response schema is invalid");
    apiSession.portfolios = payload.portfolios;
    apiSession.hasMore = payload.has_more === true;
    apiSession.updatedAt = new Date().toISOString();
    return payload;
  }

  function renderApiSettings(lang) {
    const fa = lang === "fa";
    $("#overviewRoot").hidden = true;
    $("#moduleRoot").hidden = false;
    $("#pageTitle").textContent = fa ? "اتصال امن به API" : "Secure API connection";
    $(".page-heading p").textContent = fa
      ? "اتصال فقط به API هم‌مبدأ؛ توکن در حافظه مرورگر می‌ماند و ذخیره دائمی نمی‌شود."
      : "Same-origin API only. The bearer token stays in browser memory and is never persisted.";
    $("#breadcrumb").textContent = fa ? "تنظیمات و امنیت" : "Security & settings";
    const connected = Boolean(apiSession);
    $("#moduleRoot").innerHTML = `
      <div class="notice-strip"><span class="notice-icon">ⓘ</span><span>${fa
        ? "در این نسخه فقط GET /v1/portfolios پشتیبانی می‌شود. ارزش‌گذاری، موقعیت‌ها، ریسک، Suitability و معاملات هنوز API واقعی ندارند و به‌صورت داده نمایشی باقی می‌مانند."
        : "This version supports only GET /v1/portfolios. Valuations, holdings, risk, suitability and execution do not yet have live API endpoints and remain illustrative."}</span></div>
      <section class="panel api-connection-panel" aria-labelledby="api-connection-title">
        <div class="panel-header"><div><h2 id="api-connection-title">${fa ? "درگاه داده و اتصال" : "Data Gateway connection"}</h2>
          <p>${fa ? "اتصال امن، بدون ذخیره Token در Local Storage یا Cookie" : "Secure connection without Local Storage or Cookie token persistence"}</p></div>
          <span class="status-pill ${connected ? "status-ok" : "status-review"}">${connected ? "API CONNECTED" : "NOT CONNECTED"}</span>
        </div>
        <div class="api-connection-form">
          <label for="apiBase">${fa ? "آدرس API هم‌مبدأ" : "Same-origin API base URL"}</label>
          <input id="apiBase" class="api-input" type="url" autocomplete="url" spellcheck="false"
            value="${connected ? esc(apiSession.baseUrl) : (location.origin === "null" ? "" : esc(location.origin))}"
            placeholder="Same-origin HTTPS API">
          <label for="apiTenant">${fa ? "شناسه Tenant" : "Tenant ID"}</label>
          <input id="apiTenant" class="api-input" type="text" autocomplete="off" spellcheck="false"
            value="${connected ? esc(apiSession.tenantId) : ""}" placeholder="tenant UUID">
          <label for="apiToken">${fa ? "Bearer Token" : "Bearer token"}</label>
          <input id="apiToken" class="api-input" type="password" autocomplete="new-password" spellcheck="false"
            placeholder="${connected ? (fa ? "برای اتصال مجدد وارد کنید" : "Enter to reconnect") : (fa ? "توکن دسترسی" : "Access token")}">
          <div class="api-actions">
            <button id="apiConnect" class="primary-button" type="button">${connected ? (fa ? "اتصال مجدد" : "Reconnect") : (fa ? "اتصال و دریافت سبدها" : "Connect & fetch portfolios")}</button>
            <button id="apiRefresh" class="secondary-button" type="button" ${connected ? "" : "disabled"}>${fa ? "به‌روزرسانی" : "Refresh"}</button>
            <button id="apiDisconnect" class="secondary-button" type="button" ${connected ? "" : "disabled"}>${fa ? "قطع اتصال" : "Disconnect"}</button>
          </div>
          <p id="apiStatus" class="api-status" role="status" aria-live="polite">${connected
            ? (fa ? `متصل · ${apiSession.portfolios.length} سبد دریافت شده` : `Connected · ${apiSession.portfolios.length} portfolios received`)
            : (fa ? "هنوز اتصالی برقرار نشده است." : "No API connection has been established.")}</p>
        </div>
      </section>
      <section class="panel api-connection-panel">
        <div class="panel-header"><div><h2>${fa ? "محدوده داده زنده" : "Live data coverage"}</h2>
          <p>${fa ? "فقط داده‌ای که API واقعاً برگرداند نمایش داده می‌شود." : "Only data actually returned by the API is shown as live."}</p></div></div>
        <div class="module-controls">
          <div class="control-row"><div class="control-symbol">✓</div><div><strong>GET /v1/portfolios</strong><small>${fa ? "فهرست سبدهای متعلق به Tenant احراز هویت‌شده" : "Portfolios belonging to the authenticated tenant"}</small></div><span class="status-pill ${connected ? "status-ok" : "status-review"}">${connected ? "LIVE" : "PENDING"}</span></div>
          <div class="control-row"><div class="control-symbol">!</div><div><strong>Risk / Suitability / Holdings</strong><small>${fa ? "Endpoint واقعی هنوز در دسترس نیست" : "Live endpoints are not available yet"}</small></div><span class="status-pill ${livePortfolio ? "status-ok" : "status-review"}">${livePortfolio ? "LIVE API" : "SYNTHETIC"}</span></div>
          <div class="control-row"><div class="control-symbol">⊘</div><div><strong>Execution</strong><small>${fa ? "معاملات واقعی غیرفعال؛ Paper mode پیش‌فرض" : "Live trading disabled; paper mode remains default"}</small></div><span class="status-pill status-review">DISABLED</span></div>
        </div>
      </section>`;
    const status = $("#apiStatus");
    const connect = $("#apiConnect");
    connect.addEventListener("click", async () => {
      connect.disabled = true;
      status.textContent = fa ? "در حال بررسی اتصال..." : "Checking API connection...";
      try {
        const baseUrl = new URL($("#apiBase").value.trim() || location.origin, location.href);
        if (baseUrl.origin !== location.origin) throw new Error(fa
          ? "برای جلوگیری از ارسال Token به مبدأ دیگر، API باید از طریق Reverse Proxy هم‌مبدأ ارائه شود."
          : "Cross-origin token forwarding is disabled. Serve the API through a same-origin reverse proxy.");
        if (baseUrl.protocol !== "https:" && !["localhost","127.0.0.1"].includes(baseUrl.hostname)) {
          throw new Error(fa ? "HTTPS الزامی است." : "HTTPS is required.");
        }
        const tenantId = $("#apiTenant").value.trim();
        const token = $("#apiToken").value.trim();
        if (!tenantId || !token) throw new Error(fa ? "Tenant ID و Token الزامی هستند." : "Tenant ID and bearer token are required.");
        apiSession = { baseUrl: baseUrl.origin, tenantId, token, portfolios: [], hasMore: false };
        await fetchTenantPortfolios();
        $("#apiToken").value = "";
        status.textContent = fa
          ? `اتصال موفق · ${apiSession.portfolios.length} سبد دریافت شد · Token فقط در حافظه است`
          : `Connected · ${apiSession.portfolios.length} portfolios received · token is memory-only`;
        setApiBanner(lang);
        document.querySelector('.nav-item[data-page="portfolio"]')?.click();
      } catch (error) {
        apiSession = null;
        $("#apiToken").value = "";
        status.textContent = error instanceof TypeError
          ? (fa ? "اتصال برقرار نشد؛ آدرس یا دسترسی API را بررسی کنید." : "Connection failed; check the API URL and access.")
          : String(error.message || (fa ? "خطای اتصال API" : "API connection error"));
        setApiBanner(lang);
      } finally {
        connect.disabled = false;
      }
    });
    $("#apiRefresh").addEventListener("click", async () => {
      if (!apiSession) return;
      status.textContent = fa ? "در حال دریافت مجدد..." : "Refreshing...";
      try {
        await fetchTenantPortfolios();
        status.textContent = fa ? `به‌روزرسانی شد · ${apiSession.portfolios.length} سبد` : `Updated · ${apiSession.portfolios.length} portfolios`;
        document.querySelector('.nav-item[data-page="portfolio"]')?.click();
      } catch (error) {
        status.textContent = String(error.message || "API refresh failed");
      }
    });
    $("#apiDisconnect").addEventListener("click", () => {
      apiSession = null;
      setApiBanner(lang);
      status.textContent = fa ? "اتصال قطع شد و Token از حافظه پاک شد." : "Disconnected; the in-memory token was cleared.";
      document.querySelector('.nav-item[data-page="portfolio"]')?.click();
    });
  }

  function render(page) {
    active = page;
    const lang = document.documentElement.lang === "fa" ? "fa" : "en";
    setApiBanner(lang);
    if (page === "settings") { renderApiSettings(lang); return; }
    let d = lang === "fa" ? copy.fa[page] : en[page];
    const common = lang === "fa" ? copy.fa : en;
    let livePortfolio = false;
    if (page === "portfolio" && apiSession) {
      d = JSON.parse(JSON.stringify(d));
      livePortfolio = true;
      const rows = apiSession.portfolios.map(item => [
        item.portfolio_id, item.name, item.base_currency, String(item.version), item.updated_at
      ]);
      d.cards = lang === "fa"
        ? [["سبدهای Tenant", String(rows.length)], ["حداکثر صفحه", "50"], ["صفحه بعد", apiSession.hasMore ? "دارد" : "ندارد"], ["منبع", "PostgreSQL API"]]
        : [["Tenant portfolios", String(rows.length)], ["Page size", "50"], ["Next page", apiSession.hasMore ? "Available" : "None"], ["Source", "PostgreSQL API"]];
      d.heading = lang === "fa" ? "فهرست واقعی پورتفولیوها" : "Live portfolio records";
      d.desc = lang === "fa" ? "داده مستقیم از API احراز هویت‌شده؛ این endpoint ارزش دارایی یا موقعیت‌ها را ارائه نمی‌کند." : "Direct response from the authenticated API; this endpoint does not expose valuations or holdings.";
      d.headers = lang === "fa" ? ["شناسه", "نام سبد", "ارز پایه", "نسخه", "آخرین به‌روزرسانی"] : ["Portfolio ID", "Name", "Base currency", "Version", "Last updated"];
      d.rows = rows.length ? rows : [[ "—", lang === "fa" ? "هیچ سبدی ثبت نشده است" : "No portfolio records", "—", "—", "—" ]];
      d.side = lang === "fa" ? "وضعیت اتصال" : "Connection state";
      d.items = lang === "fa"
        ? [["Tenant ID", apiSession.tenantId], ["API endpoint", "/v1/portfolios"], ["داده", "Live · tenant scoped"], ["ارزش‌گذاری و ریسک", "در دسترس نیست"]]
        : [["Tenant ID", apiSession.tenantId], ["API endpoint", "/v1/portfolios"], ["Data", "Live · tenant scoped"], ["Valuation & risk", "Not available"]];
    }
    if (!d) { $("#overviewRoot").hidden = false; $("#moduleRoot").hidden = true; return; }
    $("#overviewRoot").hidden = true;
    $("#moduleRoot").hidden = false;
    $("#pageTitle").textContent = d.title;
    $(".page-heading p").textContent = d.sub;
    $("#breadcrumb").textContent = d.title;
    const cards = d.cards.map(([label,value],i) => `<article class="metric-card"><div class="metric-top"><span>${esc(label)}</span><span class="metric-icon ${["teal","blue","amber","rose"][i]}">◈</span></div><div class="metric-value">${esc(value)}</div><div class="metric-foot"><span class="neutral-chip">${livePortfolio?"LIVE API":(lang==="fa"?"ساختگی":"Synthetic")}</span><span>${livePortfolio?(lang==="fa"?"Tenant-scoped":"Tenant-scoped"):(lang==="fa"?"فقط نمایشی":"Illustrative only")}</span></div></article>`).join("");
    const head = d.headers.map(x=>`<th scope="col">${esc(x)}</th>`).join("");
    const hasStatusColumn = /status|state|وضعیت|نتیجه/i.test(d.headers[d.headers.length-1] || "");
    const rows = d.rows.map(row=>`<tr>${row.map((cell,i)=>`<td>${hasStatusColumn && i===row.length-1?`<span class="status-pill ${/Review|required|در انتظار|بازبینی/.test(cell)?"status-review":"status-ok"}">${esc(cell)}</span>`:esc(cell)}</td>`).join("")}</tr>`).join("");
    const items = d.items.map(([a,b])=>`<div class="control-row"><div class="control-symbol">•</div><div><strong>${esc(a)}</strong><small>${esc(b)}</small></div><span class="status-pill ${livePortfolio?"status-ok":"status-review"}">${livePortfolio?"API":(lang==="fa"?"نمونه":"Demo")}</span></div>`).join("");
    $("#moduleRoot").innerHTML = `
      <div class="notice-strip"><span class="notice-icon">ⓘ</span><span>${esc(livePortfolio ? (lang==="fa" ? "فهرست سبدها از API واقعی دریافت شده است؛ سایر شاخص‌ها و صفحات همچنان نمایشی‌اند." : "Portfolio list is from the live API; other metrics and pages remain synthetic.") : common.note)}</span></div>
      <div class="metric-grid module-metrics">${cards}</div>
      <div class="content-grid module-grid">
        <section class="panel table-panel" aria-labelledby="module-table-heading"><div class="panel-header"><div><h2 id="module-table-heading">${esc(d.heading)}</h2><p>${esc(d.desc)}</p></div><span class="status-pill status-review">SYNTHETIC</span></div>
          <div class="table-scroll"><table class="data-table"><caption class="sr-only">${esc(d.heading)}</caption><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
        </section>
        <section class="panel"><div class="panel-header"><div><h2>${esc(d.side)}</h2><p>${lang==="fa"?"وضعیت نمونه و مالکیت کنترل":"Illustrative state and control ownership"}</p></div></div><div class="module-controls">${items}</div>
          <button class="primary-button module-action" type="button">${lang==="fa"?"ثبت یادداشت نمونه":"Add demo note"}</button>
        </section>
      </div>
      <p class="module-footnote">${esc(livePortfolio ? (lang==="fa" ? "فقط فراداده سبدها زنده است؛ ارزش‌گذاری، ریسک و معامله واقعی فعال نیست." : "Only portfolio metadata is live; valuation, risk and live trading are not enabled.") : common.subtitle)} · ${lang==="fa"?"هیچ اقدام واقعی انجام نمی‌شود.":"No real action is performed."}</p>`;
    $(".module-action").addEventListener("click",()=>window.dispatchEvent(new CustomEvent("nexora:demo-toast",{detail:lang==="fa"?"این اقدام فقط نمایشی است؛ هیچ داده‌ای ذخیره یا ارسال نشد.":"Demo only — nothing was saved or transmitted."})));
  }
  document.addEventListener("click", e => {
    const nav = e.target.closest("[data-page]");
    const link = e.target.closest("[data-page-link]");
    const page = nav?.dataset.page || link?.dataset.pageLink;
    if (page) render(page);
  });
  $("#languageToggle").addEventListener("click",()=>{ if(active!=="overview") render(active); });
  window.addEventListener("nexora:demo-toast",e=>{ const toast=$("#toast"); toast.textContent=e.detail; toast.classList.add("show"); });
  window.addEventListener("DOMContentLoaded",()=>{ document.querySelectorAll(".nav-item[data-page]").forEach(b=>b.setAttribute("aria-current",b.classList.contains("active")?"page":"false")); });
})();