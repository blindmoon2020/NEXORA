# ممیزی مهندسی فازهای ۱ تا ۴ NEXORA — گزارش فایل‌محور

**تاریخ ممیزی:** 2026-12-08  
**مخزن:** `blindmoon2020/NEXORA`  
**مبنای کد:** `main` در Commit `a83e862ceaa320f4a6eb5f80cbc22a4b55848031`  
**وابستگی مرحله‌ای:** تغییرات فاز ۴ در PR #72؛ این گزارش بر شاخه‌ای مبتنی بر Head آن PR تهیه شده است.  
**نوع ارزیابی:** بازبینی کد، قراردادهای داده، تست‌ها، مهاجرت‌های SQL و شواهد CI؛ نه ممیزی مستقل شخص ثالث یا گواهی آمادگی تولید.

## 1. نتیجه مدیریتی

| فاز | دامنه | ارزیابی فعلی | مانع اصلی |
|---|---|---:|---|
| 1 | Data, Risk, Portfolio, Paper Execution foundations | هنوز ۹۹٪ تأیید نشده | اثبات ورودی‌های معتبر واقعی، state تازه و مستقل ریسک، مدل‌سازی چنددارایی و اعتبارسنجی مستقل |
| 2 | Identity, API, AI egress, approval/security contracts | هنوز ۹۹٪ تأیید نشده | اتصال واقعی IdP، عضویت Tenant پایدار، KMS/HSM و ثبت ممیزی عملیاتی |
| 3 | PostgreSQL schema, RLS, entitlements, tenant stores | هنوز ۹۹٪ تأیید نشده | آزمون ارتقا/بازگشت مهاجرت‌ها، roleهای واقعی Staging و داده‌های قراردادی معتبر |
| 4 | PostgreSQL runtime transaction and pool controls | ۹۹٪ مهندسی در PR #72 | بازبینی مستقل و آزمون محیط Staging واقعی |

درصدهای فازهای ۱ تا ۳ عمداً اعلام نشده‌اند؛ تا زمانی که همه فایل‌ها، وابستگی‌ها، مسیرهای شکست و آزمون‌های مرتبط بسته نشده باشند، درصد تخمینی ثبت نمی‌شود.

## 2. ممیزی فایل‌محور

### فاز ۱ — Data, Risk, Portfolio, Paper Execution

| فایل | ارزیابی کد و تست | یافته / اقدام لازم |
|---|---|---|
| `src/nexora/data/models.py` | Candle immutable و OHLCV finite/positive؛ تست در `tests/test_core.py` | قرارداد پایه مناسب؛ تطبیق precision و scale با هر asset class و vendor feed واقعی باقی است |
| `src/nexora/data/gateway.py` | fail-closed برای بازه، stale/future data و کیفیت؛ تست‌های Core | Gateway از timestamp دریافتی به‌عنوان fetched_at استفاده می‌کند؛ قرارداد provenance باید در adapter واقعی vendor نیز مستقل ثبت شود |
| `src/nexora/data/quality.py` | تشخیص duplicate، ترتیب، zero-range، gap و returnهای افراطی | تقویم معاملاتی/تعطیلات و intervalهای نامنظم بازار در gap model لحاظ نشده؛ آستانه extreme-return باید per-instrument و مبتنی بر شواهد کالیبره شود |
| `src/nexora/data/providers.py` | allowlist، priority failover و رد quote stale/future | vendor adapter واقعی و آزمون تضاد/تأخیر بین providerها وجود ندارد؛ تبدیل float ورودی‌های بسیار بزرگ باید به خطای دامنه‌ای یکنواخت تبدیل شود |
| `src/nexora/data/instruments.py` | registry صریح و fail-closed برای instrument/venue | metadata معتبر tick/contract/session هنوز باید از منبع رسمی هر venue وارد و مستقل تأیید شود |
| `src/nexora/data/news.py` | RSS/Atom parser محدود، XML امن و calendar fail-closed؛ تست در `tests/test_news.py` | دریافت شبکه‌ای عمداً وجود ندارد؛ SSRF-safe fetcher، امتیاز اعتبار منبع و آزمون پوشش تقویم واقعی لازم است |
| `src/nexora/risk/models.py` | محدودیت‌ها و RiskState با اعتبارسنجی عددی؛ PR #74 فیلد `as_of_ts` را اضافه می‌کند | timestamp اکنون کنترل می‌شود، اما همچنان توسط caller تأمین می‌شود؛ source identity، version مستقل و بارگذاری اجباری از store مورد اعتماد باقی است |
| `src/nexora/risk/gate.py` | fail-closed روی ورودی‌ها، drawdown، daily loss، limits و kill switch؛ PR #74 timestamp freshness را در مسیر Paper enforce می‌کند | sizing عمومی بر اساس فاصله قیمت است؛ contract multiplier، tick value، FX، margin، fees و liquidity برای همه asset classها مدل نشده‌اند |
| `src/nexora/risk/sqlite_state.py` | PR #74 triggerهای append-only، اعتبارسنجی strict و ذخیره timestamp را اضافه می‌کند | source authenticity و حفاظت در برابر مدیر/دسترسی مستقیم فایل SQLite همچنان تضمین نشده؛ برای production باید storage کنترل‌شده استفاده شود |
| `src/nexora/portfolio/risk_budget.py` | covariance symmetry/PSD و risk contribution؛ تست در `tests/test_risk_allocation.py` | اعتبارسنجی عددی پایه مناسب؛ تخمین covariance، انتخاب پنجره و اثر داده گمشده باید با PIT dataset و benchmark مستقل اثبات شود |
| `src/nexora/portfolio/risk_allocation.py` | ERC و محدودیت iteration؛ تست‌های allocation | همگرایی و رفتار در covariance بدشرط باید در universeهای واقعی و crisis window ارزیابی شود |
| `src/nexora/portfolio/profiles.py` | ظرفیت و تحمل زیان جدا؛ unknown facts باعث UNASSESSED؛ تست در `tests/test_portfolio_profiles.py` | profile thresholds صراحتاً DESIGN-only هستند؛ آزمون suitability، رفتارشناسی و تأیید حقوقی مشتری لازم است |
| `src/nexora/portfolio/optimizer.py` | optional CVXPY، hard gates و post-solver checks؛ تست در `tests/test_portfolio_optimizer.py` | صرف feasible بودن solver کیفیت سرمایه‌گذاری را ثابت نمی‌کند؛ بازتولید مستقل، هزینه واقعی و قیود بازار لازم است |
| `src/nexora/portfolio/scenarios.py` | deterministic scenario assessment | سناریوها باید از شوک‌های معتبر تاریخی/ساختاری و بحران‌های مستقل تغذیه شوند؛ نه فقط مقادیر دستی |
| `src/nexora/execution/orders.py` | state machine، جلوگیری از overfill و fill idempotency | مدل سفارش‌ها هنوز محدود به lifecycle ساده paper است؛ partial/cancel race و venue-specific semantics باید در adapterهای مستقل آزمون شوند |
| `src/nexora/execution/accounting.py` | weighted-average cost و تبدیل FX در fill؛ تست‌های accounting | این دفترکل tax-lot/broker statement نیست؛ corporate actions، funding، borrow، financing، multi-currency cash و reconciliation واقعی نیازمند پوشش بیشترند |
| `src/nexora/execution/sqlite_ledger.py` | تراکنش اتمیک order/fill/accounting و hash chain | SQLite برای یک محیط کنترل‌شده محلی است؛ مقاومت در برابر دسترسی مستقیم فایل/backup tampering و چندنویسنده عملیاتی باید جداگانه اثبات شود |
| `src/nexora/execution/workflow.py` | Risk Gate، kill switch، approval و paper-only؛ PR #74 پیش از approval/order، RiskState را تازه و timestamped می‌خواهد | مصرف nonce approval و ساخت سفارش در دو storage مستقل SQLite اتمیک نیست؛ در صورت شکست ایجاد سفارش پس از مصرف nonce، نیاز به recovery/reconciliation وجود دارد |
| `src/nexora/execution/policy.py` | Live mode به‌صورت صریح رد می‌شود | کنترل مناسب برای این build؛ هیچ Live path مجاز یا فعال نیست |

**نتیجه فاز ۱:** PR #74 بخشی از state freshness و audit immutability را در سطح نرم‌افزار بهبود می‌دهد (NEXORA CI: 675 passed/46 skipped و Security Checks موفق روی head آن). با این حال state هنوز caller-supplied است و مدل ریسک چنددارایی، داده واقعی دارای مجوز، backtest مستقل و آزمون بحران برای اعلام ۹۹٪ کافی نیست.

### فاز ۲ — Identity, API, AI Egress, Approval

| فایل | ارزیابی کد و تست | یافته / اقدام لازم |
|---|---|---|
| `src/nexora/security/identity.py` | issuer/audience/time و server-side tenant membership؛ تست در `tests/test_security_identity.py` | verifier و membership store قراردادی‌اند؛ IdP و durable membership واقعی هنوز وصل نشده‌اند |
| `src/nexora/security/oidc.py` | JWT/JWKS با الگوریتم‌های asymmetric مجاز و claim checks | JWKS endpoint و cache/TLS باید با IdP واقعی، allowlist و شبکه Staging آزموده شود |
| `src/nexora/security/approval.py` | signature contract، separation of duties، MFA age و replay prevention | SQLite replay store برای production کافی نیست؛ KMS/HSM signer و shared durable replay store لازم است |
| `src/nexora/security/data_policy.py` | classification و approval gates برای egress | سیاست Restricted/Confidential باید با قرارداد هر مشتری و jurisdiction تطبیق داده شود |
| `src/nexora/security/egress.py` | audit-before-egress و fail-closed در صورت خرابی audit؛ تست در `tests/test_security_egress.py` | audit sink واقعی، inventory همه outbound routeها و کنترل correlation/tenant binding عملیاتی لازم است |
| `src/nexora/ai/orchestrator.py` | allowlisted providerها و gate پیش از ارسال؛ تست‌های AI | هیچ LLM provider واقعی و DPA/retention/deletion evidence متصل نیست؛ benchmark مستقل و red-team لازم است |
| `src/nexora/api/app.py` | WSGI boundary، body/query limits، security headers و read-only routes | deployment TLS/reverse proxy/HSTS، CORS واقعی، observability و load/chaos tests بیرونی لازم است |
| `src/nexora/api_security.py` | rate limiting و in-memory محدود به تک‌پردازه | multi-worker باید از shared atomic store استفاده کند |
| `src/nexora/api_rate_limit_postgres.py` | PostgreSQL shared tenant quota با database clock و RLS | role grants، contention و cleanup تحت بار Staging باید اندازه‌گیری شوند |
| `src/nexora/security/signing.py` | KMS/HSM interfaces و key lifecycle validation | provider واقعی KMS/HSM و مدرک rotation/revoke وجود ندارد |

**نتیجه فاز ۲:** قراردادها و تست‌های نرم‌افزاری وجود دارند؛ اتصال واقعی سرویس‌ها، امنیت شبکه، کلیدهای مدیریت‌شده و آزمون مستقل هنوز gate هستند.

### فاز ۳ — PostgreSQL Schema, RLS, Entitlements, Tenant Stores

| فایل | ارزیابی کد و تست | یافته / اقدام لازم |
|---|---|---|
| `db/postgresql/0001_core.sql` | tenant tables، constraints، forced RLS و immutable evidence | اجرای migration روی PostgreSQL CI تأیید شده؛ upgrade/rollback matrix و drift detection کامل نیست |
| `db/postgresql/0002_data_entitlements.sql` | tenant RLS، scope، purpose، territory، retention و agreement hash | backfill قراردادمحور برای entitlementهای قدیمی قبل از rollout لازم است |
| `db/postgresql/0003_market_keyset_indexes.sql` | index برای market keyset pagination | plan و latency با داده حجیم واقعی benchmark نشده |
| `db/postgresql/0004_portfolio_keyset_index.sql` | index برای portfolio keyset pagination | plan و contention در حجم واقعی اندازه‌گیری نشده |
| `src/nexora/data/entitlements.py` | provider/instrument/purpose/retention gates | feed واقعی و قرارداد/حقوق استفاده باید با entitlement تطبیق داده شود |
| `src/nexora/data/postgres_store.py` | tenant transaction، accepted-only و keyset pagination با Decimal | tenant RLS در CI پوشش دارد؛ query plan و مجوزهای واقعی Staging لازم است |
| `src/nexora/portfolio/postgres_store.py` | tenant-scoped read و keyset pagination | read-only scope در تست‌ها پوشش دارد؛ tenant runtime role واقعی هنوز باید تأیید شود |
| `src/nexora/execution/postgres_store.py` | approval consumption و paper order در یک تراکنش؛ Decimal precision | role و MFA evidence واقعی و آزمون concurrency در Staging لازم است |
| `tests/test_postgresql_schema_contract.py` | قراردادهای SQL/RLS و immutable guards | static contract test جایگزین migration upgrade/rollback و adversarial DB test نیست |
| `tests/test_postgres_integration.py` | اجرای migrationها و RLS روی PostgreSQL واقعی CI | fixture تست از role آزمایشی استفاده می‌کند؛ این نقش معادل هویت سرویس Staging نیست |

**نتیجه فاز ۳:** migrationها و تست‌های واقعی PostgreSQL وجود دارند؛ اما آزمون ارتقا از نسخه‌های قبلی، rollback، drift، بار حجیم و grants واقعی Staging هنوز تکمیل نشده‌اند.

### فاز ۴ — PostgreSQL Runtime

گزارش پذیرش مستقل در `docs/PHASE4_POSTGRES_RUNTIME_ACCEPTANCE.md` ثبت شده است. PR #72 شامل pool waiter bounds و تست واقعی transaction-local context/timeout/rollback isolation است. نتیجه مهندسی ۹۹٪ فقط پس از عبور تمام workflowهای همان Head ثبت می‌شود؛ مستقل از production readiness.

## 3. شواهد آزمون و حدود آن

- Main baseline پیشین: NEXORA CI، Security، PostgreSQL Integration، Browser E2E و OIDC/JWT موفق بوده‌اند.
- PR #74 head `496ef90e5fad99a6707aa78a86830e8fe3ec05e6`: NEXORA CI برابر 675 passed/46 skipped؛ Security Checks موفق. این PR شامل RiskState freshness، جلوگیری از سفارش با state قدیمی/بدون timestamp و triggerهای append-only برای risk audit است.
- PR #72 روی Head قبلی `dfd1bd8f4967ef59d30643e85990ef59de74a949`: NEXORA CI برابر 663 passed/46 skipped؛ PostgreSQL Integration برابر 41 passed؛ Security، Browser E2E، OIDC/JWT و optional optimizer موفق.
- مستندات Phase 4 در Head جدید PR #72 به‌روزرسانی شده‌اند؛ نتیجه workflowهای همان Head جدید باید جداگانه بررسی شود.
- تست‌های CI از داده synthetic و PostgreSQL disposable استفاده می‌کنند؛ هیچ‌کدام گواهی داده بازار دارای مجوز، عملکرد سودآور، امنیت Production یا آمادگی Live Trading نیستند.

## 4. موانع مشترک برای بستن فازهای ۱ تا ۴

1. ایجاد Staging واقعی با TLS `verify-full` و trusted CA، شبکه خصوصی و سرویس هویت غیرمالک.
2. اثبات least privilege و forced RLS با هویت واقعی برنامه، نه فقط نقش تست.
3. migration upgrade/rollback matrix از همه نسخه‌های پشتیبانی‌شده، schema drift و restore test.
4. backfill territory/retention فقط از قراردادهای قانونی تأییدشده؛ مقدار نامعلوم نباید حدس زده شود.
5. اتصال vendor feeds دارای مجوز و اثبات event time، receive time، revision، corporate actions و entitlement.
6. مستقل‌سازی RiskState با timestamp/version و کنترل stale data؛ تکمیل sizing برای contract multiplier، FX، margin، costs و liquidity.
7. اعتبارسنجی مستقل suitability/profile thresholds، optimizer و stress scenarios.
8. آزمون reconciliation با broker statement فقط در Paper/Staging، بدون ارسال سفارش Live.
9. KMS/HSM واقعی، backup رمزنگاری‌شده و immutable، restore drill شاهددار و RPO/RTO اندازه‌گیری‌شده.
10. Penetration test مستقل، load/chaos test، observability و incident/kill-switch drill.

## 5. تصمیم ایمنی

- Paper Trading تنها حالت مجاز است.
- Live Trading و broker order routing غیرفعال می‌ماند.
- هیچ ادعای سودآوری یا performance پذیرفته نیست.
- هیچ secret، customer data یا credential به مخزن عمومی وارد نشود.
- هیچ‌یک از مخازن AURORA تغییر نکرده است.
- درصد ۹۹٪ فازهای ۱ تا ۳ تا زمان رفع یافته‌های مهندسی و شواهد فوق اعلام نمی‌شود.
