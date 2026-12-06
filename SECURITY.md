# Security Policy

## Supported versions
Security fixes are developed against the current default branch. Prototype releases are not approved for production handling of customer, KYC, portfolio, credential or other sensitive data.

## Reporting a vulnerability
Do not disclose suspected vulnerabilities in public issues. Use GitHub private vulnerability reporting for this repository, or contact the repository owner through a verified private channel. Include affected version/commit, impact, reproduction steps and suggested mitigation. Do not include customer data, credentials or live secrets.

## Coordinated disclosure
Please allow maintainers reasonable time to validate and remediate a report before public disclosure. Do not access, modify, retain or exfiltrate data that is not yours.

## Operating restrictions
Until Stage 1 security gates have passed independent review:
- Do not use real customer, KYC, portfolio or restricted data.
- Do not connect external AI/model vendors to non-public data.
- Do not store production credentials or encryption keys in this repository or local SQLite databases.
- Live trading and live broker connectivity remain disabled.
- The web dashboard is a prototype, not an authenticated production application.

## Security contact
Repository owner: blindmoon2020. Enable GitHub private vulnerability reporting and configure a security contact before onboarding external users.
