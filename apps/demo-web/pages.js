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
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  function render(page) {
    active = page;
    const lang = document.documentElement.lang === "fa" ? "fa" : "en";
    const liveMode = window.NEXORA_RUNTIME && window.NEXORA_RUNTIME.mode === "live";
    if (liveMode) {
      const liveTitle = (lang === "fa" ? copy.fa[page] : en[page]) || {};
      $("#pageTitle").textContent = liveTitle.title || (lang === "fa" ? "نمای زنده" : "Live view");
      $(".page-heading p").textContent = lang === "fa"
        ? "داده‌ها فقط از API احراز هویت‌شده دریافت می‌شوند."
        : "Data is supplied only by the authenticated API.";
      $("#breadcrumb").textContent = $("#pageTitle").textContent;
      $("#overviewRoot").hidden = page !== "overview";
      $("#moduleRoot").hidden = page === "overview";
      if (page === "overview") {
        $("#overviewRoot").innerHTML = '<div class="notice-strip"><span class="notice-icon">ⓘ</span><span>' +
          (lang === "fa" ? "نمای کلی تا آماده‌شدن API تجمیعی در دسترس نیست." : "Live overview is unavailable until an aggregate API is approved.") +
          "</span></div>";
      } else if (page === "portfolio") {
        $("#moduleRoot").innerHTML = `
          <div class="notice-strip"><span class="notice-icon">ⓘ</span><span>${lang === "fa" ? "در حال دریافت فهرست سبدها از API..." : "Loading portfolios from the API..."}</span></div>
          <div class="metric-grid module-metrics">
            ${[1,2,3,4].map(() => '<article class="metric-card"><div class="metric-top"><span>—</span><span class="metric-icon teal">◈</span></div><div class="metric-value">—</div><div class="metric-foot"><span class="neutral-chip">API</span><span>—</span></div></article>').join("")}
          </div>
          <div class="content-grid module-grid">
            <section class="panel table-panel"><div class="panel-header"><div><h2>${lang === "fa" ? "سبدهای سرمایه‌گذاری" : "Portfolios"}</h2><p>${lang === "fa" ? "دادهٔ زنده در حال دریافت است." : "Live data is loading."}</p></div><span class="status-pill status-review">CONNECTING</span></div>
              <div class="table-scroll"><table class="data-table"><thead><tr></tr></thead><tbody><tr><td colspan="6">—</td></tr></tbody></table></div>
            </section>
            <section class="panel"><div class="panel-header"><div><h2>${lang === "fa" ? "وضعیت اتصال" : "Connection status"}</h2><p>Authenticated API</p></div></div><div class="module-controls"></div></section>
          </div>`;
      } else {
        $("#moduleRoot").innerHTML = '<div class="notice-strip"><span class="notice-icon">ⓘ</span><span>' +
          (lang === "fa" ? "برای این بخش هنوز API و سرویس تأییدشده‌ای متصل نشده است." : "No approved API/service is connected for this module yet.") +
          "</span></div>";
      }
      window.dispatchEvent(new CustomEvent("nexora:page-rendered",{detail:page}));
      return;
    }
    const d = lang === "fa" ? copy.fa[page] : en[page];
    const common = lang === "fa" ? copy.fa : en;
    if (!d) { $("#overviewRoot").hidden = false; $("#moduleRoot").hidden = true; return; }
    $("#overviewRoot").hidden = true;
    $("#moduleRoot").hidden = false;
    $("#pageTitle").textContent = d.title;
    $(".page-heading p").textContent = d.sub;
    $("#breadcrumb").textContent = d.title;
    const cards = d.cards.map(([label,value],i) => `<article class="metric-card"><div class="metric-top"><span>${esc(label)}</span><span class="metric-icon ${["teal","blue","amber","rose"][i]}">◈</span></div><div class="metric-value">${esc(value)}</div><div class="metric-foot"><span class="neutral-chip">${lang==="fa"?"ساختگی":"Synthetic"}</span><span>${lang==="fa"?"فقط نمایشی":"Illustrative only"}</span></div></article>`).join("");
    const head = d.headers.map(x=>`<th scope="col">${esc(x)}</th>`).join("");
    const rows = d.rows.map(row=>`<tr>${row.map((cell,i)=>`<td>${i===row.length-1?`<span class="status-pill ${/Review|required|در انتظار|بازبینی/.test(cell)?"status-review":"status-ok"}">${esc(cell)}</span>`:esc(cell)}</td>`).join("")}</tr>`).join("");
    const items = d.items.map(([a,b])=>`<div class="control-row"><div class="control-symbol">•</div><div><strong>${esc(a)}</strong><small>${esc(b)}</small></div><span class="status-pill status-review">${lang==="fa"?"نمونه":"Demo"}</span></div>`).join("");
    $("#moduleRoot").innerHTML = `
      <div class="notice-strip"><span class="notice-icon">ⓘ</span><span>${esc(common.note)}</span></div>
      <div class="metric-grid module-metrics">${cards}</div>
      <div class="content-grid module-grid">
        <section class="panel table-panel" aria-labelledby="module-table-heading"><div class="panel-header"><div><h2 id="module-table-heading">${esc(d.heading)}</h2><p>${esc(d.desc)}</p></div><span class="status-pill status-review">SYNTHETIC</span></div>
          <div class="table-scroll"><table class="data-table"><caption class="sr-only">${esc(d.heading)}</caption><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
        </section>
        <section class="panel"><div class="panel-header"><div><h2>${esc(d.side)}</h2><p>${lang==="fa"?"وضعیت نمونه و مالکیت کنترل":"Illustrative state and control ownership"}</p></div></div><div class="module-controls">${items}</div>
          <button class="primary-button module-action" type="button">${lang==="fa"?"ثبت یادداشت نمونه":"Add demo note"}</button>
        </section>
      </div>
      <p class="module-footnote">${esc(common.subtitle)} · ${lang==="fa"?"هیچ اقدام واقعی انجام نمی‌شود.":"No real action is performed."}</p>`;
    $(".module-action").addEventListener("click",()=>window.dispatchEvent(new CustomEvent("nexora:demo-toast",{detail:lang==="fa"?"این اقدام فقط نمایشی است؛ هیچ داده‌ای ذخیره یا ارسال نشد.":"Demo only — nothing was saved or transmitted."})));
    window.dispatchEvent(new CustomEvent("nexora:page-rendered",{detail:page}));
  }
  document.addEventListener("click", e => {
    const nav = e.target.closest("[data-page]");
    const link = e.target.closest("[data-page-link]");
    const page = nav?.dataset.page || link?.dataset.pageLink;
    if (page) render(page);
  });
  $("#languageToggle").addEventListener("click",()=>{ if(active!=="overview") render(active); });
  window.addEventListener("nexora:demo-toast",e=>{ const toast=$("#toast"); toast.textContent=e.detail; toast.classList.add("show"); });
  window.addEventListener("nexora:live-portfolios", (event) => {
    if (active !== "portfolio") return;
    const root = $("#moduleRoot");
    const detail = event.detail || {};
    const lang = document.documentElement.lang === "fa" ? "fa" : "en";
    const headers = lang === "fa"
      ? ["شناسه سبد","نام سبد","ارز پایه","نسخه","ایجاد","آخرین به‌روزرسانی"]
      : ["Portfolio ID","Portfolio name","Base currency","Version","Created","Last updated"];
    const tbody = root.querySelector(".data-table tbody");
    const thead = root.querySelector(".data-table thead tr");
    const values = root.querySelectorAll(".metric-value");
    const labels = root.querySelectorAll(".metric-top span:first-child");
    const chips = root.querySelectorAll(".metric-foot .neutral-chip");
    const foot = root.querySelectorAll(".metric-foot span:last-child");
    const badge = root.querySelector(".table-panel .panel-header .status-pill");
    const desc = root.querySelector(".table-panel .panel-header p");
    if (!tbody || !thead) return;
    thead.innerHTML = headers.map((value) => "<th scope=\"col\">" + esc(value) + "</th>").join("");
    if (!detail.ok) {
      tbody.innerHTML = '<tr><td colspan="6">' + esc(detail.reason || "API unavailable") + "</td></tr>";
      values.forEach((node) => { node.textContent = "—"; });
      labels.forEach((node) => { node.textContent = lang === "fa" ? "وضعیت API" : "API state"; });
      chips.forEach((node) => { node.textContent = lang === "fa" ? "داده دریافت نشد" : "No data received"; });
      foot.forEach((node) => { node.textContent = lang === "fa" ? "بدون داده جایگزین" : "No synthetic fallback"; });
      if (badge) badge.textContent = "API UNAVAILABLE";
      if (desc) desc.textContent = lang === "fa" ? "دادهٔ واقعی دریافت نشد؛ ارقام نمونه نمایش داده نمی‌شوند." : "Live data unavailable; illustrative values are not shown.";
      return;
    }
    const portfolios = detail.portfolios;
    const currencies = [...new Set(portfolios.map((item) => item.base_currency))];
    const maxVersion = portfolios.reduce((max, item) => Math.max(max, item.version), 0);
    const rows = portfolios.map((item) => [item.portfolio_id,item.name,item.base_currency,String(item.version),item.created_at,item.updated_at]);
    tbody.innerHTML = rows.length
      ? rows.map((row) => "<tr>" + row.map((cell) => "<td>" + esc(cell) + "</td>").join("") + "</tr>").join("")
      : '<tr><td colspan="6">' + (lang === "fa" ? "هیچ سبدی برای این مستأجر ثبت نشده است." : "No portfolios are registered for this tenant.") + "</td></tr>";
    const metricLabels = lang === "fa"
      ? ["تعداد سبدها","ارزهای پایه","بالاترین نسخه","صفحه بعدی"]
      : ["Portfolios","Base currencies","Highest version","Next page"];
    const metricValues = [String(portfolios.length),String(currencies.length),maxVersion ? String(maxVersion) : "—",detail.hasMore ? (lang === "fa" ? "بله" : "Yes") : (lang === "fa" ? "خیر" : "No")];
    labels.forEach((node,i) => { if (metricLabels[i]) node.textContent = metricLabels[i]; });
    values.forEach((node,i) => { if (metricValues[i] !== undefined) node.textContent = metricValues[i]; });
    chips.forEach((node) => { node.textContent = "LIVE API"; });
    foot.forEach((node) => { node.textContent = lang === "fa" ? "منبع: API احراز هویت‌شده" : "Source: authenticated API"; });
    if (badge) badge.textContent = "LIVE API";
    if (desc) desc.textContent = lang === "fa" ? "فهرست سبدها از API واقعی دریافت شده؛ ارزش‌گذاری و موقعیت‌ها هنوز به API متصل نیستند." : "Portfolio list is live; valuations and holdings are not yet exposed by the API.";
  });

  window.addEventListener("nexora:live-unavailable", (event) => {
    const detail = event.detail || {};
    const lang = document.documentElement.lang === "fa" ? "fa" : "en";
    if (detail.page === "overview") {
      $("#overviewRoot").innerHTML = '<div class="notice-strip"><span class="notice-icon">ⓘ</span><span>' + esc(detail.reason || "Live overview unavailable") + "</span></div>";
      return;
    }
    if (active !== detail.page) return;
    $("#moduleRoot").innerHTML = '<div class="notice-strip"><span class="notice-icon">ⓘ</span><span>' +
      esc(detail.reason || (lang === "fa" ? "این بخش API زنده ندارد." : "This section has no live API.")) +
      "</span></div><p class=\"module-footnote\">" +
      (lang === "fa" ? "هیچ دادهٔ ساختگی در حالت زنده جایگزین نمی‌شود." : "Synthetic data is never substituted in live mode.") +
      "</p>";
  });

  window.addEventListener("DOMContentLoaded",()=>{ document.querySelectorAll(".nav-item[data-page]").forEach(b=>b.setAttribute("aria-current",b.classList.contains("active")?"page":"false")); });
})();