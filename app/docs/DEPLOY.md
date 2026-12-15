# Deploying InfraFlow AI on a cloud server (Alibaba Cloud ECS example)

Works the same on any Ubuntu server (AWS Lightsail, Naver Cloud, a company VM). Time needed: about 20 minutes.

## 1. Buy the server — choices that matter

| Setting | Choose | Why |
| --- | --- | --- |
| **Region** | **Singapore**, **Japan (Tokyo)** or **Korea (Seoul)** if listed. **Not** mainland China, **not** Hong Kong | The Gemini API and Google AI Studio do not serve mainland China or Hong Kong ("User location is not supported"); Docker Hub is hard to reach from the mainland; public websites in mainland regions need ICP filing (备案). |
| **Image** | System image → **Ubuntu 24.04 64-bit** (22.04 also fine) | The install script targets Ubuntu. The "Docker" app image also works; panel images (宝塔, 1Panel) are not needed. |
| **Size** | **2 vCPU, 4 GB RAM, 40 GB disk** | Enough for the app and its MySQL database (~300 MB); the AI runs at Google/Anthropic. 2 GB RAM works too. A local model on the server needs ≥ 16 GB RAM or a GPU (see §7). |
| **Network** | Public IPv4, pay-by-traffic, 3–5 Mbps | A class demo uses very little traffic. |
| **Security group** | Open **22** (SSH), **80** (HTTP), **443** (HTTPS) | Nothing else needs to be open. |
| **Login** | Key pair, or a strong password you keep to yourself | Never share the password or the `.env` file. |

## 2. Connect

Alibaba console → your instance → **Remote connection (Workbench)**, or from your computer: `ssh root@<public-ip>`.

## 3. Install (one command)

```bash
curl -fsSL https://raw.githubusercontent.com/Xicc00/InfraFlow-AI/main/app/deploy/setup-ubuntu.sh | sudo bash
```

It installs Docker, clones the repository to `/opt/infraflow`, creates `/opt/infraflow/app/.env` with a random secret and
random database passwords, builds and starts the app and its MySQL database (the first start takes about a minute). Open `http://<public-ip>` — the login page with the demo accounts should appear (AI is *offline* until §4).

## 4. Add the AI key

1. Get a Gemini key at <https://aistudio.google.com/apikey> (free tier is enough for a demo) — or an Anthropic key.
2. On the server:

```bash
nano /opt/infraflow/app/.env      # set GEMINI_API_KEY=...   (Ctrl+O, Enter, Ctrl+X to save)
cd /opt/infraflow/app && docker compose up -d
```

   The default model is `gemini-4-hydrogen` with a low thinking level (fast answers). To change it later, edit
   `GEMINI_MODEL` / `GEMINI_THINKING` in `.env` and run the same `docker compose up -d --force-recreate`.
3. Sign in as **Admin desk** (or the **IT admin**) → **AI engine** → **Test**. "Answered in … ms" means it works.
   If you see *region* errors, the server is in an unsupported region — create it in Singapore/Tokyo/Seoul.

## 5. Everyday commands

```bash
cd /opt/infraflow/app
docker compose logs -f app                       # see what the server is doing
docker compose restart app                       # restart
sudo bash /opt/infraflow/app/deploy/update.sh   # update to the newest version (database migrations run by themselves, after a backup)
docker run --rm -v app_infraflow-data:/data -v "$PWD":/b alpine tar czf /b/backup.tgz /data   # off-site copy: database backups + receipt images
docker compose exec app python -m infraflow.backup list    # the database backups (and which database engine runs)
```

Reset the demo data before a presentation: sign in as Admin desk → Security & operations → **Reset demo data**.

### Database (MySQL)

The data lives in **MySQL 8.4**, in its own container (`mysql`) and volume (`app_mysql-data`). It is reachable only
inside the Docker network — no port is open to the internet — and the app talks to it over TLS. `setup-ubuntu.sh` /
`update.sh` create the two passwords (`MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD`) in `.env` the first time; nobody has to
type them, and they are never shown. **Security & operations → Backups** shows the engine, its version, the size and the encrypted connection.

* **Coming from an older version (SQLite):** nothing to do. On the first start with MySQL the app copies the SQLite
  database in, compares the row counts of every table, and renames the file to `infraflow.db.moved-to-mysql-<time>`
  (kept unchanged — the way back). The audit log records how many rows moved. Check: `docker compose logs app | grep -i mysql`.
* **Look inside** (read-only questions, e.g. for a report): `docker compose exec mysql sh -c 'mysql -uinfraflow -p"$MYSQL_PASSWORD" infraflow'`.
* **A managed database** (e.g. Alibaba Cloud ApsaraDB RDS for MySQL 8.x): create a database and a user there, then set
  `DATABASE_URL=mysql://<user>:<password>@<host>:3306/<database>?ssl=verify` in `.env` and run `update.sh`
  (the local `mysql` container keeps running but is not used). Tables are created by the app on start.
* **Stay on SQLite** (e.g. a very small server): `DATABASE_URL=sqlite` in `.env`.

### Backups and restore

* The app writes a consistent copy of the database every day at 03:00 (Korean time) into the data volume
  (`/data/backups`, newest 14 kept), before every schema update and before every restore. Each copy is one SQLite file —
  with MySQL too (exported from one consistent snapshot) — so it opens in any SQLite tool and restores into either engine.
  **Security & operations → Backups** shows them; the Admin can **Back up now** and download a copy to keep off the server. Receipt
  images are not inside the database copy — use the `tar` line above for a full off-site copy (e.g. to Alibaba Cloud OSS) once a week.
* **Off-site, encrypted (since v1.6).** A copy on the same disk is lost with the disk. Set `BACKUP_REMOTE_URL`, `_BUCKET`,
  `_KEY_ID`, `_SECRET` and `BACKUP_ENCRYPTION_KEY` in `.env` (see `.env.example`) and every daily and manual backup is also
  encrypted with AES-256-GCM and uploaded to an S3-compatible bucket (AWS S3, Alibaba Cloud OSS, NCP Object Storage,
  Cloudflare R2, MinIO — signed with AWS Signature V4, no extra tools). Give the access key permission to **write** to that one
  bucket only, and turn on the bucket's version history or object lock so a stolen server key cannot delete old copies. Keep
  the passphrase in a password manager too: without it the copies cannot be opened. Security & operations
  show whether the last copy arrived. To use one, download the `.db.enc` file from the bucket into the data volume, then:

```bash
docker compose exec app python -m infraflow.backup decrypt /data/backups/<name>.db.enc /data/backups/<name>.db   # uses BACKUP_ENCRYPTION_KEY
docker compose exec app python -m infraflow.backup restore <name>.db
docker compose exec app python -m infraflow.backup upload            # send the newest backup off-site now
```
* Restore one database copy (the current data is saved as a `before-restore` copy first):

```bash
cd /opt/infraflow/app
docker compose exec app python -m infraflow.backup list                               # pick a name
docker compose exec app python -m infraflow.backup restore infraflow-<time>-daily.db
docker compose restart app
```

### E-mail notifications

Every step of the workflow notifies the next person in the app (the bell). To e-mail them too, put the company's mail
server in `.env` and restart:

```
SMTP_HOST=smtp.your-company.com      # or smtp.gmail.com / smtp.office365.com / Alibaba DirectMail
SMTP_PORT=587
SMTP_SECURITY=starttls               # starttls (587) | ssl (465) | none
SMTP_USER=infraflow@your-company.com
SMTP_PASSWORD=…                      # an app password; never paste it into a chat
SMTP_FROM=infraflow@your-company.com
APP_URL=https://infraflow-ai.top     # links in the e-mails (with HTTPS_MODE=domain this is the default)
```

Security & operations → **Notifications** → **Send a test**. Demo and example addresses (`*.demo`, `example.com`) are never mailed.

### Exchange rates

The built-in rates are demo reference values. Either Finance enters its rates in Accounting setup → **Exchange rates** (each with
the date it is valid from), or set `FX_AUTO=true` to store the ECB reference rates every working day at 01:00 (Frankfurter API,
no key; the server needs outgoing internet). Lines not yet submitted are repriced when a rate changes.

### Public demo

With `DEMO_MODE=true` (the default) anyone with the address can sign in with the one-click demo accounts, including
Admin and Finance Director. So that one visitor cannot spoil the demo for the others, the app refuses: downloading a backup,
switching the AI engine, deleting the core policy documents, a second reset within 5 minutes and the OCR benchmark more than
once in 10 minutes. Sign-in addresses in the log are shortened (`180.71.*.*`); documents visitors upload are removed after
2 hours; the demo data is restored every night at `DEMO_RESET_HOUR` (05:00 Korean time; `-1` = never). With a cloud AI key on a
public server, also lower `AI_DAILY_LIMIT` (e.g. 300 calls a day). For a closed classroom server you can set `DEMO_LOCKS=false`.

**A copy per visitor** (`DEMO_SANDBOX`, on with `DEMO_MODE=true`): when a browser signs in for the first time it gets its own
copy of the demo company, and everything that visitor does stays in that copy — another visitor sees the untouched demo.
The visitor can sign in as each demo person in turn inside the same copy (the employee submits, the manager approves). On
SQLite the copy is a file under `DATA_DIR/sandboxes/`; on MySQL a database `infraflow_d_<id>` — the grant `deploy/update.sh`
gives the app (`infraflow\_%`) covers it. Copies are removed after `DEMO_SANDBOX_HOURS` (12) by the hourly job; at most
`DEMO_SANDBOX_MAX` (100) exist (making one more removes the oldest), and one address starts at most `DEMO_SANDBOX_PER_HOUR`
(20) an hour — after that it uses the shared demo, which still works. Needs `FILES_STORAGE=local`. `DEMO_SANDBOX=false`
goes back to one shared demo.

### Policy limits

**Policy limits** lists every amount the rule engine checks next to the number written in the active policy
document. After uploading a new policy version, amounts that changed show as *differs from the policy*; **Use the policy's
amounts** makes the rules follow the new text. "Reset demo data" restores the demo values.

### Public holidays

Business days (the 3-day approval limit, reminders, the 5-day notice for travel advances, card checks and the payroll
date) skip Korean public holidays. 2026 and 2027 are built in, from the government almanac, substitute holidays included.
When the government adds a day (an election, a temporary holiday), or for 2028 onwards, list the dates in `.env` and run
`update.sh`:

```bash
HOLIDAYS_EXTRA=2028-01-01,2028-01-26,2028-01-27,2028-01-28
```

Security & operations → **Scheduled jobs** shows the next holidays and warns from October of the last built-in year.

### Personal information

The app shows a privacy notice generated from the settings in force (which AI service receives questions and receipt
images, retention periods). In a real installation (`DEMO_MODE=false`) everyone acknowledges it once. Set
`PRIVACY_CONTACT` (e.g. `Kim Privacy, privacy@your-company.com`). With a cloud AI (Gemini, Claude) questions and receipt
images leave Korea — have the company's privacy officer confirm the notice/consent, or use the on-premise model (§7).

### Security settings worth knowing

`SECRET_KEY` signs sign-in tokens and receipt links (setup-ubuntu.sh writes a random one; a missing or example key is replaced
by a random key kept in the data volume). Sessions last `TOKEN_HOURS` (12); receipt links `FILE_URL_HOURS` (12). Sign-in
throttling: `LOGIN_MAX_FAILS_ACCOUNT` (8 per account and address), `LOGIN_MAX_FAILS_ACCOUNT_TOTAL` (40), `LOGIN_MAX_FAILS_IP`
(30 per public address) within `LOGIN_WINDOW_MIN` (15). **Security & operations** shows what is in force and the failed sign-ins.

Since v1.6:

* **Session cookie.** The browser keeps the session in an `HttpOnly`, `SameSite=Strict` cookie (`Secure` over HTTPS), so a
  script injected into a page cannot read it. Changes made with that cookie must carry the app's `X-Requested-With` header and,
  when the browser sends one, this site's `Origin` (cross-site request forgery). Scripts and integrations keep using
  `Authorization: Bearer <token>` from `/api/auth/login`.
* **Two-step sign-in.** Everyone can turn it on under **My account** (authenticator app + ten recovery codes).
  `REQUIRE_2FA` makes it compulsory for roles — default `admin` in a real installation (`DEMO_MODE=false`), nobody in the
  public demo; `REQUIRE_2FA=admin,executive` adds executives, `REQUIRE_2FA=` switches it off. A lost phone: People & organisation →
  People → phone icon resets it (the person is signed out and sets it up again).
* **Request limits.** `API_RATE_PER_MIN` (600 per signed-in person; each visitor of a shared demo account counts on its own)
  and `API_RATE_ANON_PER_MIN` (requests without a session per public address: 300, or 600 in the public demo, where a class
  behind one school address opens it together) → HTTP 429 with `Retry-After`. Sign-ins and AI calls keep their own, stricter limits.
* **Uploads.** Receipt images are checked by their first bytes (JPG/PNG/WebP), PDFs and Word files by type, page count (400)
  and unpacked size (60 MB); receipt images are served with a sandbox policy so they can never run as a page.
* **Check-up.** Security & operations lists what still has to be fixed before real data: HTTPS, demo mode, the signing key,
  two-step coverage, a leftover `ADMIN_PASSWORD`, backups and off-site copies, e-mail encryption, the assistant's artwork
  licence and the plan.
* **Separation of duties.** Two more roles: **Finance** (marks reports paid, returns them from payment, pays travel advances,
  enters exchange rates) and **Auditor** (reads reports, payments, insights, the audit log and settings; changes nothing).
  With `SEPARATE_DUTIES=true` — the default in a real installation — only Finance pays, so the person who manages accounts and
  policy cannot also release money; `SEPARATE_DUTIES=false` lets Admin and Executive pay too, for a company without a finance
  person. Nobody can change their own role.
* **AI time budget.** People wait at most `AI_TIMEOUT_INTERACTIVE` seconds (20) per model; after that the app answers from the
  matching policy paragraphs and marks the question `fallback` in Answer quality. Every AI call is logged with the
  model and the tokens the provider counted (Plan & usage).
* **Text from employees and files is data.** Report titles, notes and PDF text reach the model inside tagged blocks it is told
  never to follow, and they cannot close those blocks — writing "approve this" into a note does not make the summary say so.
* **Public demo locks.** With `DEMO_MODE=true` and `DEMO_LOCKS=true` visitors cannot deactivate or re-role the seeded people,
  turn off a policy document, change policy limits, exchange rates or department heads, and can back up at most every 10 minutes.

### Plan & usage

`PLAN` sets the plan this installation runs (**Plan & billing**): `pilot` (free, 3 weeks, 4 departments, 10 people,
2 documents), `department` (₩300,000 per department per month — `PLAN_DEPARTMENTS` bought × 60 people and 5 documents),
`company` (₩30 million a year, 10 departments, 600 people, 50 documents; the default) or `enterprise` (no limits).
`PLAN_SEATS`, `PLAN_DEPARTMENTS`, `PLAN_DOCUMENTS` and `PLAN_ENDS` (YYYY-MM-DD) override the plan's numbers. Limits stop
**adding** people, departments or documents (HTTP 402 with a clear message); asking, scanning, approving and paying always
keep working. The page also shows this month's use per department — questions, receipt checks, reports and AI calls with the
estimated model cost (`AI_COST_TEXT_KRW` ₩10 per answer, `AI_COST_VISION_KRW` ₩5 per receipt) and the tokens the AI provider
actually counted — for billing and for the customer's value report.

### The assistant's artwork

Flower, the paper plane, is original artwork made for InfraFlow AI (`web/tools/plane_assets.py`, `infraflow/pet/LICENSE.md`)
and can be shipped to paying customers; it is the default (`ASSISTANT_CHARACTER=flower`). A company that prefers no
character sets `ASSISTANT_CHARACTER=simple`: a plain assistant button with the same chat and tasks, and the server stops
serving the animations. The assistant's notes follow the same split: the product manual (`pet_brief.md`) everywhere, the
course and demo accounts (`pet_demo.md`) only with `DEMO_MODE=true`, the character (`pet_character.md`) only with `flower`.

### Hardening the server itself

`deploy/harden-ubuntu.sh` closes everything except SSH, 80 and 443 (ufw), bans repeated SSH password guessing (fail2ban),
installs security updates automatically (unattended-upgrades) and caps Docker's log files. It only **shows** what it would do;
run it again with `--apply` to change the server:

```bash
sudo bash /opt/infraflow/app/deploy/harden-ubuntu.sh            # dry run: prints the plan, changes nothing
sudo bash /opt/infraflow/app/deploy/harden-ubuntu.sh --apply    # applies it
```

It keeps the SSH port the server really uses, and it never restarts Docker (the log limit applies after the next restart or
reboot). Keep the cloud security group in step: SSH, 80 and 443 only. Other websites on this server behind Caddy (§6 D) need no
extra ports.

## 6. HTTPS

Set `HTTPS_MODE` in `.env` and run `sudo bash deploy/update.sh` — it starts the right services and stops the ones that would
block ports 80/443. With HTTPS, **Caddy** listens on 80 and 443 in every mode and forwards to **one** app container (published only
on `127.0.0.1:8080`, set by `update.sh`): plain HTTP is redirected to HTTPS, HSTS is sent, and there is a single copy of the app
(the older setup ran a second app container on port 443 whose caches could drift from the first; `update.sh` removes it). **Security & operations → HTTPS certificate** shows the issuer, the address it covers, the expiry date, whether browsers
trust it and whether it renews by itself.

| `HTTPS_MODE` | Certificate | Renewal | Needs |
| --- | --- | --- | --- |
| `ip-cert` (default when `certs/fullchain.crt` exists) | your own certificate for the IP, e.g. ZeroSSL | **by hand** every 90 days | files in `./certs`; `PUBLIC_IP` is read from the certificate if not set |
| `auto-ip` | Let's Encrypt certificate for the IP address (generally available since Jan 2026) | **automatic** — 6-day certificates, Caddy renews them | `PUBLIC_IP`, ports 80 + 443 open |
| `domain` (**recommended once you have a domain**) | Let's Encrypt / ZeroSSL for the domain (and `www.`) | automatic (Caddy) | `DOMAIN`, an A record; ports 80 + 443 open |

Phone cameras work over plain HTTP too, because receipts are picked with the normal file picker.

### A. Your own IP certificate (`ip-cert`, e.g. ZeroSSL)

1. Choose **file upload / HTTP** validation. Put the downloaded file on the server:
   `sudo mkdir -p /opt/infraflow/app/well-known/pki-validation` and save it there under its exact name
   (it is then served at `http://<ip>/.well-known/pki-validation/<name>.txt`), then let the CA verify.
2. When the certificate is issued, put the files in `/opt/infraflow/app/certs/`:
   `cat certificate.crt ca_bundle.crt > fullchain.crt` and `private.key`, then `sudo chmod 644 certs/*`.
3. Open port **443** in the security group and run `sudo bash deploy/update.sh`.
   `https://<ip>` now works; `http://<ip>` redirects to it, except the renewal files under `/.well-known/`, which stay on HTTP.
4. Renew before the date shown in Security & operations: repeat steps 1–2 and run `update.sh`.

### B. Automatic IP certificate (`auto-ip`, Let's Encrypt + Caddy)

Let's Encrypt issues certificates for IP addresses only with its 6-day `shortlived` profile; Caddy requests and renews them
by itself over ports 80/443. In `.env`:

```
HTTPS_MODE=auto-ip
PUBLIC_IP=43.108.56.203
```

then `sudo bash deploy/update.sh` and `docker compose logs caddy | grep -i certificate` (about 30 seconds). Notes:
needs a recent Caddy 2 (the `caddy:2` image); Let's Encrypt allows 5 certificates for the same IP per week, so do not delete
the `app_caddy` volume; if renewal ever fails there are ~4 days left — Security & operations shows the days left. To go back, set
`HTTPS_MODE=ip-cert`, `PORT=80` and run `update.sh` again. **Switch after a presentation, not right before it.**

### C. A domain (`domain`)

1. At your DNS provider add an **A record** for the domain pointing to the server IP (e.g. `infraflow-ai.top → 43.108.56.203`);
   optionally one for `www` too. The provider's own "HTTPS / certificate" option is not needed — Caddy gets the certificate.
2. In `.env`:

   ```
   HTTPS_MODE=domain
   DOMAIN=infraflow-ai.top
   ```

   (and change `APP_URL` to `https://infraflow-ai.top` if you had set it to the IP — without it the domain is used).
3. `sudo bash deploy/update.sh`, wait ~30 seconds, open `https://infraflow-ai.top`. If it does not load:
   `docker compose logs caddy | grep -iE "certificate|error"`.

What `update.sh` sets up: Caddy gets and renews the certificate by itself; `http://` goes to `https://`;
`www.<domain>` (when its A record points here) and old links to `http(s)://<ip>` are redirected to `https://<domain>` —
the IP needs its own certificate for that, a 6-day Let's Encrypt IP certificate Caddy renews by itself; if it can't be issued
only the old IP links stop working. Security & operations → **HTTPS certificate** then checks the domain's certificate (a ZeroSSL file
left in `./certs` is ignored and can be deleted). The server is outside mainland China (Seoul), so no ICP filing is needed.

### D. Another website on the same server

One IP can serve any number of domains: Caddy looks at the domain each visitor asks for and forwards to the right app,
with its own certificate. No second server is needed.

1. Point the new domain's A record (and `www`) to the same server IP; wait until `nslookup <domain>` shows it.
2. Run the other app in Docker on the network `infraflow-sites` (InfraFlow's `docker-compose.yml` creates it) without a
   public port, then `sudo bash deploy/add-site.sh <domain> <container>:<port>` — it checks the DNS, writes
   `deploy/sites/<domain>.caddy` (not in Git, so updates keep it), checks Caddy's configuration and reloads it.
3. Ready-made for FlightPulse AI (github.com/Xicc00/Flight_AI) at `flight-ai.top`: `sudo bash deploy/flight-ai.sh` — clones it
   to `/opt/flightpulse`, asks for its Gemini key (hidden input, stored only in `/opt/flightpulse/.env`), limits it to 1 CPU,
   768 MB and 10 MB uploads, builds it, starts it and adds the site. Run it again to update FlightPulse.

The apps share the machine: keep an eye on `free -h` and `docker stats --no-stream`. `docker compose down` in InfraFlow
can't remove the shared network while another app uses it — that is only a warning.

## 7. Optional: on-premise model (data never leaves the company)

For a company pilot that must not send data to a cloud API, run the model inside the company network:

* **On the same server** (≥ 16 GB RAM; GPU recommended):
  `docker compose --profile local-ai up -d && docker compose exec ollama ollama pull qwen3-vl:8b`
  then set `OPENAI_BASE_URL=http://ollama:11434/v1` and `OPENAI_MODEL=qwen3-vl:8b` in `.env` and `docker compose up -d`.
* **On another machine** (e.g. a GPU workstation running Ollama or LM Studio): set `OPENAI_BASE_URL=http://<that-ip>:11434/v1`.

Use `qwen3-vl:4b` on machines with 8 GB RAM (slower, less accurate on receipts).

## 8. Going from demo to a real pilot

* `DEMO_MODE=false` (hides demo accounts and reset) and `SEED_DEMO=false` on a fresh database; set `ADMIN_EMAIL` / `ADMIN_PASSWORD`
  for the first admin, then add departments (with their Cost Center Code, manager and head) and people in **People & organisation**.
* Upload the company's real policy in **Knowledge base**, delete the demo policy and the demo General Affairs Guide.
  Headings become citable sections; start a heading with a tag such as `§5` or `GA-3` to keep the company's own numbering.
* Semantic search turns on by itself when `GEMINI_API_KEY` is set (`gemini-embedding-001`). For a fully on-premise setup,
  pull a multilingual embedding model (`docker compose exec ollama ollama pull bge-m3`) and set `OPENAI_EMBED_MODEL=bge-m3`.
  The **Knowledge base** page shows how many sections are indexed and has a **Build index** button.
* Keep the AI limits in `.env`. Daily database backups are on by default (Security & operations → Backups); copy the whole
  `app_infraflow-data` volume (it holds the backups and receipt images) off the server weekly. For a larger rollout,
  consider a managed MySQL (RDS) with its own point-in-time recovery — see *Database (MySQL)* in §5.
* Register corporate cards in Accounting setup → Corporate cards (§13.1); set Finance's exchange rates or `FX_AUTO=true`; set SMTP.
* People who leave: People & organisation → **Deactivate** (signed out at once). Forgotten password: **Reset password**
  shows a one-time temporary password; everyone changes their own under **My account** (key icon next to Sign out).
* Give someone the **IT admin** role (People & organisation): from then on the AI engine, single sign-on, chat apps,
  backups and scheduled jobs are theirs and no longer the Admin desk's (the Admin desk keeps people, roles and policy).
  Without an active IT admin the Admin desk keeps those settings. Finance gets its own pages (policy limits to read, and Accounting setup: exchange
  rates, cost centers, corporate cards, account mapping) and the plan.
* Set `PLAN` (and `PLAN_DEPARTMENTS` / `PLAN_ENDS`) to what the customer bought, choose the assistant (`ASSISTANT_CHARACTER=flower` or `simple`), set up
  two-step sign-in for every Admin (required by default), remove `ADMIN_PASSWORD` from `.env` after the first sign-in, and run
  `deploy/harden-ubuntu.sh --apply`. **Security & operations** then shows every check-up line as ok except the ones you chose.

## 9. v1.7 features — what to set up

Everything here is optional and off until its settings are in `.env` (all listed at the end of `.env.example`), then
`sudo bash deploy/update.sh`. **Security & operations** shows which ones are on.

### AI under the company's own cloud contract
* **Azure OpenAI**: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT` (region `koreacentral`).
* **Vertex AI**: `VERTEX_PROJECT`, `VERTEX_LOCATION=asia-northeast3` (Seoul), `VERTEX_CREDENTIALS` = a service-account key
  file with the *Vertex AI User* role (on a Google Cloud VM leave it empty: the VM's own account is used).
* **AWS Bedrock**: `BEDROCK_REGION=ap-northeast-2`, `BEDROCK_MODEL` (an inference profile of a model enabled in that
  region), `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` of an IAM user allowed `bedrock:InvokeModel`.
* Choose with `AI_PROVIDER=azure|vertex|bedrock` (or System → AI engine). The privacy notice names the provider and region.
* **Masking**: `AI_REDACT` (default on) replaces resident, card, phone, passport and account numbers before text goes to a
  cloud model. Receipt *images* cannot be masked: `AI_VISION_PROVIDER=openai` sends them only to the on-premise model.
* **Golden answers** (Answer quality → Golden answers): 11 questions with fixed expected amounts and sections, graded by
  rules and an AI judge; they run by themselves after the AI engine or a policy document changes (`GOLDEN_AUTO`).

### Single sign-on and directory sync
1. Register an app at the identity provider (Entra ID: *App registrations*; Google: *OAuth client*; Okta: *OIDC Web app*)
   with the redirect URI `https://<your address>/api/auth/sso/callback`.
2. Sign-in & chat apps → **Single sign-on**: issuer, client ID, secret, allowed e-mail domains → **Test** → save (or `OIDC_*` in `.env`).
   Creating accounts on first sign-in and *Single sign-on only* are switches there; Admins always keep a password (break-glass).
3. SCIM (optional): Sign-in & chat apps → Single sign-on → **Create a SCIM token**; in Entra ID / Okta set the tenant URL
   `https://<your address>/scim/v2` and that token. People are created, updated and deactivated by the directory.
4. Without a directory: People & organisation → **Import CSV** with the columns `email, name, role, department, position
   (member / manager / head), title, cost_center, language` (Korean or Chinese headers work too).
5. **SAML 2.0** instead of OpenID Connect (AD FS, groupware or HR suites that speak only SAML): Sign-in & chat apps → Single
   sign-on → **SAML 2.0**. Give the provider the Entity ID, the Reply URL (ACS) and the metadata address shown there; enter
   the provider's entity ID (Issuer), sign-in address and signing certificate → **Check the certificate** → save. The
   provider must sign the assertion (or the response) with SHA-256 or better and must not encrypt the assertion; sign-in
   starts from InfraFlow (IdP-initiated sign-in is refused). The NameID or an `email` attribute gives the address.

### Chat apps
Register the addresses shown in Sign-in & chat apps → **Chat apps**, then paste each app's keys there with **Connect** (stored
encrypted; secrets are never shown again). `.env` works too for a single company; what is entered in the app wins.
* **Slack**: create an app, bot scopes `chat:write commands users:read users:read.email files:read im:history app_mentions:read`;
  slash command `/infraflow` → `https://<address>/api/bots/slack/commands`; Event Subscriptions →
  `/api/bots/slack/events` (`app_mention`, `message.im`); Interactivity → `/api/bots/slack/interactive`. Then
  `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`.
* **Microsoft Teams**: an Azure Bot (single tenant) with the messaging endpoint `https://<address>/api/bots/teams/messages`
  and the Teams channel: app ID, client secret, tenant ID. Approval cards reach a person once the app is installed for them:
  upload the app to the company's Teams app catalog, put its catalog ID in Sign-in & chat apps, let the Microsoft 365 administrator
  grant the bot the Graph application permissions `TeamsAppInstallation.ReadWriteSelfForUser.All` and `User.Read.All`,
  then **Install for everyone** (otherwise each person opens a chat with the bot once).
* **KakaoWork**: a bot in the KakaoWork admin centre; `KAKAOWORK_APP_KEY`, a random `KAKAOWORK_CALLBACK_TOKEN`, and the
  Callback / Request URLs `https://<address>/api/bots/kakaowork/callback?token=<that token>` and
  `https://<address>/api/bots/kakaowork/request?token=<that token>`.
* **NAVER WORKS**: in the Developer Console create an API 2.0 app (scopes `bot` and `user.read`) with a service account
  and its private key, and a bot (API 2.0) whose Callback URL is `https://<address>/api/bots/naverworks/callback`;
  add the bot to the company. Then client ID / secret, service account, private key, bot ID and bot secret in Sign-in & chat apps.
* People are matched by e-mail. Sign-in & chat apps → **Chat apps** shows which ones are connected.

### Finance links
* **Card statements**: Payments → **Card statement** → *Import a card statement* (the card company's CSV or XLSX; Korean and
  English column names are recognised, CP949 files too). Register the cards first in Accounting setup → **Corporate cards** (last
  four digits, holder or department).
* **Business numbers**: checked by check digit always; with `NTS_API_KEY` (data.go.kr, *국세청 사업자등록정보 상태조회*) also
  with the tax office, cached 30 days.
* **ERP journal**: **Accounting setup** maps expense categories to accounts; on the Payments page the journal is
  downloaded beside the payroll files (Korean columns for Douzone / WEHAGO, SAP Business One, or generic).

### Several workers, Redis, alerts, seals
* The image starts **two workers** (`python -m infraflow.serve`, `WEB_CONCURRENCY=2`; more on a bigger server, `1` on a
  very small one); counters move into the database by themselves. A worker that dies or stops answering is replaced by
  uvicorn; one whose event loop is stuck for `WATCHDOG_LOOP_SEC` (30) or whose thread pool is full for `WATCHDOG_POOL_SEC`
  (120) ends itself — its stacks are in `docker compose logs app`, search for "is stuck" — and is replaced. Each worker is
  renewed after `WORKER_MAX_REQUESTS` (50,000) requests or above `WORKER_MAX_MEMORY_MB` (768), one at a time, while the
  other serves. With a single worker a stuck worker ends the container and Docker restarts it (a few seconds' gap).
* For more speed set
  `REDIS_URL=redis://:<REDIS_PASSWORD>@redis:6379/0`: `deploy/update.sh` then starts the bundled Redis with the app (on its
  first run it creates `REDIS_PASSWORD` in `.env` and asks you to copy it into `REDIS_URL`).
* `ALERT_WEBHOOK_URL` (Slack/Teams/Discord incoming webhook, or any JSON endpoint) is told when a health check fails or
  recovers. Uptime monitors: `GET /api/health?detail=1` with the header `X-Health-Token: <HEALTH_TOKEN>`.
* `SEAL_STYLE=local` prints approval seals in the reader's language instead of 승인 / 반려.

### Receipt files in a bucket
`FILES_STORAGE=s3` keeps receipt images and PDFs in an S3-compatible bucket instead of the data volume — needed when
several app servers run, useful to keep personal data off the server's disk. With the off-site backup bucket set up, that
is the only setting (files go under `infraflow-files/`); otherwise set `FILES_S3_*`. `FILES_ENCRYPTION_KEY` encrypts each
file before upload (keep it safe — without it the files cannot be read). Keep the bucket private. After switching, run
`docker compose exec app python -m infraflow.storage push` to copy the files already on the volume (until then they are
still served from the volume and copied when opened).

### Licence keys (private installations)
The vendor, on its own computer — never on a customer's server:
```bash
python -m infraflow.license keygen vendor.key          # once: prints the public key; keep vendor.key offline
python -m infraflow.license issue vendor.key --customer "ACME Corp" --plan company --expires 2027-12-31 [--domain acme.co.kr]
```
Ship the public key with the build (`infraflow/license_public.key`) or as `LICENSE_PUBLIC_KEY`; the customer puts the
issued key in `LICENSE_KEY`. Plan & billing then shows the licence; an expired key stops adding people,
departments and documents until a new key is set — daily work goes on.

## 9b. v1.8 features — what to set up

### Receipts by e-mail
1. Create a mailbox for receipts in the company's mail system (e.g. `receipts@company.co.kr` in Google Workspace,
   Microsoft 365 or NAVER WORKS) and allow IMAP for it. Google and Microsoft need an app password or an IMAP-enabled
   account; NAVER WORKS: Admin → Security → IMAP.
2. In `.env`: `MAIL_IMAP_HOST` (imap.gmail.com, outlook.office365.com, imap.worksmobile.com…), `MAIL_IMAP_USER`,
   `MAIL_IMAP_PASSWORD`, and `MAIL_AUTHSERV_ID` = the receiving server's name in the `Authentication-Results` header of a
   message in that mailbox (Gmail: `mx.google.com`). Run `sudo bash /opt/infraflow/app/deploy/update.sh`.
3. Sign-in & chat apps → **Receipts by e-mail** → *Check now*. Each message shows *saved* or *refused* with the reason.
   Employees see the address on the Receipts page.

Only active employees' own addresses are accepted, and only when the receiving server verified the sender
(`MAIL_REQUIRE_AUTH=true`). Messages are marked read; the mailbox is not emptied — set a retention rule there if wanted.

### Push notifications and the installable app
Nothing to set up on a server with HTTPS: people open Notifications (the bell) → *On this device* → *Turn on*, and
*Install* puts the app on the home screen (on iPhone: Share → Add to Home Screen, then turn notifications on from the
app; iOS 16.4 or later). The push services are Google, Mozilla, Apple and Microsoft; the server must reach them on port
443. Set `PUSH_CONTACT` to an address they can contact. Changing `SECRET_KEY` changes the push key: people then turn
notifications on again (or keep the old key in `VAPID_PRIVATE_KEY`).

### Budgets, request forms, personal car
* **Budgets** (Finance): the Budgets page lists every department's and project's cost center; type the year's budget.
* **Request forms** (Admin desk → Forms): five forms are there from the start; change their fields and approval route,
  switch off the ones the company does not use, add its own (parking permit, laptop loan…).
* **Personal car** (§7.3): Policy limits → *Personal car — fuel per km*: Finance updates it on the 1st of each month from
  Opinet. People who receive the car allowance (자가운전보조금) are marked in People & organisation (car icon).

## 10. Several companies on one server (SaaS)

One installation serves many companies, each at `https://<company>.<BASE_DOMAIN>` with **its own database and folders**.
`https://<BASE_DOMAIN>` is the sign-up site. Do not switch an existing single-company installation with data to this mode:
its data stays in the old database; start on a fresh server (or migrate a company with a backup restore into its database).

1. **DNS**: an A record for `BASE_DOMAIN` and a wildcard A record `*.BASE_DOMAIN`, both to this server.
2. **`.env`**:
   ```
   TENANCY=multi
   BASE_DOMAIN=infraflow-ai.top
   HTTPS_MODE=multi
   PLATFORM_TOKEN=<openssl rand -hex 24>
   SIGNUP_OPEN=true            # or false + SIGNUP_CODE=… for invited companies only
   DEMO_MODE=false
   SEED_DEMO=false
   ```
3. `sudo bash deploy/update.sh` — it starts Caddy with `deploy/Caddyfile.multi` (a certificate for each company address on
   its first visit, only for registered companies) and lets the app's MySQL account create the per-company databases
   (`infraflow_control`, `infraflow_t_<company>`).
4. **Payments** (optional — without them the operator invoices and sets the paid period by hand):
   * **Toss Payments** (Korean cards): a 자동결제 (billing) contract, then `TOSS_CLIENT_KEY` / `TOSS_SECRET_KEY` from the
     developer centre. The card is registered in Toss's own window; this server keeps only the billing key (encrypted) and
     charges each month (price + VAT) from `BILLING_HOUR`.
   * **Stripe**: two prices (per department and month; Company Package), `STRIPE_SECRET_KEY`, `STRIPE_PRICE_DEPARTMENT`,
     `STRIPE_PRICE_COMPANY`, and a webhook endpoint `https://<BASE_DOMAIN>/api/billing/stripe/webhook` (events
     `checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`, `customer.subscription.deleted`) whose
     signing secret goes in `STRIPE_WEBHOOK_SECRET`.
   * Unpaid: everything works for `BILLING_GRACE_DAYS` with a banner, then the company is paused — people can still sign
     in, an admin can pay and download backups; nothing is deleted.
5. **Operator API** (on the main domain, with the platform token):
   ```bash
   T="Authorization: Bearer $PLATFORM_TOKEN"
   curl -H "$T" "https://infraflow-ai.top/api/platform/tenants?usage=1"                     # every company, plan, state, usage
   curl -H "$T" -X POST https://infraflow-ai.top/api/platform/tenants -H 'Content-Type: application/json' \
        -d '{"slug":"acme","name":"ACME Corp","admin_email":"it@acme.co.kr","password":"<temporary>","plan":"company","status":"active","paid_until":"2027-12-31"}'
   curl -H "$T" -X PATCH https://infraflow-ai.top/api/platform/tenants/acme -H 'Content-Type: application/json' \
        -d '{"paid_until":"2028-12-31"}'                                                    # an invoice was paid
   ```
   `status` can be `trial`, `active`, `past_due`, `suspended` or `cancelled` (data kept).
6. Each company's admin connects its own SSO (Sign-in & chat apps → Single sign-on) and chat apps (Sign-in & chat apps → Chat apps); the
   server's `.env` values for these are not used in this mode. With several app servers, set `FILES_STORAGE=s3` and
   `REDIS_URL` (or `SHARED_STATE=db`).
