# Running InfraFlow AI fully on-premise (local AI, no cloud)

InfraFlow AI is a single static page (`index.html`). The only part that normally uses the cloud is the AI call. In **local mode**, the page talks to an open model running on your own computer or on a company server, so policy questions, receipt photos and answers never leave your network.

| Layer | Cloud mode | Local mode |
| --- | --- | --- |
| App (`index.html`) | GitHub Pages or any web server | Opened from disk, or any internal web server |
| AI answers (RAG) | Google Gemini API | Open model on Ollama or LM Studio |
| Receipt OCR (vision) | Google Gemini API | Vision model, e.g. `qwen3-vl` |
| Rule checks, dashboards, insights | In the browser | In the browser (unchanged) |
| Data storage | Browser `localStorage` | Browser `localStorage` (unchanged) |

## 1. One laptop (demo / pilot)

1. Install **Ollama** from <https://ollama.com>.
2. Pull a vision model (it answers questions *and* reads receipts):
   ```bash
   ollama pull qwen3-vl:8b      # needs roughly 12 GB of memory
   # smaller machines (about 8 GB):
   ollama pull qwen3-vl:4b
   ```
3. Make sure Ollama is running (the Ollama app is open, or run `ollama serve`).
4. Open `index.html` by double-clicking it.
5. Click **⚙ AI settings** → choose **Local model** → keep the server URL `http://localhost:11434/v1` and the model name → **Test connection** → **Save**.

The header chip shows **AI: Local · qwen3-vl:8b** when it works.

Opening the file directly (`file://`) or from `http://localhost` needs no extra setup, because Ollama accepts these origins by default.

## 2. Using the GitHub Pages address with a local model

If you open the app at `https://violet233333.github.io/InfraFlow-AI/` but want the AI to run on your own computer, tell Ollama to accept that address, then restart Ollama:

```bash
# macOS
launchctl setenv OLLAMA_ORIGINS "https://violet233333.github.io"
# Windows (PowerShell), then restart Ollama
setx OLLAMA_ORIGINS "https://violet233333.github.io"
# Linux / manual start
OLLAMA_ORIGINS="https://violet233333.github.io" ollama serve
```

Allow only the addresses you need; avoid `*`.

## 3. Company server (on-premise deployment)

For a real customer that cannot send data to the cloud:

1. Run Ollama (or vLLM / LM Studio server — any OpenAI-compatible server) on an internal machine with a GPU.
2. Host `index.html` on an internal web server (for example `https://infraflow.company.local`).
3. Allow that origin on the model server (`OLLAMA_ORIGINS=https://infraflow.company.local`) and put both behind the company network and single sign-on.
4. In **⚙ AI settings**, set the server URL to the internal address, for example `http://ai.company.local:11434/v1`.

This is the **private deployment** add-on in the business model (Enterprise / Company Package).

## LM Studio instead of Ollama

Start LM Studio's local server, load a vision model, and use `http://localhost:1234/v1` as the server URL with the model name LM Studio shows.

## Trade-offs

| | Cloud (Gemini / Claude) | Local (open model) |
| --- | --- | --- |
| Data privacy | Data goes to the provider under enterprise terms | Data stays on the computer or company network |
| Cost | Pay per use (≈ ₩10 per answer, estimate) | Hardware and electricity; no per-use fee |
| Quality and speed | Strongest models, fast | Good for policy Q&A and receipts; depends on hardware |
| Setup | API key only | Install Ollama and download a model (several GB) |

Tip: if a model "thinks" for a long time before answering, choose an instruct (non-reasoning) variant from the Ollama library.
