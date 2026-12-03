# Deploying InfraFlow AI on a cloud server (Alibaba Cloud ECS example)

Works the same on any Ubuntu server (AWS Lightsail, Naver Cloud, a company VM). Time needed: about 20 minutes.

## 1. Buy the server — choices that matter

| Setting | Choose | Why |
| --- | --- | --- |
| **Region** | **Singapore**, **Japan (Tokyo)** or **Korea (Seoul)** if listed. **Not** mainland China, **not** Hong Kong | The Gemini API and Google AI Studio do not serve mainland China or Hong Kong ("User location is not supported"); Docker Hub is hard to reach from the mainland; public websites in mainland regions need ICP filing (备案). |
| **Image** | System image → **Ubuntu 24.04 64-bit** (22.04 also fine) | The install script targets Ubuntu. The "Docker" app image also works; panel images (宝塔, 1Panel) are not needed. |
| **Size** | **2 vCPU, 4 GB RAM, 40 GB disk** | Enough for the app; the AI runs at Google/Anthropic. A local model on the server needs ≥ 16 GB RAM or a GPU (see §6). |
| **Network** | Public IPv4, pay-by-traffic, 3–5 Mbps | A class demo uses very little traffic. |
| **Security group** | Open **22** (SSH), **80** (HTTP), **443** (HTTPS) | Nothing else needs to be open. |
| **Login** | Key pair, or a strong password you keep to yourself | Never share the password or the `.env` file. |

## 2. Connect

Alibaba console → your instance → **Remote connection (Workbench)**, or from your computer: `ssh root@<public-ip>`.

## 3. Install (one command)

```bash
curl -fsSL https://raw.githubusercontent.com/Xicc00/InfraFlow-AI/main/app/deploy/setup-ubuntu.sh | sudo bash
```

It installs Docker, clones the repository to `/opt/infraflow`, creates `/opt/infraflow/app/.env` with a random secret, builds
and starts the app. Open `http://<public-ip>` — the login page with the demo accounts should appear (AI is *offline* until §4).

## 4. Add the AI key

1. Get a Gemini key at <https://aistudio.google.com/apikey> (free tier is enough for a demo) — or an Anthropic key.
2. On the server:

```bash
nano /opt/infraflow/app/.env      # set GEMINI_API_KEY=...   (Ctrl+O, Enter, Ctrl+X to save)
cd /opt/infraflow/app && docker compose up -d
```

   The default model is `gemini-4-hydrogen` with a low thinking level (fast answers). To change it later, edit
   `GEMINI_MODEL` / `GEMINI_THINKING` in `.env` and run the same `docker compose up -d --force-recreate`.
3. Sign in as **Admin desk** → **Settings** → **AI engine** → **Test**. "Answered in … ms" means it works.
   If you see *region* errors, the server is in an unsupported region — create it in Singapore/Tokyo/Seoul.

## 5. Everyday commands

```bash
cd /opt/infraflow/app
docker compose logs -f app                       # see what the server is doing
docker compose restart app                       # restart
sudo bash /opt/infraflow/app/deploy/update.sh   # update to the newest version (also restarts the HTTPS service)
docker run --rm -v app_infraflow-data:/data -v "$PWD":/b alpine tar czf /b/backup.tgz /data   # backup database + receipts
```

Reset the demo data before a presentation: sign in as Admin desk → Settings → **Reset demo data**.

## 6. Optional: HTTPS with a domain

Point a domain (A record) to the server IP, then in `.env` set `DOMAIN=infraflow.example.com` and `PORT=127.0.0.1:8080`, and run
`docker compose --profile https up -d`. Caddy gets a free certificate automatically. (Phone cameras work over plain HTTP too,
because receipts are picked with the normal file picker.)

### HTTPS without a domain (certificate for the IP address, e.g. ZeroSSL)

1. Choose **file upload / HTTP** validation. Put the downloaded file on the server:
   `sudo mkdir -p /opt/infraflow/app/well-known/pki-validation` and save it there under its exact name
   (it is then served at `http://<ip>/.well-known/pki-validation/<name>.txt`), then let the CA verify.
2. When the certificate is issued, put the files in `/opt/infraflow/app/certs/`:
   `cat certificate.crt ca_bundle.crt > fullchain.crt` and `private.key`, then `sudo chmod 644 certs/*`.
3. Open port **443** in the security group and run `docker compose --profile https-ip up -d`.
   `https://<ip>` now works; `http://<ip>` keeps working (and keeps serving renewal files).

## 7. Optional: on-premise model (data never leaves the company)

For a company pilot that must not send data to a cloud API, run the model inside the company network:

* **On the same server** (≥ 16 GB RAM; GPU recommended):
  `docker compose --profile local-ai up -d && docker compose exec ollama ollama pull qwen3-vl:8b`
  then set `OPENAI_BASE_URL=http://ollama:11434/v1` and `OPENAI_MODEL=qwen3-vl:8b` in `.env` and `docker compose up -d`.
* **On another machine** (e.g. a GPU workstation running Ollama or LM Studio): set `OPENAI_BASE_URL=http://<that-ip>:11434/v1`.

Use `qwen3-vl:4b` on machines with 8 GB RAM (slower, less accurate on receipts).

## 8. Going from demo to a real pilot

* `DEMO_MODE=false` (hides demo accounts and reset) and `SEED_DEMO=false` on a fresh database; set `ADMIN_EMAIL` / `ADMIN_PASSWORD`
  for the first admin, then add departments (with their Cost Center Code, manager and head) and people in **Settings**.
* Upload the company's real policy in **Knowledge base**, delete the demo policy and the demo General Affairs Guide.
  Headings become citable sections; start a heading with a tag such as `§5` or `GA-3` to keep the company's own numbering.
* Semantic search turns on by itself when `GEMINI_API_KEY` is set (`gemini-embedding-001`). For a fully on-premise setup,
  pull a multilingual embedding model (`docker compose exec ollama ollama pull bge-m3`) and set `OPENAI_EMBED_MODEL=bge-m3`.
  The **Knowledge base** page shows how many sections are indexed and has a **Build index** button.
* Keep the AI limits in `.env`; back up the `app_infraflow-data` volume daily.
