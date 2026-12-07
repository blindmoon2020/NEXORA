# وضعیت اجرای اصلاحات امنیتی P0 — v0.8.2

## وضعیت PR و کنترل‌های رایگان
- PR #23 باز است و Merge نشده است.
- تمام تغییرات این مرحله فقط روی شاخه `security/p0-stage1-hardening` ثبت شده‌اند.
- مخزن NEXORA خصوصی باقی می‌ماند؛ هیچ ارتقای پولی یا عمومی‌کردن مخزن انجام نشده است.
- GitHub Rulesets API برای مخزن خصوصی در پلن فعلی با HTTP 403 پاسخ داد؛ کنترل جایگزین و محدودیت آن در `docs/FREE_TIER_GITHUB_GOVERNANCE_v0.8.2.md` ثبت شده است.
- GitHub Actions برای آخرین commit در حال اجرا است؛ تا دریافت نتیجه نهایی، هیچ ادعای موفقیت تست جدید ثبت نمی‌شود.

## وضعیت پنج مسیر P0

### P0-A — Identity / Tenant Isolation
- آماده: قراردادهای Provider-neutral برای Verified Token Claims، Token Verifier، Tenant Membership Store و Authentication Boundary.
- ناقص: IdP/JWKS واقعی، API authentication middleware، ذخیره عضویت Tenant، و اعمال tenant scope در تمام repository/queryها.
- نتیجه: آماده‌سازی قراردادی، نه احراز هویت عملیاتی.

### P0-B — Enforced Data Egress
- انجام شد: `MultiModelOrchestrator` اکنون به `EgressGateway` اجباری نیاز دارد.
- انجام شد: پیش از هر فراخوانی Provider، طبقه‌بندی، Tenant، Actor، Provider و Context بررسی و رویداد Allow/Deny به Audit Sink ارسال می‌شود.
- انجام شد: شکست Audit Sink یا رد سیاست مانع اجرای Adapter می‌شود (fail-closed).
- اضافه شد: تست‌های جلوگیری از فراخوانی Adapter در صورت رد Egress یا خرابی Audit.
- ناقص: سایر outbound مسیرها و vendor/data adapters باید جداگانه شناسایی و به همین Gateway متصل شوند؛ دوام واقعی Audit Sink نیز هنوز به storage عملیاتی وابسته است.

### P0-C — Authenticated Human Approval
- انجام شد: پارامتر caller-controlled با نام `human_approved` از PaperExecutionWorkflow حذف شد.
- انجام شد: ایجاد سفارش Paper به ApprovalEvidence، تأییدکننده جدا از Initiator، tenant match، decision hash، action scope، MFA تازه، امضای معتبر و nonce یک‌بارمصرف نیاز دارد.
- انجام شد: Hash تصمیم، ورودی سفارش، خروجی Risk Gate و snapshot وضعیت ریسک را به تأیید متصل می‌کند.
- اضافه شد: تست‌های عدم پذیرش بدون تأیید، تغییر تصمیم پس از تأیید و replay.
- ناقص: Signature Verifier مبتنی بر کلید مدیریت‌شده و Replay Store پایدار/اتمیک هنوز باید به Provider واقعی متصل و مستقل ارزیابی شوند. تست‌ها از Fake adapters استفاده می‌کنند و اثبات رمزنگاری Production نیستند.

### P0-D — KMS / Encryption / Tenant DB / Backup
- آماده: قراردادهای KMS Provider، Data Key، Encrypted Record، Tenant Encrypted Store و Protected Backup.
- ناقص: انتخاب KMS/Secret Manager، envelope encryption واقعی، مهاجرت SQLite، Tenant isolation در PostgreSQL، رمزنگاری backup و آزمون Restore.
- هیچ کلید یا رمزنگاری ساختگی به‌عنوان راهکار عملیاتی اضافه نشده است.

### P0-E — CI / SAST / Secret Scanning / SBOM
- انجام شد: GitHub Actions برای تست اصلی و بررسی امنیتی شامل Bandit، pip-audit، detect-secrets، license inventory و CycloneDX SBOM.
- انجام شد: Dependabot، محدودیت مجوز Actions، SHA pinning، timeout و concurrency.
- محدودیت: Rulesets برای مخزن خصوصی در پلن فعلی قابل‌استفاده نبود؛ کنترل‌های فرایندی رایگان مستند شده‌اند. وضعیت Code/Secret scanning وابسته به امکاناتی است که GitHub در تنظیمات این مخزن ارائه می‌کند.
- نتیجه CI آخرین commit باید پس از اتمام GitHub Actions ثبت شود.

## فایل‌ها و تست‌های تغییرکرده
- `src/nexora/ai/orchestrator.py`
- `tests/test_provider_ai_integration.py`
- `src/nexora/execution/workflow.py`
- `tests/test_paper_execution_workflow.py`
- `docs/FREE_TIER_GITHUB_GOVERNANCE_v0.8.2.md`

## گیت‌های باقی‌مانده
1. انتخاب IdP و پیاده‌سازی اعتبارسنجی رمزنگاری JWT/JWKS و چرخه نشست.
2. پیاده‌سازی Tenant Membership و enforce کردن tenant scope در همه repositoryها و APIها.
3. ممیزی تمام outbound مسیرهای AI، بازار و Vendor و اتصال اجباری به EgressGateway.
4. پیاده‌سازی Audit Sink پایدار، append-only و tenant-aware.
5. اتصال Approval Signature Verifier به KMS و Replay Store تراکنشی؛ آزمون concurrency/replay.
6. انتخاب KMS/DB، رمزنگاری داده و Backup و اجرای Restore Drill.
7. تأیید تنظیمات امنیتی GitHub در حد امکانات رایگان و حفظ PR-based release discipline.
8. Staging، API security controls، تست نفوذ مستقل و رفع یافته‌ها.

## تصمیم انتشار
**NOT PRODUCTION READY.** هیچ داده واقعی مشتری/KYC یا داده غیرعمومی نباید به AI بیرونی ارسال شود. Live Trading و اتصال Broker واقعی غیرفعال می‌ماند. Paper Trading نیز فقط در محیط کنترل‌شده و با تأییدهای تستی/غیرواقعی قابل استفاده است تا Adapterهای Production و زیرساخت امن تأیید شوند.
