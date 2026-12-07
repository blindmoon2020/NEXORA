# راهنمای دسترسی‌ها و اتصال نهایی NEXORA — v0.8.1

این سند برای آماده‌سازی اتصال سرویس‌های واقعی نوشته شده است. هیچ رمز عبور، API Key، کلید خصوصی یا اطلاعات مشتری را در GitHub، Issue، Pull Request یا گفت‌وگوی عمومی قرار ندهید.

## 1) GitHub — دسترسی مالک مخزن
**نیاز:** دسترسی Admin به مخزن خصوصی `blindmoon2020/NEXORA`.

**مسیر:**
1. مخزن NEXORA را باز کنید.
2. وارد `Settings → General → Pull Requests` شوید و اجازه‌های Merge را فقط مطابق سیاست تیم تنظیم کنید.
3. در `Settings → Rules → Rulesets` یک ruleset برای شاخه `main` بسازید.
4. Require a pull request before merging را فعال کنید.
5. Require status checks to pass را فعال و پس از مشاهده نام واقعی Jobها، تست اصلی و Security Checks را Required کنید.
6. Require conversation resolution و منع force-push و حذف شاخه را فعال کنید.
7. در `Settings → Code security and analysis` گزینه‌های Secret scanning، Push protection و Dependency graph/Dependabot alerts را در صورت ارائه برای پلن مخزن فعال کنید.
8. در `Settings → Security → Private vulnerability reporting` گزارش خصوصی آسیب‌پذیری را فعال کنید.

**خروجی لازم:** اسکرین‌شات صفحه Ruleset و Code security، بدون نمایش Secret.

## 2) Identity Provider (OIDC)
**نیاز:** حساب مدیریتی در یک Identity Provider مورد تأیید سازمان؛ دسترسی ساخت Application/Client و تنظیم Redirect URI، Claims، MFA و JWKS.

**اطلاعاتی که باید در اختیار تیم پیاده‌سازی قرار گیرد (فقط مقادیر عمومی):**
- OIDC Issuer URL
- Client ID / API Audience
- Discovery URL و JWKS URL
- مجاز بودن Authorization Code + PKCE برای کاربران وب
- تعریف MFA و روش دریافت `auth_time` / `amr`
- فهرست نقش‌ها و سیاست عضویت Tenant
- آدرس‌های دقیق Redirect و Logout پس از تعیین دامنه استقرار

**مراحل:**
1. یک Tenant/Organization جدا برای NEXORA بسازید.
2. یک Application برای Web و یک API Resource/Audience مستقل تعریف کنید.
3. MFA را برای حساب‌های مدیریتی و عملیات حساس اجباری کنید.
4. نقش‌ها را حداقلی تعریف کنید؛ نقش مدیر سیستم نباید معادل مجوز معامله یا تأیید ریسک باشد.
5. عضویت Tenant و Role را در منبع سمت سرور نگه دارید؛ از اعتماد مستقیم به tenant_id یا role ارسالی از مرورگر خودداری کنید.
6. فقط Issuer/Audience/JWKS عمومی را ارسال کنید؛ Client Secret فقط در Secret Manager ثبت می‌شود.

**خروجی لازم:** Issuer، Audience، Discovery/JWKS URL و ماتریس Role/Scope. هیچ Client Secret یا Token ارسال نشود.

## 3) Cloud KMS و Secret Manager
**نیاز:** دسترسی Security/IAM Admin یا همکاری مدیر زیرساخت ابری برای ایجاد Key و Secret Manager.

**مراحل:**
1. محیط‌های Development، Staging و Production را جدا کنید.
2. یک KMS Key اختصاصی برای NEXORA و در صورت امکان جداسازی کلید بر اساس Tenant/دسته داده تعریف کنید.
3. Key policy را به Service Identity سرویس محدود کنید؛ دسترسی انسانی مستقیم فقط Break-glass و Audit‌شده باشد.
4. Rotation، disable/revoke، logging و alerting را فعال کنید.
5. Secret Manager را برای OIDC client secret، DB credentials و vendor keys آماده کنید.
6. مقادیر واقعی فقط در Secret Manager/Environment امن deployment قرار گیرند؛ نه در GitHub files یا چت.

**خروجی لازم:** نام Provider/Region، Key ARN/Resource ID، Secret Manager reference و IAM role/service identity. خود کلید یا Secret را ارسال نکنید.

## 4) پایگاه داده عملیاتی
**نیاز:** دسترسی Database Admin برای ایجاد PostgreSQL مدیریت‌شده یا سرویس سازگار، با رمزنگاری و کنترل دسترسی.

**مراحل:**
1. محیط Staging مستقل از Production بسازید.
2. TLS اجباری، encryption-at-rest، private networking و محدودیت IP را فعال کنید.
3. حساب سرویس جدا با حداقل مجوز بسازید؛ حساب Owner برای برنامه استفاده نشود.
4. Tenant isolation را با Row-Level Security یا schema/database isolation معتبر اجرا کنید.
5. Backup رمزنگاری‌شده، Point-in-Time Recovery، retention و restore drill را فعال کنید.
6. Audit log و مانیتورینگ دسترسی را روشن کنید.

**خروجی لازم:** نوع سرویس، نسخه، Region، TLS mode و اتصال Staging از طریق Secret Manager. رمز عبور/Connection String را در چت نگذارید.

## 5) محیط استقرار و دامنه
**نیاز:** Admin در محیط Cloud/Hosting، DNS و گواهی TLS.

**مراحل:**
1. ابتدا فقط Staging را ایجاد کنید.
2. HTTPS/TLS، WAF یا API Gateway، rate limiting و private networking را تنظیم کنید.
3. متغیرهای OIDC/KMS/DB را از Secret Manager به Runtime متصل کنید.
4. CORS را به دامنه‌های دقیق محدود کنید؛ wildcard نگذارید.
5. CSP، HSTS، X-Content-Type-Options، frame protection و Referrer-Policy را اعمال کنید.
6. Logs را بدون Token، Secret، داده شخصی و Prompt خام به سامانه مانیتورینگ بفرستید.

**خروجی لازم:** Staging URL، DNS کنترل‌شده و شناسه Service Identity. هیچ Production customer data وارد Staging نشود.

## 6) ارائه‌دهندگان هوش مصنوعی و داده بازار
**نیاز:** حساب سازمانی و قرارداد حقوقی/امنیتی با هر Provider که قرار است داده غیرعمومی دریافت کند.

پیش از اتصال هر Provider باید این موارد مکتوب باشد:
- DPA و محل/کشور پردازش داده
- Retention و استفاده‌نکردن از داده برای آموزش
- حذف داده و مدرک/گواهی حذف
- Sub-processors و کنترل انتقال برون‌مرزی
- SLA، Incident Notification و امکان ممیزی
- مجوز استفاده از داده بازار، Redistribute/Display و حقوق مشتق‌شده

تا زمان تأیید حقوقی و امنیتی، فقط داده عمومی و غیرمحرمانه در محیط آزمایش استفاده شود. هیچ داده مشتری، KYC، پرتفوی یا Restricted/Confidential به مدل بیرونی ارسال نشود.

## 7) دسترسی آزمون و ممیزی مستقل
**نیاز:** قرارداد/دسترسی محدود برای Security Reviewer و Penetration Tester مستقل.

**محدوده آزمون:** OIDC/JWT، cross-tenant access، MFA، approval replay، egress bypass، secret leakage، SSRF، CSRF/CORS، backup restore، KMS rotation، audit integrity و kill switch.

**خروجی لازم:** گزارش یافته‌ها، شدت، شواهد بازتولید و تأیید رفع. دسترسی آزمون باید Staging-only و زمان‌دار باشد.

## ترتیب اتصال
1. GitHub ruleset و security settings
2. OIDC و Tenant Membership
3. KMS و Secret Manager
4. Database و backup/restore
5. Staging API/Web و security headers
6. اتصال egress به تمام outbound adapters و ثبت audit
7. Human approval با MFA، امضای معتبر و جلوگیری از replay
8. Security regression + penetration test + restore drill
9. فقط پس از تأیید مستقل: تصمیم درباره Production readiness

## اصل امنیتی
تا قبل از عبور از تمام Gateها: NEXORA صرفاً محیط توسعه/آزمایش است؛ داده واقعی مشتری و KYC ممنوع، اتصال مدل بیرونی به داده غیرعمومی ممنوع و Live Trading غیرفعال می‌ماند.


## Implemented OIDC/JWKS adapter update
The optional `oidc` dependency provides PyJWT cryptographic verification. `PyJWTJWKSVerifier` supports explicitly allowed RS256/ES256, HTTPS JWKS URL configuration, cached key-set retrieval, bounded network timeout, required issuer/audience/subject/token-id/time claims, clock-skew and token-age checks, and MFA mapping from `amr`/`auth_time`. The dedicated OIDC workflow passes six cryptographic and rejection-path tests using ephemeral RSA keys.

A production IdP is not selected or configured. The product owner must provide the trusted issuer, audience and approved HTTPS JWKS endpoint before production integration. The verifier adapter does not by itself establish tenant membership; the server-side membership store remains a separate required control.
