# NEXORA — تکمیل ممیزی مهندسی فازهای ۱ تا ۳

**تاریخ:** 2026-12-09  
**مخزن:** `blindmoon2020/NEXORA`  
**مبنای ممیزی:** `main` پس از ادغام PRهای #82، #84 و #85 در Commit `d9b0ad9650bffe4d424b0d4e6fb4595601574cf2`؛ Risk State Store در PR #86 روی شاخه مستقل بررسی شده است.  
**روش:** بررسی فایل‌های اجرایی، SQL migrations، تست‌های unit/integration، workflowها و مستندات قبلی.  
**محدودیت:** این گزارش ممیزی مهندسی مخزن است؛ جایگزین ممیزی مستقل شخص ثالث، آزمون نفوذ، Staging واقعی یا تأیید حقوقی نیست.

## 1. نتیجه اجرایی

| فاز | حوزه | نتیجه ممیزی | وضعیت درصد |
|---|---|---|---|
| 1 | Data, Risk, Portfolio, Paper Execution | پایه نرم‌افزاری قوی؛ چند شکاف در provenance/freshness، sizing چنددارایی و atomic approval-to-order | ۹۹٪ تأیید نمی‌شود |
| 2 | Identity, API, AI egress, approval, data policy | قراردادهای fail-closed و تست‌های امنیتی موجود؛ سرویس‌های واقعی و هویت عملیاتی متصل نیستند | ۹۹٪ تأیید نمی‌شود |
| 3 | PostgreSQL schema, RLS, migrations, tenant stores, RiskState | PR #78 migration lifecycle و PR #86 migration 0012 + PostgreSQL RiskState اتمیک؛ PostgreSQL 16 exact-head tests موفق | ۹۹٪ مهندسی؛ بازبینی مستقل و operational Staging gates باقی است |
| 4 | PostgreSQL runtime controls | PR #72 ادغام شده؛ CI دقیق همان PR و Push CI روی main موفق | ۹۹٪ مهندسی |

درصد مهندسی به معنی Production Readiness، سودآوری، مجوز استفاده از داده یا اجازه Live Trading نیست.

## 2. فاز ۱ — Data, Risk, Portfolio, Paper Execution

### فایل‌ها و شواهد بررسی‌شده

| فایل | قابلیت و تست موجود | یافته دقیق و مانع باقی‌مانده |
|---|---|---|
| `src/nexora/data/models.py` | Candle immutable؛ timestamp و OHLCV finite؛ OHLC geometry و volume کنترل می‌شود؛ `tests/test_core.py` | tick-size و precision وابسته به Instrument به Candle متصل نیست؛ raw payload و vendor revision در این مدل ثبت نمی‌شود |
| `src/nexora/data/quality.py` | حفظ ترتیب خام، تشخیص duplicate/out-of-order، zero-range، gap و extreme return؛ تست‌های Core | gap با median/interval ثابت، تعطیلات و تقویم venue را مدل نمی‌کند؛ آستانه extreme return عمومی است و باید instrument-specific کالیبره شود |
| `src/nexora/data/gateway.py` | fail-closed روی بازه، stale/future و quality؛ تست‌های Core | `fetched_at` برابر `now_ts` فراخوانی است، نه receive timestamp مستقل Provider؛ تازگی با آخرین ردیف کنترل می‌شود و اتکای آن به ترتیب زمانی بعداً در quality رد می‌شود؛ clock/provenance مستقل لازم است |
| `src/nexora/data/providers.py` | allowlist صریح، provider identity، timestamp، stale/future و failover priority | adapter واقعی Vendor و source quorum/quote divergence وجود ندارد؛ استثناها به نوع خطا محدود می‌شوند که خوب است، اما telemetry و latency/failover evidence بیرونی لازم است |
| `src/nexora/data/instruments.py` | venue timezone و contract multiplier/tick size/tick value؛ registry با fail-closed verification | داده رسمی Instrument Master وارد نشده؛ registry هنوز در sizing و Risk Gate به‌صورت اجباری تزریق نشده است |
| `src/nexora/data/entitlements.py` | tenant/provider/instrument/purpose/territory/retention و agreement hash؛ `tests/test_data_entitlements.py` | entitlement واقعی باید از قرارداد و feed vendor تأیید شود؛ سیاست ذخیره/نمایش/AI باید با DPA و قلمرو حقوقی هر مشتری تطبیق یابد |
| `src/nexora/risk/models.py` | RiskLimits و RiskState با finite/non-negative validation | در main snapshot timestamp/source/version ندارد؛ state stale یا caller-supplied می‌تواند از نظر تازگی تشخیص داده نشود؛ اصلاح freshness در PR مستقل Phase 1 لازم است |
| `src/nexora/risk/gate.py` | daily realized+unrealized loss، peak drawdown، kill switch، trade/position limits، volatility scalar حداکثر ۱ | position sizing بر پایه فاصله قیمت است؛ contract multiplier، tick value، FX conversion، margin، fees، financing، liquidity و short-borrow برای asset classها مدل نشده |
| `src/nexora/risk/sqlite_state.py` | ذخیره نسخه‌دار و optimistic concurrency | SQLite فایل محلی، مرز اعتماد production نیست؛ append-only trigger و حفاظت در برابر مدیر/دسترسی مستقیم فایل، نسخه main فعلی را به ledger مقاوم تبدیل نمی‌کند |
| `src/nexora/portfolio/risk_budget.py` | covariance finite/symmetric/PSD، contribution و stress correlation؛ `tests/test_risk_allocation.py` | ماتریس sample covariance و انتخاب پنجره/فرکانس/داده ناقص با PIT واقعی و benchmark مستقل اثبات نشده؛ stress-correlation blend ممکن است PSD نشود و fail-closed رد می‌کند |
| `src/nexora/portfolio/risk_allocation.py` | ERC با convergence و post-check سهم ریسک | رفتار روی covariance بدشرط، zero-vol و universe بزرگ نیازمند benchmark مستقل و دیتاست نماینده است |
| `src/nexora/portfolio/profiles.py` | پنج profile و وضعیت UNASSESSED در فقدان facts؛ `tests/test_portfolio_profiles.py` | فایل صریحاً thresholds را DESIGN-only/provisional می‌داند؛ suitability و behavioral validation و تأیید حقوقی مشتری لازم است |
| `src/nexora/portfolio/optimizer.py` | optional CVXPY، hard constraints، post-solver checks و خروجی human-review-only؛ `tests/test_portfolio_optimizer.py` | feasibility ریاضی اثبات‌کننده performance نیست؛ cost/slippage/liquidity و constraints باید با venue و داده واقعی مستقل کالیبره شوند |
| `src/nexora/portfolio/scenarios.py` | سناریوهای deterministic، loss ceiling و group exposure؛ `tests/test_portfolio_scenarios.py` | shockها دستی/ورودی‌اند؛ historical crisis, gap, correlation breakdown و liquidity spiral از منبع مستقل به‌صورت استاندارد وارد نشده |
| `src/nexora/execution/orders.py` | order state machine، fill idempotency، overfill و monotonic timestamps | قواعد lifecycle ساده هستند؛ race بین cancel/partial fill، venue-specific status و restart replay باید در adapterها تست شود |
| `src/nexora/execution/sqlite_ledger.py` | تراکنش اتمیک order/fill/accounting، append-only triggers و hash chain؛ `tests/test_atomic_paper_accounting.py` | SQLite محلی و single-node است؛ backup tamper، multi-process operational failover و مستقل بودن key/hash trust خارج از آن است |
| `src/nexora/execution/workflow.py` | Risk Gate، kill switch، signed approval و Paper-only؛ `record_fill` از ledger اتمیک accounting استفاده می‌کند | مصرف approval nonce و ایجاد order در دو storage abstraction مجزا می‌تواند در شکست بین آن‌ها ناسازگار شود؛ مسیر PostgreSQL اتمیک approval/order جداست و end-to-end fill/accounting/reconciliation هنوز یک مسیر یکپارچه عملیاتی نیست |
| `src/nexora/execution/reconcile.py` | مقایسه positions/cash و break reporting | مدل فعلی ساده و float-based است؛ currency, contract unit, pending order, fees و financing normalization لازم است |

### حکم فاز ۱

تست‌های موجود، کیفیت پایه و رفتار fail-closed را نشان می‌دهند؛ اما تازگی و منشأ مستقل RiskState، sizing چنددارایی، Vendor data provenance، suitability validation و آزمون بحران هنوز برای ادعای ۹۹٪ کافی نیستند. PR اصلاح RiskState باید پس از بازپایه‌سازی روی main و اجرای تست‌های دقیق جداگانه بررسی شود.

## 3. فاز ۲ — Identity, API, AI Egress, Approval

| فایل | قابلیت و شواهد | یافته دقیق |
|---|---|---|
| `src/nexora/security/identity.py` | TokenVerifier contract، issuer/audience/time و membership store؛ `tests/test_security_identity.py` | membership store و verifier در قرارداد dependency injection هستند؛ IdP و tenant directory واقعی به‌عنوان سرویس Staging تأیید نشده‌اند |
| `src/nexora/security/oidc.py` | PyJWT/JWKS، HTTPS، RS256/ES256، issuer/audience/claim validation؛ `tests/test_oidc_jwt_verifier.py` | اتصال live JWKS، key rotation، TLS trust، timeout/cache و outage recovery با IdP واقعی لازم است |
| `src/nexora/security/approval.py` | signature contract، separation of duties، MFA age و nonce replay prevention؛ `tests/test_security_approval.py` | SQLite replay store برای چند replica/Production کافی نیست؛ shared durable replay store و KMS/HSM واقعی لازم است |
| `src/nexora/security/data_policy.py` | classification و egress decision برای PUBLIC/INTERNAL/RESTRICTED/CONFIDENTIAL | policy engine باید با DPA، data residency و jurisdiction واقعی هم‌تراز شود |
| `src/nexora/security/egress.py` | audit-before-egress و fail-closed در صورت خرابی audit؛ `tests/test_security_egress.py` | باید تمام outbound transportها از این Gateway عبور کنند؛ inventory و runtime enforcement کامل در deployment اثبات نشده |
| `src/nexora/security/signing.py` | interface مدیریت کلید و lifecycle | provider واقعی KMS/HSM، rotation/revoke evidence و access boundary فراهم نشده |
| `src/nexora/ai/orchestrator.py` | provider allowlist و egress gate؛ `tests/test_provider_ai_integration.py` | LLM provider واقعی، DPA/retention/region/subprocessor/deletion evidence و benchmark مستقل برچسب‌خورده متصل نیست |
| `src/nexora/api/app.py` | WSGI request bounds، security headers، auth و read-only routes؛ `tests/test_api_boundary.py` و Browser E2E | TLS termination، reverse proxy، HSTS، CORS واقعی، production observability و load/chaos باید در Staging آزموده شود |
| `src/nexora/api_rate_limit_postgres.py` | quota اتمیک مشترک با DB clock و tenant RLS | role grants، contention و cleanup تحت بار با هویت Staging اندازه‌گیری نشده |

### حکم فاز ۲

قراردادها و تست‌های کنترل امنیتی موجودند؛ اما تا اتصال IdP، KMS/HSM، audit sink پایدار، shared replay store، providerهای واقعی و Penetration Test مستقل، ۹۹٪ مهندسی تأیید نمی‌شود.

## 4. فاز ۳ — PostgreSQL Schema, RLS, Tenant Stores, Migrations

### فایل‌های Migration

| Migration | محتوای واقعی | تست/ریسک |
|---|---|---|
| `0001_core.sql` | tenant, memberships, instruments, partitioned market observations, portfolios, research/risk/approval/paper tables، indexes، immutable triggers و forced RLS | `tests/test_postgres_integration.py` و `tests/test_postgresql_schema_contract.py`؛ partition lifecycle و query plan/scale benchmark باقی است |
| `0002_data_entitlements.sql` | tenant entitlement با purpose/territory/retention/agreement hash و forced RLS | تست entitlement و PostgreSQL isolation؛ backfill قراردادمحور برای legacy لازم است |
| `0003_market_keyset_indexes.sql` | indexهای pagination بازار | وجود index تست شده؛ EXPLAIN/ANALYZE با حجم نماینده انجام نشده |
| `0004_portfolio_keyset_index.sql` | indexهای pagination سبد | وجود index تست شده؛ latency/plan و contention حجیم لازم است |
| `0005_tenant_rate_limits.sql` | quota counter و RLS مبتنی بر tenant context | PR #78 تست واقعی cross-tenant write isolation این جدول را اضافه کرد |
| `0006_operational_resilience.sql` | managed keys, halt state, reconciliation breaks, backup evidence, approval-to-paper-order function و RLS | تست‌های Phase 9/11؛ staging KMS و backup واقعی باقی است |
| `0007_point_in_time_research.sql` | dataset snapshots، PIT universe، corporate-action revisions، experiment registration/evaluation و immutable triggers | تست‌های Phase 10 و PostgreSQL؛ vendor PIT evidence و full temporal source lineage باقی است |
| `0008_entitlement_territory_retention.sql` | retention اجباری و territory nullable تا زمان backfill | مهاجرت fail-closed؛ آزمون legacy failure/transaction rollback در PR #78 اضافه شد |
| `0009_paper_accounting.sql` | paper account/fill/accounting/audit schema و atomic DB function | تست‌های Phase 12؛ staging role grants و restore audit خارجی باقی است |
| `0010_phase9_operational_evidence_guards.sql` | state transition guard برای backup, kill switch, managed keys و reconciliation breaks | تست‌های Phase 9/11 |
| `0011_tenant_territory_required.sql` | tenant territory را پس از backfill اجباری می‌کند | مهاجرت fail-closed؛ آزمون null legacy و success پس از backfill در PR #78 اضافه شد |
| `0012_risk_state_store.sql` | per-tenant/account locked head، immutable snapshot history، append-only hash-chain audit، canonical payload و forced RLS | PR #86؛ real PostgreSQL 16 version/conflict/concurrency/rollback/tenant-isolation tests passed؛ operational source adapters and Staging grants remain |

### Runtime و Storeها

| فایل | نتیجه بررسی |
|---|---|
| `src/nexora/storage/postgres.py` | authentication پیش از pool checkout؛ tenant و timeoutها transaction-local؛ PR #72 کنترل max_waiting و TLS verify-full را تکمیل کرده |
| `src/nexora/data/postgres_store.py` | tenant RLS، accepted-only، entitlement و keyset cursor؛ Decimal preservation؛ role واقعی و query plan در Staging لازم |
| `src/nexora/portfolio/postgres_store.py` | tenant scope و keyset pagination؛ runtime grants و pagination در حجم واقعی لازم |
| `src/nexora/execution/postgres_store.py` | approval consumption و paper order در یک DB transaction؛ actual signer/MFA/role و concurrency staging لازم |
| `src/nexora/research/postgres_store.py` | PIT/research evidence tenant-scoped persistence؛ independent vendor and replay data evidence لازم |
| `src/nexora/operations/postgres.py` | operational controls/recovery persistence؛ backup provider و restore drill واقعی لازم |

### تست‌های موجود و شکاف‌ها

- `tests/test_postgres_integration.py`: migration application، RLS read/write، audit immutability، entitlements و accounting روی PostgreSQL واقعی.
- `tests/test_phase11_runtime_role.py`: non-login, NOSUPERUSER, NOBYPASSRLS, NOINHERIT، no table ownership، no role membership، forced RLS inventory و نبود DELETE grant برای append-only tables.
- `tests/test_postgresql_schema_contract.py`: schema contract، indexes، forced RLS list، constraints و append-only functions.
- `tests/test_postgres_market_store.py`, `tests/test_postgres_portfolio_store.py`, `tests/test_postgres_paper_order_store.py`, `tests/test_research_postgres_store.py`: store-level PostgreSQL behavior.

**شکاف‌های اصلی قبل از PR #78:**
1. Migration scripts بدون ledger مرکزی version/checksum اجرا می‌شدند؛ schema drift و اجرای دوباره نسخه تغییرکرده قابل شناسایی نبود.
2. تست upgrade از legacy rows برای دو migration قراردادی 0008 و 0011 وجود نداشت.
3. RLS جدول `tenant_rate_limits` به تست منفی cross-tenant write مستقل نیاز داشت.
4. runtime-role test، role آزمایشی را می‌سازد؛ این نقش جایگزین grants و IAM واقعی Staging نیست.
5. rollback/recovery واقعی در سرویس DB و migration deployment هنوز در Staging شاهددار نشده است.

**اقدام در PR #78:**
- Migration runner با advisory lock، version ledger، SHA-256 checksum، ترتیب contiguous، عدم پذیرش schema بدون ledger و تشخیص drift.
- تست clean install روی دیتابیس کاملاً جدا و disposable، اجرای مجدد بدون تغییر، و رد checksum drift.
- تست واقعی failure/rollback مهاجرت‌های 0008 و 0011 و موفقیت پس از backfill صریح.
- تست tenant RLS برای rate-limit counter.
- اجرای تمام تست‌ها در workflow PostgreSQL 16.

## 5. وضعیت CI و ایمنی

- PR #72 ادغام شد: Commit `c99c6279b9d43a87ca30ac1f72eb59a824859eb2`.
- Push workflows روی همین commit: NEXORA CI، Security Checks و OIDC/JWT موفق.
- PostgreSQL Integration و Browser E2E روی exact PR #72 head موفق بودند.
- PR #78 چرخه migration را روی PostgreSQL 16 پذیرفت؛ PR #86 افزونه Risk State Store را با 48 آزمون integration واقعی PostgreSQL 16 تکمیل کرد. همه پنج workflow الزامی روی exact head PR #86 موفق شدند.
- تست‌های migration lifecycle فقط از دیتابیس PostgreSQL موقت و قابل حذف استفاده می‌کنند؛ هرگز نباید به DSN تولید یا داده مشتری متصل شوند.

## 6. موانع باقیمانده برای ۹۹٪ مهندسی و Production Gate

1. Independent code/security review برای فازهای ۱ تا ۳.
2. Clean clone baseline و migration runner adoption برای دیتابیس‌های قبلی فقط با baseline review کنترل‌شده؛ runner به‌طور عمدی schema بدون ledger را خودکار adopt نمی‌کند.
3. Staging با role غیرمالک واقعی، least privilege و آزمون مؤثر RLS/GRANT.
4. contract-backed backfill territory/retention برای داده‌های موجود؛ هیچ مقدار فرضی یا default مجاز نیست.
5. TLS `verify-full` با CA واقعی، private network و rotation.
6. vendor feeds دارای مجوز، provenance، point-in-time revisions و corporate actions.
7. query plan، index effectiveness، partition maintenance، load/concurrency و failover benchmark.
8. KMS/HSM، encrypted immutable offsite backup، witnessed restore، RPO/RTO.
9. independent penetration test، incident drill و production observability.
10. حقوقی/privacy/data licensing و DPA برای هر jurisdiction/customer.

## 7. تصمیم ایمنی

- Paper Trading تنها حالت اجراست.
- Live broker routing غیرفعال می‌ماند.
- هیچ ادعای سودآوری یا performance از تست‌ها استخراج نمی‌شود.
- داده مشتری، credential یا secret در مخزن عمومی قرار نمی‌گیرد.
- هیچ مخزن اصلی AURORA در این ممیزی تغییر نکرده است.


## 8. فاز ۳ — تکمیل PostgreSQL Risk State Store (PR #86)

- Migration `0012_risk_state_store.sql` و `src/nexora/risk/postgres_state.py` اضافه شدند.
- Snapshot، audit و head در یک transaction و tenant context احراز‌شده ذخیره می‌شوند؛ optimistic version و قفل ردیف head از write race جلوگیری می‌کند.
- snapshot/audit غیرقابل UPDATE/DELETE هستند؛ hash chain و canonical payload برای تشخیص دستکاری/ناسازگاری بررسی می‌شود.
- آزمون واقعی PostgreSQL 16.16: 48 integration tests موفق، شامل concurrent first writes، version conflict، timestamp monotonicity، RLS isolation، append-only و rollback اتمیک.
- Exact-head workflows: NEXORA CI (756 passed, 53 skipped)، PostgreSQL Integration، Security، Browser E2E، OIDC/JWT و Optional Optimizer همگی موفق.
- سند پذیرش: `docs/PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md`.
- محدودیت: source adapters واقعی custodian/broker، least-privilege Staging role، TLS/backup/restore drills و independent review هنوز operational gates هستند. Paper-only؛ live trading disabled.

## 9. گام بعدی — Priority 4: Multi-Asset Portfolio Risk

پس از پذیرش و ادغام PR #86، اولویت بعدی ساخت/تکمیل Multi-Asset Portfolio Risk است: correlation risk، shared factor exposure، concentration limits، cross-asset aggregation و آزمون‌های stress/correlation breakdown. این گام باید بر RiskState نسخه‌دار و source-backed متکی باشد و هیچ ادعای عملکرد/سودآوری از آزمون‌ها استخراج نشود.
