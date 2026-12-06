# وضعیت آماده‌سازی P0 — v0.8.1

## وضعیت فعلی
PR #23 باز است و هنوز Merge نشده. CI اصلی در آخرین اجرای مشاهده‌شده موفق بود: **191 passed, 2 skipped**. Security Checks همان اجرا به‌دلیل Bandit finding در RSS/XML parser شکست خورد؛ مورد B314 با جایگزینی ElementTree استاندارد با defusedxml اصلاح شده و باید در اجرای بعدی دوباره بررسی شود. هیچ تست محلی اجرا نشده است.

## پایه‌های جدید در شاخه security/p0-stage1-hardening
- P0-A: قراردادهای Provider-neutral برای OIDC Token Verifier، Verified Claims، Tenant Membership Store و Authentication Boundary؛ هیچ verifier واقعی/کلید JWKS یا IdP هنوز متصل نیست.
- P0-B: EgressGateway با نگاشت صریح طبقه‌بندی AI، ثبت رویداد allow/deny پیش از ارسال و fail-closed هنگام شکست Audit Sink؛ هنوز به همه outbound adapterها و MultiModelOrchestrator سیم‌کشی نشده است.
- P0-C: قرارداد ApprovalEvidence امضاشده، بررسی tenant/decision/action، جداسازی initiator و approver، تازگی MFA و مصرف یک‌باره nonce؛ Signature Verifier و Replay Store عملیاتی هنوز نیازمند سرویس معتبر هستند.
- P0-D: قراردادهای KMS/Data Key، Encrypted Record، Tenant Encrypted Store و Protected Backup؛ هیچ رمزنگاری عملیاتی/Provider یا مهاجرت SQLite انجام نشده است.
- P0-E: CI اصلی SHA-pinned، Security workflow با Bandit، pip-audit، detect-secrets، license inventory و CycloneDX SBOM، Dependabot و SECURITY.md؛ نتیجه Security workflow هنوز باید سبز شود و GitHub ruleset/private vulnerability reporting از تنظیمات مخزن تأیید گردد.

## گیت‌های باقی‌مانده
1. انتخاب و اتصال OIDC واقعی و JWKS validation، session lifecycle و MFA.
2. پیاده‌سازی Tenant Membership persistence و enforce کردن tenant scope در تمام repository/query/API.
3. سیم‌کشی EgressGateway به تک‌تک مسیرهای خروجی و حذف مسیرهای دورزننده.
4. Audit Sink پایدار، append-only و tenant-aware.
5. Signature verifier و nonce store تراکنشی برای Approval.
6. KMS/Secret Manager و envelope encryption در دیتابیس و backup؛ restore drill.
7. Code scanning/secret scanning و ruleset اجباری در GitHub.
8. Staging deployment، CSP/security headers، WAF/rate limit، تست نفوذ مستقل و بستن یافته‌ها.

## تصمیم انتشار
**NOT PRODUCTION READY.** قراردادها فقط نقاط اتصال و قواعد fail-closed را آماده می‌کنند؛ جایگزین پیاده‌سازی واقعی سرویس‌ها یا تست استقرار نیستند. تا تکمیل Gateها داده واقعی مشتری/KYC، ارسال داده غیرعمومی به AI خارجی و Live Trading ممنوع است.
