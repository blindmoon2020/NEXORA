# ماتریس ردیابی آموزش تا شواهد AURORA

شناسه‌ها: Lesson `LES-XXX`، Requirement `REQ-XXX`، ADR `ADR-XXX`، Policy `POL-XXX`، Test `TST-XXX`، Acceptance `ACC-XXX`، Commit = SHA واقعی.

| Lesson ID | موضوع | Requirement / Policy | محل/خروجی AURORA | Test Evidence | معیار پذیرش | وضعیت |
|---|---|---|---|---|---|---|
| RECOVERED / pending final ID | مبانی AI | تعیین پس از تطبیق Export | آموزش/مستندات | NOT RUN | درس و تمرین مستند | PARTIALLY RECOVERED |
| RECOVERED / pending final ID | معماری و انتخاب مدل | تعیین پس از تطبیق Export | معماری/سیاست مدل | NOT RUN | معیار انتخاب و کنترل وابستگی | PARTIALLY RECOVERED |
| LES-STR-01 | بازار هدف و ICP | REQ-PMF-01 | Product Strategy / Pilot policy | NOT RUN | ICP و خریدار/کاربر/ارزیاب روشن | DESIGNED |
| LES-STR-01 | PMF و تکرارپذیری | REQ-PMF-02, ACC-PMF-01 | Pilot governance / KPI | NOT RUN | تمدید و تکرار در مشتریان مستقل | DESIGNED |
| LES-STR-01 | اقتصاد واحد | REQ-UNIT-01 | مدل مالی و قیمت‌گذاری | NOT RUN | CAC/LTV/Payback و هزینه‌های کامل | DESIGNED |
| LES-STR-01 | معیارهای پایلوت | POL-PILOT-01 | Pilot Governance | NOT RUN | همه معیارهای حیاتی Pass | DESIGNED |
| LES-STR-02 | Product Discovery و PRD | REQ-PROD-01 (پیشنهادی) | PRD و Product Backlog | NOT RUN | نیازمندی، معیار پذیرش و ریسک قابل ردیابی | DESIGNED |

## قواعد
- DESIGNED یعنی طرح/نیاز/سیاست تعریف شده؛ نه کد.
- IMPLEMENTED فقط پس از ایجاد واقعی کد/فرایند/سیاست.
- VALIDATED فقط با آزمون/شواهد واقعی، روش و نتیجه ثبت‌شده.
- آزمون آموزشی با تست نرم‌افزار متفاوت است.
- مسئول پیشنهادی برای پذیرش محصول: Product Owner؛ کنترل امنیت: Security Owner؛ ریسک: Risk Owner؛ تأیید نهایی: CEO/کمیته مجاز.
- در نبود شواهد اجرا، Test Evidence برابر NOT RUN باقی می‌ماند.
