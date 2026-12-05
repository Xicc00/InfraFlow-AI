# InfraFlow AI — the AI admin desk for every department

**Ask, snap and check — grounded in your own company rules.**

InfraFlow AI is an AI business model and working MVP built for the final-term assignment *"Building Your Own AI Business Model"*. It helps employees, Admin/Finance staff and department heads with everyday administrative work, starting with one high-frequency document: the business travel & expense policy.

- **Author:** OUYUANHUA
- **Status:** working MVP prototype; the simulated pilot data is sample data
- **Live demo:** <https://infraflow-ai.top> (fictional demo data — do not enter real personal or financial data)
- **Previous name:** AdminFlow AI

> **New — the full application ([`app/`](app/README.md)).** Beyond the one-page demo, InfraFlow AI is now a working multi-user product:
> sign-in with four roles (employee, manager, Admin desk, executive), receipt OCR into expense reports with per diem and approval chain,
> approvals with an AI recommendation, Admin-desk tickets that become FAQ answers, document upload, and live KPIs for executives.
> Answer quality is a closed loop (review → reason → FAQ fix → automatic regression check after every knowledge-base change, plus an
> OCR benchmark), with server-side sign-out, sign-in throttling, a MySQL 8.4 database (older SQLite data moves in by itself), versioned migrations and daily backups. The workflow runs to
> payroll: exchange rates by date, corporate-card and travel-advance rules, delegates and automatic escalation, a Finance payment step
> with payroll/accounting exports, e-mail notifications and a personal-information notice with retention clean-up.
> A little assistant, Flower, lives in the corner of every page: chat about the project, the policy or anything else, see your
> tasks and each trip's progress, and get a suggested next step when you have been idle (animations from
> [dsh-pet](https://github.com/PC2005-cloud/dsh-pet), CC BY-NC-SA 4.0 — non-commercial).
> It runs on a laptop, on any Docker server, or fully on-premise with a local model. Deploy guide: [app/docs/DEPLOY.md](app/docs/DEPLOY.md).
>
> ![Approvals with AI recommendations](assets/screenshots/app-approvals.png)

![Ask the policy](assets/screenshots/ask.png)

## The problem

Why it matters: interaction workers spend ≈19% of working hours tracking down information (McKinsey Global Institute, 2012, based on IDC estimates), and 19% of expense reports contain errors or missing information, taking ≈18 minutes and ≈$52 to correct each (GBTA Foundation, 2015).

| Problem | What happens today |
| --- | --- |
| Different words | Finance says "cost center code", Marketing says "budget code", IT says "project code" — forms bounce back. |
| Same questions every week | Rulebooks are long, so employees ask the Admin team the same questions again and again. |
| Avoidable rejections | Receipts are rejected for small reasons: no receipt, over a hotel cap, no attendee list. |
| Resistance to change | Large process reforms meet quiet resistance from middle management. |

## The MVP (open `index.html`)

| Tab | Phase | What it does |
| --- | --- | --- |
| ① Ask | MVP core | RAG Q&A: retrieves the relevant policy sections (with a cross-department glossary), answers only from them, cites the section, and says "not found" instead of guessing. Korean, English and Chinese. Satisfaction rating on every answer. |
| ② Receipt Snap | MVP | Upload a receipt photo → vision OCR reads merchant, date, time, amount, category → only the 2–4 rules that matter (hotel cap, late-night taxi, client-entertainment limits, pre-approval) → pass / warn / fix. Replaces a 12-field form. |
| ③ Track | Phase 2 concept | Approval stage, owner and overdue flags; "Explain my status". Needs the company's approval system in production. |
| ④ Executive KPIs | — | Proof chain for a go / no-go decision: repeat questions vs. baseline, satisfaction (CSAT), answer accuracy, weekly active users, hours freed, and a staffing-impact calculator (FTE). |
| ⑤ Department Insights | — | Department × policy-topic heatmap, department workload, policy gaps, top receipt issues, accuracy spot-check queue, and AI-generated recommendations. |

![Receipt Snap](assets/screenshots/receipt-snap.png)

## How AI is used

| Technology | Role |
| --- | --- |
| Large language model (LLM) | Understands plain-language questions in three languages; writes short, cited answers; summarizes pilot data into recommendations |
| Retrieval-augmented generation (RAG) | Splits the policy into sections, retrieves the best matches (with glossary expansion), and grounds every answer in them |
| Vision OCR (multimodal LLM) | Reads receipt photos into structured JSON |
| Rule engine (code, not AI) | Caps, time windows, attendee lists and deadlines — the same result every time |
| Learning loop | Ratings, unanswered questions and weekly spot-checks show where the policy or the answers must improve |

The design follows the three layers in *Agentic Reasoning for Large Language Models* (Wei et al., 2026, arXiv:2601.12538): foundational (search, tool use, planning), self-evolving (feedback and memory), and — in Phase 3 — collective multi-agent roles.

## Run it

### Option A — inside Claude (no setup)
The page detects Claude automatically and uses it for answers and receipt OCR.

### Option B — fully local, no cloud (recommended for privacy)
1. Install [Ollama](https://ollama.com) and pull a vision model: `ollama pull qwen3-vl:8b` (or `qwen3-vl:4b` on smaller machines).
2. Open `index.html` directly from disk.
3. Click **⚙ AI settings** → **Local model** → **Test connection** → **Save**.

Questions, receipt photos and answers stay on your computer. The same setup works on a company server (on-premise). Full guide: [`docs/LOCAL_DEPLOYMENT.md`](docs/LOCAL_DEPLOYMENT.md).

### Option B2 — standalone with Google Gemini (cloud)
1. Open `index.html`, or publish this repository with **GitHub Pages** (Settings → Pages → deploy from the `main` branch, root folder).
2. Click **⚙ AI settings** → **Cloud — Google Gemini**, paste a Gemini API key from Google AI Studio, and keep the default model or type another Gemini model name.
3. The key is stored only in your browser (`localStorage`). Never commit a key to the repository.

Without any AI configured, the page still works in "rules only" mode: sample receipts use pre-read values, and the rule checks, dashboards and insights work.

### Option C — rebuild it in Google AI Studio
Paste [`docs/InfraFlow_AI_Build_Spec_v3.md`](docs/InfraFlow_AI_Build_Spec_v3.md) into **Google AI Studio → Build**. The spec contains the layout, prompts, JSON schemas, rule table, simulated data, acceptance tests and the full knowledge base.

## Business model

B2B subscription, **priced per department; the company pays** (all prices are hypotheses to test).

| Plan | Price | Scope |
| --- | --- | --- |
| Pilot | Free | 3 weeks · 1 department · 1 policy document · KPI report |
| Department Plan | ₩300,000 per department per month (billed annually) | up to 60 employees, 5 documents |
| Company Package | ₩30 million per year | up to 10 departments, single sign-on, cross-department dashboard |

Value logic for one department (assumptions): 50 employees × 1 repeat question per week × 8 min ≈ 29 h of Admin time per month; the AI takes about 55% off Admin ≈ 16 h ≈ ₩560,000 at ₩35,000 per hour — about 1.9× the price.

**Market and unit economics (estimates):** ≈3,900 companies in Korea have 300+ regular employees, with 3.09 million employees ≈ ₩220 billion per year at ≈ ₩6,000 per employee per month; year-3 goal 40 companies ≈ ₩1.2 billion per year. AI cost ≈ ₩10 per answer and ≈ ₩5 per receipt ≈ ₩3,000 per department per month — about 1% of the price.

See [`docs/InfraFlow_AI_Business_Model_Canvas.pdf`](docs/InfraFlow_AI_Business_Model_Canvas.pdf) and [`docs/InfraFlow_AI_Lean_Canvas_v3.pdf`](docs/InfraFlow_AI_Lean_Canvas_v3.pdf).

## Pilot plan and success criteria

| Week | Activity |
| --- | --- |
| 0 | Baseline: Admin counts repeat questions by hand |
| 1–2 | Ask goes live for 8 users in 4 departments |
| 3 | Receipt Snap added |
| 4 | Executive review → go / no-go |

**Go if:** repeat questions to Admin −40% or better (stretch −60%) · satisfaction ≥ 80% · answer accuracy ≥ 90% (spot-check) · at least 6 of 8 users active each week.

![Executive KPIs](assets/screenshots/executive-kpis.png)

## Repository

```
app/                                      full application: API, web app, Docker, tests (see app/README.md)
index.html                                the one-page MVP demo (single self-contained page)
docs/LOCAL_DEPLOYMENT.md                  run the AI fully on-premise (Ollama / LM Studio)
knowledge-base/travel_expense_policy.md   policy v1.0 used by the one-page demo (the full app uses v2.0 + the General Affairs Guide in app/infraflow/seed/)
docs/InfraFlow_AI_Build_Spec_v3.md        build specification for Google AI Studio
docs/InfraFlow_AI_Business_Model_Canvas.* one-page Business Model Canvas
docs/InfraFlow_AI_Lean_Canvas_v3.*        one-page Lean Canvas
docs/InfraFlow_AI_Final_Presentation.pptx final presentation in the course's seven elements, with speaker notes and the video embedded
docs/InfraFlow_AI_Showcase.mp4            59-second showcase video of the live product (AI agent BM showcase)
assets/receipts/                          fictional sample receipts
assets/screenshots/                       screenshots used in this README
app/infraflow/pet/                        the assistant's animations — CC BY-NC-SA 4.0 (non-commercial), see LICENSE.md there
```

## Sources

1. Wei, T., Li, T.-W., Liu, Z., et al. (2026). *Agentic Reasoning for Large Language Models*. arXiv:2601.12538.
2. McKinsey Global Institute (2012). *The social economy* — ≈19% of working hours tracking down information (based on IDC estimates).
3. GBTA Foundation & HRS (2015). *Expense Reporting: Global Practices and Pain Points*.
4. Ministry of Employment and Labor, Korea (2023). Employment Type Disclosure — 3,887 companies with 300+ regular employees.
5. Statistics Korea / KOSIS (2024). 3.087 million employees at companies with 300+ workers (2023).
6. Ministry of Data and Statistics & Korea Employment Information Service. 1,109,000 employed foreign residents (May 2025).
7. Google Cloud (2026). Generative AI pricing — Gemini Flash standard pricing from January 1, 2027.

## Disclaimer

The company, policy, people, receipts and pilot numbers are fictional sample data for a course project. Do not enter real personal or financial data.
