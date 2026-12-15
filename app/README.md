# InfraFlow AI — full application

The static demo at the root of this repository shows the idea; **this folder is the working product**: a multi-user web
application with sign-in, four roles, a database, an approval workflow and an Admin desk that turns answered questions into
knowledge. It runs on a laptop, on a company server (on-premise, with a local model) or on any cloud server with Docker.

> All companies, people, receipts and pilot numbers in the demo data are fictional. Do not enter real personal or financial data.

## What each role can do

| Role (demo login) | Main screens | What happens |
| --- | --- | --- |
| **Employee** — Kim Minji | Home · Ask AI · Receipts · Reports · My requests | Asks policy questions and gets answers **with the policy section** and highlighted source text — and **follow-up questions** ("And in Osaka?") in one conversation. Snaps a receipt, chooses **several at once**, forwards e-receipts **by e-mail**, or types a **personal-car trip** (km × rate, map screenshot) → the AI reads it (OCR) → **rule checks** (hotel cap §5, taxi hours §7.2, personal car §7.3, client entertainment §8, receipts and proof of payment §9, changes and cancellations §15, conference fees §16, personal days §18, split or shared bills §19, duplicates) → adds it to a report. The report works out the **per diem** (§6), the **approval chain** (§3) and the **payment date** (§12). Asks the Admin desk for things on **request forms** (purchase, supplies, 재직증명서, repairs, business cards). Installs the app on the phone and gets **push notifications**. |
| **Manager** — Choi Jiwoo | Approvals · Budgets | Every report arrives pre-checked with an **AI recommendation (Approve / Review / Return)** and the reasons. One click to approve all clean reports; comment required to return or reject; 👍/👎 on the recommendation. Over 1M KRW → Department Head, over 5M → Finance Director, automatically. Away? Register a **delegate** (대결, §3.3); requests waiting more than 3 business days are **escalated** automatically (§3.1). Sees what approving a report does to the cost center's **annual budget** (warning from 80 %, alert above 100 %) and approves the team's **request forms** (purchases, business cards). |
| **Admin desk** — Lim Soyeon | Tickets · Knowledge base · Answer quality | Defines the **request forms** (fields, choices, approval route) and fulfils the requests — start, finish with a note and a file (the certificate, the order), or turn down with the reason. Questions the AI could not answer arrive as tickets with the AI's attempt. **Draft with AI**, send, and tick **Publish to the FAQ** — the next employee gets the answer instantly. Upload policies (.md .txt .pdf .docx), test retrieval. **Answer quality**: spot-check answers, say *why* a wrong one was wrong, fix it with an FAQ, and see the **regression check** confirm that every reviewed question still finds its section; benchmark receipt reading (OCR) field by field. **Payments**: checks fully approved reports, returns them or marks them paid with the payroll run, pays travel advances, and exports the payroll and accounting files. Manages people (deactivate, reset password, roles), departments and approval routes and the policy limits in Settings. |
| **Executive** — Yoon Hana | Insights · Approvals · Payments · the Organisation, Finance, Management and System pages (read) | Go/No-go against the pilot targets, CSAT and accuracy, admin time freed, **department × policy-section heatmap** (where to sell first), knowledge gaps, receipt issues, approval speed and AI agreement, and a **staffing calculator** (FTE freed). |
| **Finance** / **Auditor** (real installations) | Payments · Budgets · Accounting setup · Policy limits · Plan & billing / Insights · Payments · the other pages read-only | Sets each cost center's **annual budget** and is told when an approval takes one past 80 % or 100 %. With separated duties (`SEPARATE_DUTIES`, on by default outside the demo) only **Finance** pays reports and advances, returns them and enters exchange rates, and keeps the cost centers, corporate cards, the account mapping for the ERP and the card statements; it can also pay the subscription. The Admin desk keeps people and policy. An **Auditor** sees reports, payments, insights, settings and the audit log and can change nothing. In the public demo the Admin desk and Executive also pay, so the whole flow can be shown with the demo accounts. |
| **IT admin** — Bae Jaewon | AI engine · Sign-in & chat apps · Security & operations · Audit trail | Runs the technical side: the AI engine, single sign-on and SCIM, the chat apps (Slack, Teams, KakaoWork, NAVER WORKS), the **receipts mailbox**, backups, scheduled jobs and the e-mail test; reads the security check-up and the audit trail. Does not change people, roles or policy. Until a company appoints one — and in the public demo — the Admin desk does this too, so nobody is locked out. |

![Receipt check](../assets/screenshots/app-receipts.png)

Password for every demo account: `demo1234` (change `DEMO_PASSWORD`, or set `DEMO_MODE=false` for a real pilot).

### Flower — the assistant in the corner

Flower, a little paper plane in InfraFlow's colours, hovers in the bottom corner of every page. It greets you whenever the
page is opened or you come back to it — an offer to help, a casual hello for the time of day, or the most useful next step. Click it to
**chat** — about this project and its business model, the travel policy (answers cite the section), the person's own
tasks, or anything else — or open **Tasks**: open work per role with rolling counters, every trip and report on a
four-step line (pre-approval → report → approval → payment) and suggested next steps with a button to go there.
When nobody touches the page for a while it **suggests the next step** (e.g. "Reports waiting for your approval: 3"),
then lands for a nap and talks in its sleep; any activity wakes it. Drag and throw it (gravity, bounce, dizzy on a hard
landing), drop it near a side and it snaps to the edge facing the page, rub its wing and it giggles, right-click or
long-press for the menu (sleep, a trick, quiet mode, size, hide). On phones it hovers over the Ask AI question box
instead of covering its send button, and steps aside while the menu or a dialog is open. It does a loop-the-loop when something succeeds
and sighs at an error, thinks while the AI answers and talks while the reply types out. Works with the keyboard, on phones, and in
English / Korean / Chinese; without a model she still shows tasks, quotes the policy and answers small talk.

The character and its 33 animations are **original artwork made for InfraFlow AI**: `web/tools/plane_assets.py` draws them
in code (no third-party pictures) into 1.5 MB of H.264 "stacked alpha" video that a WebGL canvas shows with transparency in
every browser, Safari included — part of the product, fine for paying customers (`infraflow/pet/LICENSE.md`).
`ASSISTANT_CHARACTER=simple` shows a plain assistant button with the same chat and tasks instead. The behaviour follows
the ideas of dsh-pet and the DeepSeek Balance Whale Widget (idle cycle, drag-and-throw, sleep, edge snap, squishy
press, rolling digits); no art from either is used.

![The assistant: tasks and trips at a glance](../assets/screenshots/app-assistant.png)

### Ideas taken from real products

| Product | Idea used here |
| --- | --- |
| Ramp, SAP Concur | AI pre-check + recommendation for approvers; bulk-approve clean reports; per diem and approval chain worked out |
| Expensify (SmartScan) | Receipt OCR from a phone photo; receipt inbox; auto-match a receipt to the report whose trip dates contain it; duplicate detection |
| Moveworks, Zendesk AI | If the AI can't answer → ticket to a human with the AI's attempt; the human's answer is published back to the knowledge base |
| Allganize, Glean | Answers only from company documents, with citations and highlighted source passages; document upload; retrieval test |
| dsh-pet, DeepSeek Balance Whale Widget | A desktop-pet assistant in the corner: animation chain, drag-and-throw physics, sleep, edge snap and mirroring, rolling counters, chat (ideas only; the paper plane is our own artwork) |
| Korean expense tools (Bizplay, Spendit) | Mobile-first receipt flow and KRW-first amounts for Korean companies; here also the cross-department glossary ("budget code" = Cost Center Code) |

## How the AI is used — and where it is not

* **AI reads and explains**: answers in English/Korean/Chinese from retrieved policy sections only; reads receipt images into
  structured fields; writes the approver summary, ticket drafts and the insights narrative.
* **Rules decide money**: caps, time windows, deadlines, required fields and the approval chain are deterministic code
  (`infraflow/rules.py`) and every flag cites its policy section. The model cannot change a recommendation.
* **Humans stay in charge**: employees correct OCR fields, approvers decide, admins answer gaps and spot-check accuracy.
* **Four engines, one switch** (System → AI engine): Gemini or Claude (cloud), any OpenAI-compatible **local model** such as
  Ollama/LM Studio (on-premise: data never leaves the company), or **Offline** (rules + quoted policy text — the app still works).
  API keys live only in the server's `.env`; the browser never sees them. Per-user and daily AI limits protect the key.

## Knowledge base

| Document | Sections | What it covers |
| --- | --- | --- |
| Business Travel & Expense Policy v2.1 (`infraflow/seed/policy.md`) | §1–§22 | Pre-approval, approval chain, air and rail, hotel caps, per diem, taxis and cars, client entertainment and gifts, receipts (현금영수증, 세금계산서), deadlines, payment, corporate card, travel advance, cancellations, conferences, safety and emergencies, personal days, group travel, non-reimbursable items, audits, cross-department glossary |
| General Affairs Guide v1.1 (`infraflow/seed/ga_guide.md`) | GA-1–GA-8 | Office supplies, business cards, meeting rooms, visitors and access cards, parking, congratulatory and condolence support (경조사), mail and courier, repairs and lost items |
| Admin FAQ | FAQ-n | Answers the Admin desk published from tickets (visa fees and travel insurance in the demo) |

Both documents are fictional samples, but every amount is traceable: **`infraflow/seed/policy_basis.md`** lists, section by
section, the Korean law (tax proof above 30,000 KRW, the Graft Act limits, 5-year record keeping), the public benchmark
(공무원 여비 규정: 50,000 KRW per diem, hotel caps and margins; public-institution overseas rates), the market data (Seoul hotel
rates, gasoline price, taxi night hours) or the company decision behind it. The same notes appear under each section on the
**Knowledge base** page ("Where every rule comes from"); they are never given to the model. Mobile roaming and laundry are
deliberately not covered, so the demo can show the gap loop (question → Admin desk → FAQ). Replace the files, or upload the
company's own documents on the **Knowledge base** page.

**How the AI finds the right section** (`infraflow/kb.py`, visible on the Knowledge base page with a retrieval test):

1. **Keywords** — BM25 ranking over the sections, with light stemming, synonyms and the glossary ("budget code" → Cost Center Code).
2. **Korean / Chinese term map** (`infraflow/lexicon.py`) — about 550 terms such as 호텔 → hotel or 预支 → travel advance, so
   Korean and Chinese questions find the English sections without any model.
3. **Meaning** (optional, `infraflow/embed.py`) — embedding vectors from Gemini (`gemini-embedding-001`, on automatically when
   `GEMINI_API_KEY` is set) or an Ollama model (`OPENAI_EMBED_MODEL`, e.g. `bge-m3`). Vectors are cached in the database; if the
   embedding service fails, search falls back to 1 + 2 and retries after two minutes.

Only the five best sections go to the model, so answers stay fast as documents are added. Without a model (Offline), the app
quotes the documents only when they cover more than half of the question; otherwise it says "not found" and offers the Admin desk.

![Executive insights](../assets/screenshots/app-insights.png)

## Run it

### 1. On your laptop (Python 3.10+)

```bash
cd app
python -m venv .venv
# macOS / Linux
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn infraflow.main:app --port 8000
# Windows (PowerShell)
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn infraflow.main:app --port 8000
```

Open <http://localhost:8000>. Without an API key it runs in **Offline** mode. To use AI, set an environment variable before
starting, e.g. `GEMINI_API_KEY=...` (macOS/Linux: `export GEMINI_API_KEY=...`; PowerShell: `$env:GEMINI_API_KEY="..."`),
or point it at Ollama: `OPENAI_BASE_URL=http://localhost:11434/v1` and `OPENAI_MODEL=qwen3-vl:8b`.

### 2. On a server with Docker (recommended for the demo)

```bash
sudo bash deploy/setup-ubuntu.sh      # Ubuntu 22.04/24.04: installs Docker, clones, creates .env, starts
nano /opt/infraflow/app/.env          # add GEMINI_API_KEY=...  (or ANTHROPIC_API_KEY=...)
cd /opt/infraflow/app && docker compose up -d
```

Step-by-step for Alibaba Cloud ECS (region, image, size, security group, HTTPS, backups): **[docs/DEPLOY.md](docs/DEPLOY.md)**.

## Answer quality — a closed loop, not just a score

1. **Spot-check.** The Admin desk marks AI answers correct or wrong; for a wrong one it picks the reason (wrong section found,
   policy misread, condition missed, policy itself unclear, should have said "not in the documents").
2. **Fix.** The correct answer is published as an FAQ; the next employee who asks gets it, with the FAQ cited.
3. **Regression check.** Every reviewed question with a known right section is a test case. After every knowledge-base change
   (upload, switch off, delete, new FAQ) the cases are searched again; a case passes when its section is still in the top 3 the AI
   is given. Switching the travel policy off in the demo drops the check from 18/18 to 0/18 — that is the point: a change that
   breaks answers is caught the same minute, not by the next unhappy employee.
4. **Receipt reading.** A benchmark reads the sample receipts with the current model and compares every field with the printed
   value; in daily use the app counts which fields employees had to correct after the AI read them.

## From receipt to payroll — the whole workflow

| Step | What the system does | Policy |
| --- | --- | --- |
| Trip pre-approval | The employee requests the trip; the **rules work out the estimate** (hotel cap × nights, per diem × days, transport, other). The manager approves in Approvals → Trip requests and the system **issues PA-YYYY-NNN**. A report must use an issued, approved number of the same employee; it can start from it and shows **budget vs actual** — more than 20 % over, or other dates, is flagged and a changed trip goes back for approval with the same number | §2 |
| Receipts as PDF | Hotel folios, e-tickets and invoices can be uploaded as **PDF**: the text layer is read (by the AI, or by the rules when there is no model); a scanned PDF goes to Gemini / Claude as a document. Minibar, in-room movies, spa, laundry and upgrades on a bill are listed and taken out with one click | §5.3, §20 |
| Foreign currency | Converted at the rate **valid on the receipt date** (17 currencies built in; Finance enters its rates or switches on the daily ECB reference rates). A currency without a rate is an error and blocks submission — never counted as 0 KRW | §9.2 |
| Corporate card | Each line says how it was paid — the employee's own card or the **department's shared card**. Client entertainment over 30,000 KRW on a personal card is an error; card use at night, on weekends or **public holidays** needs a reason; blocked merchant types are flagged (whole words, so "Barcelona" is not a bar); card lines are **not reimbursed** | §8.8, §12.3, §13 |
| Travel advance | Requested on the draft by staff without their own card, **at least 5 business days before departure** (overseas 5+ days or estimate over 2M KRW, up to 70 %), paid by Finance, **deducted** when the report is paid; a larger advance becomes an amount to repay; unsettled after 30 days → flagged for payroll deduction | §12.4, §14 |
| Policy limits | Every amount the rules check (hotel caps, per diem, entertainment, receipt and card thresholds, approval and pre-approval limits, advance) is in **Policy limits**, next to the number the active policy text states. A new policy version that changes an amount shows as a difference until the Admin applies it — the AI's answer and the receipt check cannot drift apart | all |
| Archive copy | Each submitted report has an **archive sheet** (A4) with the 결재 boxes and seals, every line, the check at submission, the approval history and the receipts — printed or saved as PDF from the browser | §21 |
| Approvals | Chain by total; **delegates** while away (same level or higher); reminder before and **escalation** after 3 business days — one decision then covers both steps; returned reports restart the chain | §3 |
| Business days | Monday–Friday except **Korean public holidays** and substitute holidays (2026–2027 built in; `HOLIDAYS_EXTRA` adds one-off days). Used by the approval clock, card checks and payday: when the 25th is a weekend or holiday, Finance pays on the business day before | §1.3, §12.1 |
| Finance check | Nothing is "paid" by the calendar: Finance checks the approved report, returns it with a comment or **marks it paid** with the payroll run; payroll file (one line per report: pay / repay) and accounting file (every line with currency, rate, KRW, card or personal, open flags) | §3.5, §12 |
| Personal car, proof, personal days | Car trips are typed by hand: distance × the per-km rate Finance publishes, route required, a map screenshot as proof, no fuel in the own city with a car allowance. Korean receipts carry their kind of proof (card slip, cash receipt for business use, tax invoice; a simple receipt only up to 30,000 KRW). Personal days added before or after a trip (approved with the pre-approval) make their hotel nights and local costs the employee's, and airfare is paid up to the business-dates fare | §7.3, §7.7, §9.4, §18 |
| Changes, conferences, split bills | Change and cancellation fees need a business reason or a disruption (personal reasons and no-shows are the employee's); conference fees need approval before registering; one bill split into lines to stay under a limit, or claimed by several colleagues, is flagged | §15, §16, §19 |
| Budgets | Finance sets each cost center's budget for the year; used, waiting and pre-approved trips are shown per cost center; the approver sees the budget before and after the report | — |
| Notifications | Each step notifies the next person — in the app (bell), by **e-mail** when SMTP is set, and as a **push notification** on the phones and computers where the person turned them on. E-mail goes out in the recipient's language; the bell shows every message in the language the reader has chosen now | — |

## Security and operations

| Area | What the app does |
| --- | --- |
| Passwords | PBKDF2-HMAC-SHA256 with 600,000 iterations (OWASP); older hashes upgraded at the next sign-in; at least 10 characters |
| Sessions | Signed tokens that expire after 12 h, kept by the browser in an **HttpOnly, SameSite=Strict cookie** that no script can read; changes made with it need the app's header and this site's Origin (CSRF). **Sign-out ends the token on the server**; "sign out on all devices", a password change, an Admin reset or deactivation ends every older token at once |
| Two-step sign-in | Authenticator-app codes (TOTP, RFC 6238) with a QR code to set up, one use per code, ten single-use recovery codes and an Admin reset for a lost phone; compulsory for Admins in a real installation (`REQUIRE_2FA`) |
| Request limits | 600 requests a minute per signed-in person (each visitor of a shared demo account counts separately) and 300 per public address without a session (600 in the public demo) → HTTP 429 with `Retry-After` (sign-ins and AI calls have their own limits) |
| Uploads and headers | Images checked by their first bytes, PDF/Word by type, pages and unpacked size; receipt images served with a sandbox policy. Strict CSP (no inline script, `base-uri`, `form-action`, no plugins), COOP, CORP, Permissions-Policy, `no-store` on every API answer |
| Security check-up | Security & operations lists what to fix before real data: HTTPS, demo mode, signing key, two-step coverage, a leftover first-admin password, backups and off-site copies, e-mail encryption, the assistant's artwork licence, the plan |
| Separation of duties | **Finance** and **Auditor** roles. In a real installation only Finance marks reports paid, returns them from payment, pays advances and enters exchange rates; the Admin desk manages people and policy but cannot release money; Auditors read everything and change nothing; nobody changes their own role (`SEPARATE_DUTIES`) |
| AI safety and cost | Employee notes, report titles and PDF text reach the model only inside tagged "data, not instructions" blocks they cannot close (prompt injection). A person waits at most 20 s per model (`AI_TIMEOUT_INTERACTIVE`), then gets the policy quotes and the question is marked `fallback` for review. Every call is logged with the model and the provider's token counts |
| Off-site backups | Daily and manual backups are encrypted with AES-256-GCM (scrypt-derived key) and uploaded to any S3-compatible bucket with AWS Signature V4 — no extra tools; `python -m infraflow.backup decrypt` opens a copy (`BACKUP_REMOTE_*`, `BACKUP_ENCRYPTION_KEY`) |
| Plan & usage | The plan in force (pilot, Department Plan, Company Package, Enterprise) with its limits on people, departments and documents — checked only when something is added, never on daily work — and this month's questions, receipt checks, reports, AI calls and tokens per department with the estimated model cost |
| Server | `deploy/harden-ubuntu.sh` (opt-in, dry run first): firewall for SSH/80/443 only, fail2ban for SSH, automatic security updates, Docker log limits |
| Permissions | Six roles plus "only your own" checks on every record; role, department and active flag are read from the database on every request, so changes apply immediately. A page a role may not open sends a typed URL back to that role's start page, and a page that fails shows a message instead of a blank screen |
| Password guessing | 8 failures per account from one address, 40 per account overall, 30 per public address in 15 min → wait; lockouts are audited. One machine cannot lock a colleague out |
| Receipt images | Links are HMAC-signed and expire after 12 h (like pre-signed S3 links) |
| Client address | X-Forwarded-For is trusted only from the proxy on the private network, so it cannot be faked |
| Database | **MySQL 8.4** in its own container (InnoDB, utf8mb4, strict mode, TLS on the Docker network, no public port; passwords generated into `.env`), or a managed MySQL via `DATABASE_URL`. The MySQL tables are derived from the one versioned schema in `db.py`; writes that belong together run in one transaction. An older SQLite database moves in by itself on the first start (row counts checked, file kept unchanged). Without `DATABASE_URL` (laptop, tests) the same code runs on SQLite in WAL mode. Daily backup from one consistent snapshot, 14 kept, downloadable by the Admin, restorable into either engine (`python -m infraflow.backup restore …`) |
| Public demo | `DEMO_MODE` keeps one-click accounts, but whatever would change things for every visitor is refused: downloading backups, switching the AI engine, deleting or switching off the core policy, deactivating or re-roling the seeded people, changing policy limits, exchange rates or department heads, resetting more than once in 5 minutes, the OCR benchmark more than once in 10, backups more than once in 10. Addresses in the log and in "my data" are shortened (180.71.\*.\*); visitors' uploads are removed after 2 h and the demo data is restored every night (`DEMO_RESET_HOUR`). A closed classroom server can set `DEMO_LOCKS=false`. **Each visitor works in a copy of the demo company of their own** (`DEMO_SANDBOX`): made at the first sign-in (SQLite's online backup, or a MySQL database `<name>_d_<id>`), chosen by a signed cookie, the same copy for every demo person the visitor signs in as, removed after `DEMO_SANDBOX_HOURS` (12); at most `DEMO_SANDBOX_MAX` (100) copies and `DEMO_SANDBOX_PER_HOUR` (20) per address, then the shared demo |
| Who may call what (v1.7) | `tests/access_test.py` reads every route from the app: each is behind `@api` with its roles, or one of the reviewed public routes, or one of the reviewed routes that check their caller themselves (signatures, signed links, tokens) — a new route nobody reviewed fails. Every role-limited route is called as each of the 7 roles and without a session (556 calls), and colleagues of the same and of another department and a manager of another department try 225 ways to read or change one employee's records |
| Packages and code scanned (v1.7) | Every push: `pip-audit` (known vulnerabilities in the pinned Python packages), `npm audit` (web packages) and `bandit` (static scan of the server code; each accepted finding is marked with its reason in the code). Every outgoing request goes through one function that refuses schemes other than http(s) |
| Exports | Payroll and accounting CSV cells that Excel would run as a formula (`=`, `+`, `-`, `@` …) are written as text (OWASP CSV injection) |
| HTTPS | **One app container behind Caddy** in every mode: your own IP certificate (e.g. ZeroSSL, 90 days), an automatic Let's Encrypt IP certificate (6-day, renewed by itself) or a domain. HTTP is redirected to HTTPS (validation files under `/.well-known` stay reachable), HSTS is sent; Settings shows issuer, expiry, browser trust and whether it renews itself |
| Audit | Sign-ins, lockouts, approvals, escalations, payments, exports, uploads, fixes, role changes, backups and migrations are logged |
| Personal information | A notice generated from the settings in force (incl. which AI service receives questions and receipt images, and whether that is outside Korea); acknowledged once in a real installation; **download my data**; daily retention clean-up (unused receipt images after 7 days, question text after 2 years, expense records after 6 years) |
| Scheduled jobs | Backups, approval reminders/escalation, ECB rates, unsettled advances, retention, e-mail retries, health checks — run inside the app by one process (several workers or servers: one holds the scheduler lease); Settings shows the last run and has **Run now** |
| Audit trail (v1.7) | Every audit entry carries the SHA-256 hash of the one before (a chain); database triggers refuse to change or delete entries, and Audit trail → **Verify** recomputes the chain. Retention prunes old entries behind a signed anchor, so the rest still verifies |
| Cost-center co-sign (v1.7) | A report charged to another department's cost center needs that cost center's owner as the second approver (Accounting setup → Cost centers) |
| Single sign-on (v1.7) | OpenID Connect (Microsoft Entra ID, Google Workspace, Okta, Keycloak) with PKCE, state and nonce, keys from the provider's JWKS — or **SAML 2.0** for providers that speak only SAML (AD FS, groupware and HR suites): no DTD or entities, one signed assertion, exclusive canonicalisation and SHA-256 or better only, the configured certificate only, everything read from the signed bytes (signature wrapping and comment truncation fail), audience, recipient, times, a request ID used once and assertion IDs remembered (replay). E-mail domains limited; optionally SSO only (passwords for Admins only). **SCIM 2.0** lets the directory create, update and deactivate people; a CSV import does the same by hand |
| AI under your contract (v1.7) | Azure OpenAI, Vertex AI and AWS Bedrock in a Korean region beside Claude, Gemini and on-premise models. Resident numbers, card numbers, phone, passport and account numbers are **masked before text leaves for a cloud model** (`AI_REDACT`); receipt images can be kept on the on-premise model (`AI_VISION_PROVIDER`). Answers stream as they are written. **Golden answers**: 11 fixed questions graded (by rules and an AI judge) after every engine or policy change |
| Finance links (v1.7) | Corporate-card statements (CSV/XLSX, card company formats) matched to expense lines: missing receipts, amount differences and personal use flagged, holders told. Business numbers checked (check digit, and with the tax office when `NTS_API_KEY` is set: closed or suspended businesses flagged); VAT split by tax type. Journal export for the ERP (Korean general format, SAP Business One, generic) with the company's account mapping |
| Chat apps (v1.7) | Slack (signed requests, HMAC v0), Microsoft Teams (Bot Framework JWT; the app can be installed for everyone through Microsoft Graph), NAVER WORKS (HMAC signature, service-account JWT), KakaoWork (secret callback URL): ask policy questions, send receipts, get notifications and **approve** — only the approver can, and the audit trail says which app was used. Keys are entered in Settings (encrypted) — per company on a shared installation |
| Receipt files (v1.7) | On the data volume, or in an S3-compatible bucket (`FILES_STORAGE=s3`, SigV4, a folder per company), optionally encrypted with AES-256-GCM before upload |
| Several workers / servers (v1.7) | Two workers by default (`WEB_CONCURRENCY`, `python -m infraflow.serve`); request limits, cooldowns and the scheduler lease are shared through the database or Redis, so limits hold across processes and only one process runs the jobs |
| Workers that get stuck or wear out (v1.7) | uvicorn restarts a worker that dies or stops answering (5 s). A thread in each worker (`watchdog.py`) also catches what that cannot see: an event loop that has not run for 30 s or a thread pool that has had no free thread for 120 s → the stacks of all threads go to the log and the worker is replaced. Every worker is renewed after ~50,000 requests or above 768 MB — one at a time (a lease in the database), finishing its requests while the other serves; a stopping worker first waits half a second, so requests already on their way are answered, not cut off |
| Load (v1.7) | `tests/load_test.py`, two workers, the load generator on the same machine. **MySQL** (CI, 4 cores): about 460 requests a second with 10–100 users clicking non-stop, p95 42 ms at 10 users, 94 ms at 25, 399 ms at 100, no errors. SQLite (2 cores): about 1,100 a second, p95 185 ms at 100 users; one worker about 630. 16 people signing in at once all got in within 0.8 s. Each simulated user clicks without pausing — a person waits seconds between clicks — so 100 of them stand for far more people at work; a cloud AI model adds its own waiting time per answer |
| Health alerts (v1.7) | Every 10 minutes: database, disk, backups, certificate, AI engine, e-mail, Redis; a change is posted to Slack, Teams, Discord or any JSON webhook. `/api/health?detail=1` with a token for uptime monitors |
| Several companies (v1.7) | `TENANCY=multi`: each company at its own subdomain with **its own database and folders**; sessions only work for the company that issued them; caches and counters per company. Sign-up with a pilot, **Toss Payments** card billing (자동결제) or **Stripe** subscriptions (signed webhooks), grace days then a pause (sign-in, payment and data export still work; nothing deleted). An operator API lists, suspends and re-plans companies. Caddy gets a certificate per company address only after the app confirms it |
| Licence keys (v1.7) | A private installation's plan can come from an Ed25519-signed licence (`LICENSE_KEY`); an expired, changed or foreign key stops additions (people, departments, documents), never daily work. A contract check, not copy protection |

## Tests

```bash
cd app
python tests/i18n_test.py      # every visible text (UI, check labels, limits, holidays, server errors, notifications) exists in English, Korean and Chinese
python tests/bundle_test.py    # the committed web bundle (infraflow/static) was built from the current web/src
python tests/smoke_test.py     # starts the real server on a temp database and walks through all four roles (and the assistant's tasks and offline chat)
# Every server test runs on SQLite by default; against MySQL: DATABASE_URL='mysql://root:<pw>@127.0.0.1:3306/ift_{datadir}?ssl=off' python tests/…
python tests/security_test.py  # sign-out, throttling, deactivation, passwords, signed links, backups, migrations, certificate check
python tests/quality_test.py   # review → reason → FAQ fix → regression check; a knowledge-base change that breaks answers is caught
python tests/finance_test.py   # pre-approval + PA checks, policy limits, PDF receipts, exchange rates, card, advance, holidays, Finance pay/return + CSV, delegates, escalation, e-mail, privacy, demo housekeeping
python tests/ai_mock_test.py   # every AI code path (incl. the OCR benchmark) against a fake OpenAI-compatible model server
python tests/commercial_test.py  # cookie session + CSRF, two-step sign-in (RFC 6238 vectors, replay, recovery codes, Admin reset), request limits, upload checks, headers, plan limits and usage, security check-up, artwork switch
python tests/audit_fixes_test.py  # PDF receipts stay attached, PA numbers past 999, approver vs employee wording, AI time budget + tokens, prompt isolation, edits after OCR, encrypted off-site backup to a fake S3 (AWS SigV4 vector), separation of duties, assistant notes per installation, MySQL reconnect
python tests/kb_test.py        # retrieval quality in en/ko/zh, documents written in Korean / Chinese, offline "not found", semantic search against a fake embedding server
python tests/css_test.py       # no CSS declaration is silently overridden by a later identical selector
python tests/controls_test.py  # audit hash chain + triggers, cost-center co-sign, CSV people import, health alerts, seals
python tests/enterprise_ai_test.py  # Azure / Vertex / Bedrock requests (SigV4, service-account JWT), masking, streaming, golden answers
python tests/finance_links_test.py  # card statements and matching, business numbers + tax office, VAT split, ERP journal
python tests/identity_test.py  # OIDC sign-in against a fake identity provider (PKCE, nonce, key rotation), SSO-only, SCIM 2.0
python tests/chat_test.py      # Slack, Teams, KakaoWork and NAVER WORKS against fake platforms: signatures, answers, receipts, approvals, keys entered in the app, Graph install
python tests/scale_test.py     # three workers sharing limits through the database and Redis, one scheduler
python tests/storage_test.py   # receipt files in a bucket against a fake S3 (every signature recomputed), encryption, retention, push
python tests/tenancy_test.py   # several companies: sign-up, isolation, Toss and Stripe against fakes, daily billing, suspension, operator API, licence keys
python tests/roles_test.py     # IT administrator, Admin desk and Finance: who changes which settings
python tests/access_test.py    # every route × every role, and one person's records stay theirs (225 attempts by colleagues)
python tests/sandbox_test.py   # the public demo: a copy per visitor, the limits, removal after DEMO_SANDBOX_HOURS
python tests/saml_test.py      # SAML 2.0 signed by the JDK's XML-signature code; wrapping, comments, replay and other attacks refused
python tests/stability_test.py # a stuck event loop or thread pool, renewal by requests and memory: workers replaced, no request lost
python tests/load_test.py      # 16 sign-ins at once, then 10/25/50/100 users clicking non-stop: requests a second, p50/p95/p99, errors
python tests/policy_gaps_test.py  # personal car (§7), proof of payment (§9.4), changes (§15), conferences (§16), personal days (§18), split and shared bills (§19)
python tests/followup_test.py  # follow-up questions in Ask AI and the chat apps: read with the earlier question, a new subject searched alone
python tests/budgets_test.py   # budgets per cost center: set by Finance, managers see their own, approvers warned, Finance notified
python tests/servicedesk_test.py  # request forms: the right form found, the approval route, the Admin desk fulfils with a file, forms edited
python tests/mailin_test.py    # receipts by e-mail against a fake IMAP mailbox: PDF, photo and body e-receipts; forged senders refused
python tests/push_test.py      # installable app and push: RFC 8291's example, VAPID signature, pushes decrypted at a fake push service
python tests/ui_flow_test.py   # browser: scan → report → submit → approve → fix a wrong answer → Finance pays → several receipts at once → a request form → trip pre-approval → archive sheet (needs Playwright)
```

GitHub Actions runs all of them on every push (`.github/workflows/tests.yml`); `requirements.txt` pins the exact versions tested.

The smoke test also checks that the seeded pilot reproduces the numbers in the deck: repeat questions −55%, CSAT 84%
(weekly 71 → 83 → 93%), accuracy 92%, 3.1 admin hours freed in week 3, 7 of 8 weekly active users.

## Architecture

```
Browser (React, built to infraflow/static)  ──JSON/HTTPS──▶  infraflow/main.py (assembles the app, security headers, start-up)
                                                              ├─ api/         one module per area: account, ask, receipts, reports, payments,
                                                              │               trips, tickets, knowledge, quality, insights, admin (+ common.py)
                                                              ├─ kb.py        documents → sections → retrieval (+ glossary, embeddings)
                                                              ├─ ai.py        Claude | Gemini | OpenAI-compatible (Ollama) | offline
                                                              ├─ rules.py     policy rules, per diem, approval chain, payment date
                                                              ├─ limits.py    the amounts the rules check, read against the policy text
                                                              ├─ trips.py     trip pre-approval, estimates, PA numbers
                                                              ├─ pdfreceipt.py PDF e-receipts: text layer, fields, non-reimbursable charges
                                                              ├─ holidays.py  Korean public holidays (business days, payday)
                                                              ├─ services.py  expenses, reports, approval routing
                                                              ├─ quality.py   review reasons, regression check, OCR accuracy
                                                              ├─ finance.py   payment step, travel advances, payroll/accounting CSV
                                                              ├─ fx.py        exchange rates by date (+ ECB via Frankfurter)
                                                              ├─ notify.py    in-app + e-mail notifications (recipient's language)
                                                              ├─ privacy.py   notice, my data, retention; jobs.py scheduled jobs
                                                              ├─ analytics.py KPIs, heatmap, go/no-go
                                                              ├─ auth.py      passwords, sessions, throttling, signed links
                                                              ├─ db.py        MySQL / SQLite, one versioned schema; backup.py daily copies, restore
                                                              ├─ ai_cloud.py  Azure OpenAI, Vertex AI, Bedrock; redact.py masking; golden.py
                                                              ├─ sso.py       OpenID Connect; api/identity.py SCIM 2.0; chat.py Slack/Teams/KakaoWork/NAVER WORKS
                                                              ├─ cards.py     card statements; biz.py business numbers, VAT; ledger.py ERP journal
                                                              ├─ health.py    checks + alerts; shared.py state across workers (DB / Redis)
                                                              ├─ storage.py   receipt files: data volume or S3-compatible bucket
                                                              ├─ tenancy.py   which company a request belongs to; control.py the list of companies
                                                              ├─ billing.py   Toss Payments, Stripe, the daily billing job; license.py licence keys
                                                              └─ MySQL 8.4 (container mysql) + receipt images (DATA_DIR/uploads)
```

```
app/
├─ infraflow/            Python package (api/ routes, rules, AI layer, seed data, built web app in static/)
├─ web/                  React source (src/: pages/, pages/reports/, pages/receipts/, pages/settings/, styles/ partials), build script
├─ tests/                i18n, bundle, smoke, security, quality, finance, ai_mock, kb, css, controls, enterprise_ai,
│                        finance_links, identity, chat, scale, storage, tenancy, ui_flow
├─ deploy/               setup-ubuntu.sh, update.sh (picks the HTTPS mode), Caddyfile (domain), Caddyfile.ip (Let's Encrypt IP), Caddyfile.cert (own certificate),
│                        Caddyfile.multi (several companies: a certificate per company address)
├─ Dockerfile, docker-compose.yml, .env.example, requirements.txt
└─ docs/DEPLOY.md
```

The stylesheet is split into ordered partials (`web/src/styles/01-…08-`); the order is the cascade, and `tests/css_test.py`
fails if a declaration is dead (always overridden by a later identical selector).

Rebuild the web app after changing `web/src` (Node 18+): `cd web && npm install && npm run build`.

## Limits of this version (honest list)

* Pilot numbers are **simulated**; real validation needs a real 3-week pilot.
* Semantic search uses an in-process vector scan (fine for hundreds of sections). Thousands of documents would need a vector index (e.g. sqlite-vec or pgvector).
* SCIM and the CSV import create people, but managers and department heads are still set in People & organisation, not read from the HR system.
* Several companies (`TENANCY=multi`) share one app; each company connects its own SSO and chat apps (Sign-in & chat apps). Several
  app *servers* need `FILES_STORAGE=s3` (or a shared volume) and shared state (`REDIS_URL` or `SHARED_STATE=db`).
* Payment providers were tested against fake Toss and Stripe servers built from their public API documentation, not with real
  merchant accounts; Toss card billing needs a 자동결제 (billing) contract with Toss Payments.
* Licence keys are a contract check: whoever runs the source code can remove it.
* Write transactions take one named lock (`GET_LOCK`), so they run one after another, as they did on SQLite — simple and
  safe for a pilot of a few departments. Thousands of daily users would move to row-level locking per workflow step and
  several app containers; a managed MySQL (RDS) would add replicas and point-in-time recovery.
* The regression check covers retrieval (does the right section reach the AI?), not the wording of the AI's answer; that part
  stays with the Admin spot-check.
* The automatic IP certificate (Caddy + Let's Encrypt `shortlived`) is configured and documented but was not issued from the
  development environment; try it on the server, and keep the ZeroSSL setup as the fallback.
* The own-certificate setup (`ip-cert`, Caddy + one app container) was tested with Caddy 2.10 and a self-signed
  certificate for 127.0.0.1 (HTTP → HTTPS redirect, no-SNI access by IP, HSTS, validation files over HTTP), not on the real server.
* No live ERP/payroll connection: Finance exports the payroll file and a journal in the ERP's import format (Korean general,
  SAP Business One, generic) and marks reports paid; a direct interface (e.g. Douzone API) would replace the import.
* Card statements are imported as files (CSV/XLSX). A live feed from the card companies (e.g. through CODEF) is not built:
  CODEF publishes its card-approval API only in its signed-in developer portal, and a contract is needed. Business numbers
  are checked with the tax office only with `NTS_API_KEY`.
* Chat apps: Teams reaches a person once the app is installed for them (by them, or for everyone through Graph, which needs
  the Microsoft 365 administrator's consent); KakaoWork callbacks are protected by a secret in the URL (KakaoWork documents
  no request signature). Chat apps were tested against fake platforms built from their public documentation.
* SAML sign-in accepts a narrow profile (enveloped signatures, exclusive canonicalisation, SHA-256 or better, no encrypted assertions,
  no IdP-initiated sign-in). It was tested against signatures made by the JDK's XML-signature implementation and the known
  attacks, not yet against a customer's own identity provider — try it there before switching off passwords.
* No external penetration test has been done; the tests above are the project's own. Before real customer data, have one done.
* Receipt images are not masked (a picture cannot be masked reliably); keep them on an on-premise model with `AI_VISION_PROVIDER`.
* The built-in exchange rates are **demo reference rates**; a real installation enters Finance's rates or sets `FX_AUTO=true`.
* The public demo's copies per visitor need local file storage (`FILES_STORAGE=local`); with S3 receipt storage every visitor uses the shared demo.
* Follow-up questions are recognised by their wording ("and…", "what about…", "그럼…요?", "那…呢？", a bare word) and by what
  the question alone finds; a follow-up worded like a new question is answered on its own.
* Receipts by e-mail need a mailbox the app can read over IMAP and a mail server that writes Authentication-Results
  (Google Workspace, Microsoft 365 and NAVER WORKS do); a photo sent while the AI is off arrives as a line to type in. An
  e-receipt in the body of a message is kept as a PDF of its text, not as the original HTML.
* Push notifications need HTTPS (an IP certificate works); on iPhone they work only after "Add to Home Screen" (iOS 16.4+).
* Budgets count reports by the trip's start date and in KRW; they are travel and expense budgets, not the company's
  general ledger budget.
* Korean public holidays are built in for 2026 and 2027 (from the government almanac). Later years, and one-off holidays such as an election day, go in `HOLIDAYS_EXTRA`; Security & operations warns from October of the last covered year.
* The personal-information notice is generated from the settings in force, but the company's own notice and any consent
  for transfers abroad must be reviewed by its privacy officer or a lawyer.
