# وضعیت اجرای اصلاحات امنیتی P0 — v0.8.2

## وضعیت انتشار و شواهد
- PR #23 در تاریخ 2026-12-07 با روش Squash Merge ادغام شد.
- Merge commit: `b5a597fd48b13465816f04f85badd23a69794316`.
- آخرین Commit بررسی‌شده پیش از Merge: `4115a33a38c286a3d4383117615e95ef7e00eb30`.
- GitHub Actions روی همان Commit: تست اصلی **219 passed, 2 skipped**؛ Portfolio Optimizer **6 passed**؛ Security Checks موفق.
- NEXORA خصوصی باقی مانده و بر مبنای GitHub Free توسعه می‌یابد. Rulesets برای این مخزن خصوصی در پلن فعلی از API با HTTP 403 رد شد؛ راهکار جایگزین در `docs/FREE_TIER_GITHUB_GOVERNANCE_v0.8.2.md` ثبت شده و معادل فنی branch protection نیست.
- نسخه نرم‌افزار برای انتشار هماهنگ‌شده: **0.8.2**؛ سه مرجع README، `pyproject.toml` و `src/nexora/__init__.py` در PR #24 همسان شده‌اند.

## وضعیت پنج مسیر P0

### P0-A — Identity / Tenant Isolation
- آماده: قراردادهای Provider-neutral برای Verified Token Claims، Token Verifier، Tenant Membership Store و Authentication Boundary.
- اضافه‌شده در شاخه Phase 2 (هنوز Merge نشده): WSGI API boundary حداقلی با Bearer authentication، استفاده از AuthenticationBoundary سمت سرور و تست رد دسترسی Cross-Tenant.
- ناقص: IdP/JWKS واقعی، ذخیره عضویت Tenant، اعمال tenant scope در تمام repository/queryها و deployment سخت‌شده.
- ارزیابی: پایه معماری و تست قراردادها موجود؛ احراز هویت عملیاتی و جداسازی tenant هنوز تکمیل نیست.

### P0-B — Enforced Data Egress
- انجام شد: `MultiModelOrchestrator` به `EgressGateway` اجباری نیاز دارد.
- انجام شد: پیش از هر فراخوانی Provider در Orchestrator، طبقه‌بندی، Tenant، Actor، Provider و Context بررسی و رویداد Allow/Deny به Audit Sink سپرده می‌شود.
- انجام شد: شکست Audit Sink یا رد سیاست مانع اجرای Adapter می‌شود (fail-closed).
- ناقص: تمام outbound مسیرهای دیگر AI، بازار و Vendor باید inventory و به Gateway متصل شوند؛ دوام واقعی Audit Sink نیز هنوز به storage عملیاتی وابسته است.

### P0-C — Authenticated Human Approval
- انجام شد: پارامتر caller-controlled با نام `human_approved` از PaperExecutionWorkflow حذف شد.
- انجام شد: ایجاد سفارش Paper به ApprovalEvidence، تأییدکننده جدا از Initiator، tenant match، decision hash، action scope، MFA تازه، امضای معتبر و nonce یک‌بارمصرف نیاز دارد.
- انجام شد: Hash تصمیم، ورودی سفارش، خروجی Risk Gate و snapshot وضعیت ریسک را به تأیید متصل می‌کند.
- اضافه‌شده در شاخه Phase 2 (هنوز Merge نشده): `SQLiteApprovalReplayStore` با قید یکتایی nonce در هر Tenant و تراکنش `BEGIN IMMEDIATE`؛ آزمون دوام پس از restart و جداسازی tenant.
- ناقص: Signature Verifier مبتنی بر کلید مدیریت‌شده، KMS، Replay Store عملیاتی چندنمونه‌ای و تراکنش اتمیک مشترک با ثبت سفارش باید مستقل ارزیابی شوند. تست امضا همچنان Fake adapter است و اثبات رمزنگاری Production نیست.

### P0-D — KMS / Encryption / Tenant DB / Backup
- آماده: قراردادهای KMS Provider، Data Key، Encrypted Record، Tenant Encrypted Store و Protected Backup.
- ناقص: انتخاب KMS/Secret Manager، envelope encryption واقعی، مهاجرت SQLite، Tenant isolation در PostgreSQL، رمزنگاری Backup و آزمون Restore.

### P0-E — CI / SAST / Secret Scanning / SBOM
- انجام شد: GitHub Actions برای تست اصلی و بررسی امنیتی شامل Bandit، pip-audit، detect-secrets، license inventory و CycloneDX SBOM.
- انجام شد: Dependabot، محدودیت مجوز Actions، SHA pinning، timeout و concurrency.
- محدودیت: Rulesets برای مخزن خصوصی در پلن فعلی قابل‌استفاده نبود؛ کنترل‌های فرایندی رایگان مستند شده‌اند. وضعیت Code/Secret scanning وابسته به امکاناتی است که GitHub در تنظیمات این مخزن ارائه می‌کند.

## فایل‌ها و تست‌های اصلی تغییرکرده در PR #23
- `src/nexora/security/identity.py`
- `src/nexora/security/approval.py`
- `src/nexora/security/egress.py`
- `src/nexora/security/storage_contracts.py`
- `src/nexora/ai/orchestrator.py`
- `src/nexora/execution/workflow.py`
- تست‌های هویت، تأیید، Egress، قراردادهای ذخیره‌سازی، Orchestrator و Paper Execution
- `.github/workflows/security.yml` و پیکربندی‌های امنیتی

## گیت‌های باقی‌مانده
1. انتخاب IdP و پیاده‌سازی اعتبارسنجی رمزنگاری JWT/JWKS و چرخه نشست.
2. پیاده‌سازی Tenant Membership و enforce کردن tenant scope در تمام repositoryها و APIها.
3. ممیزی تمام outbound مسیرهای AI، بازار و Vendor و اتصال اجباری به EgressGateway.
4. پیاده‌سازی Audit Sink پایدار، append-only و tenant-aware.
5. اتصال Approval Signature Verifier به KMS و Replay Store تراکنشی؛ آزمون concurrency/replay.
6. انتخاب KMS/DB، رمزنگاری داده و Backup و اجرای Restore Drill.
7. تأیید تنظیمات امنیتی GitHub در حد امکانات رایگان و حفظ PR-based release discipline.
8. Staging، API security controls، تست نفوذ مستقل و رفع یافته‌ها.

## تصمیم انتشار
**NOT PRODUCTION READY.** هیچ داده واقعی مشتری/KYC یا داده غیرعمومی نباید به AI بیرونی ارسال شود. Live Trading و اتصال Broker واقعی غیرفعال می‌ماند. Paper Trading فقط در محیط کنترل‌شده و با Adapterهای تستی/غیرواقعی قابل استفاده است تا Adapterهای Production و زیرساخت امن تأیید شوند.
