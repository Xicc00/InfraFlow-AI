# InfraFlow AI — full application

The static demo at the root of this repository shows the idea; **this folder is the working product**: a multi-user web
application with sign-in, four roles, a database, an approval workflow and an Admin desk that turns answered questions into
knowledge. It runs on a laptop, on a company server (on-premise, with a local model) or on any cloud server with Docker.

> All companies, people, receipts and pilot numbers in the demo data are fictional. Do not enter real personal or financial data.

## What each role can do

| Role (demo login) | Main screens | What happens |
| --- | --- | --- |
| **Employee** — Kim Minji | Home · Ask AI · Receipts · Reports · My requests | Asks policy questions and gets answers **with the policy section** and highlighted source text. Snaps a receipt → the AI reads it (OCR) → **rule checks** (hotel cap §5, taxi hours §7.2, client entertainment §8, receipts §9, duplicates) → adds it to a report. The report works out the **per diem** (§6), the **approval chain** (§3) and the **payment date** (§12). |
| **Manager** — Choi Jiwoo | Approvals | Every report arrives pre-checked with an **AI recommendation (Approve / Review / Return)** and the reasons. One click to approve all clean reports; comment required to return or reject; 👍/👎 on the recommendation. Over 1M KRW → Department Head, over 5M → Finance Director, automatically. |
| **Admin desk** — Lim Soyeon | Tickets · Knowledge base · Answer quality | Questions the AI could not answer arrive as tickets with the AI's attempt. **Draft with AI**, send, and tick **Publish to the FAQ** — the next employee gets the answer instantly. Upload policies (.md .txt .pdf .docx), test retrieval, spot-check answers (accuracy KPI). |
| **Executive** — Yoon Hana | Insights · Approvals · Settings | Go/No-go against the pilot targets, CSAT and accuracy, admin time freed, **department × policy-section heatmap** (where to sell first), knowledge gaps, receipt issues, approval speed and AI agreement, and a **staffing calculator** (FTE freed). |

![Receipt check](../assets/screenshots/app-receipts.png)

Password for every demo account: `demo1234` (change `DEMO_PASSWORD`, or set `DEMO_MODE=false` for a real pilot).

### Ideas taken from real products

| Product | Idea used here |
| --- | --- |
| Ramp, SAP Concur | AI pre-check + recommendation for approvers; bulk-approve clean reports; per diem and approval chain worked out |
| Expensify (SmartScan) | Receipt OCR from a phone photo; receipt inbox; auto-match a receipt to the report whose trip dates contain it; duplicate detection |
| Moveworks, Zendesk AI | If the AI can't answer → ticket to a human with the AI's attempt; the human's answer is published back to the knowledge base |
| Allganize, Glean | Answers only from company documents, with citations and highlighted source passages; document upload; retrieval test |
| Korean expense tools (Bizplay, Spendit) | Mobile-first receipt flow and KRW-first amounts for Korean companies; here also the cross-department glossary ("budget code" = Cost Center Code) |

## How the AI is used — and where it is not

* **AI reads and explains**: answers in English/Korean/Chinese from retrieved policy sections only; reads receipt images into
  structured fields; writes the approver summary, ticket drafts and the insights narrative.
* **Rules decide money**: caps, time windows, deadlines, required fields and the approval chain are deterministic code
  (`infraflow/rules.py`) and every flag cites its policy section. The model cannot change a recommendation.
* **Humans stay in charge**: employees correct OCR fields, approvers decide, admins answer gaps and spot-check accuracy.
* **Four engines, one switch** (Settings): Gemini or Claude (cloud), any OpenAI-compatible **local model** such as
  Ollama/LM Studio (on-premise: data never leaves the company), or **Offline** (rules + quoted policy text — the app still works).
  API keys live only in the server's `.env`; the browser never sees them. Per-user and daily AI limits protect the key.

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

## Tests

```bash
cd app
python tests/smoke_test.py     # starts the real server on a temp database and walks through all four roles
python tests/ai_mock_test.py   # every AI code path against a fake OpenAI-compatible model server
```

The smoke test also checks that the seeded pilot reproduces the numbers in the deck: repeat questions −55%, CSAT 84%
(weekly 71 → 83 → 93%), accuracy 92%, 3.1 admin hours freed in week 3, 7 of 8 weekly active users.

## Architecture

```
Browser (React, built to infraflow/static)  ──JSON/HTTPS──▶  Starlette API (infraflow/main.py)
                                                              ├─ kb.py        documents → sections → retrieval (+ glossary)
                                                              ├─ ai.py        Claude | Gemini | OpenAI-compatible (Ollama) | offline
                                                              ├─ rules.py     policy rules, per diem, approval chain, payment date
                                                              ├─ services.py  expenses, reports, approval routing
                                                              ├─ analytics.py KPIs, heatmap, go/no-go
                                                              └─ SQLite (DATA_DIR/infraflow.db) + receipt images (DATA_DIR/uploads)
```

```
app/
├─ infraflow/            Python package (API, rules, AI layer, seed data, built web app in static/)
├─ web/                  React source (src/), build script → ../infraflow/static
├─ tests/                smoke_test.py, ai_mock_test.py
├─ deploy/               setup-ubuntu.sh, Caddyfile (HTTPS)
├─ Dockerfile, docker-compose.yml, .env.example, requirements.txt
└─ docs/DEPLOY.md
```

Rebuild the web app after changing `web/src` (Node 18+): `cd web && npm install && npm run build`.

## Limits of this version (honest list)

* Pilot numbers are **simulated**; real validation needs a real 3-week pilot.
* Retrieval is keyword + glossary based (transparent, no vector DB). Very large document sets would need embeddings.
* Sign-in is email + password; a company rollout would use SSO (Google Workspace / Microsoft Entra) and HR-synced org charts.
* No ERP/payroll integration yet: "paid on the 25th" is computed from §12, not posted to a payroll system.
* Overdue approvals are flagged (§3.1) but not yet auto-escalated by e-mail/messenger.
