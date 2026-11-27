# 💊 PharmAssist-Chat

**Interactive Medication Adherence & Side-Effect Coach**

![CI](https://github.com/YOUR-USERNAME/pharmassist-chat/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

PharmAssist-Chat is a conversational assistant that helps patients keep to their daily medication
schedule and understand common side effects. When a user reports a new symptom, the agent queries the
**openFDA drug-label API** to check whether it is a known adverse reaction, and it **escalates
immediately to emergency guidance** if a red-flag symptom appears.

> ⚠️ **Portfolio project, not a medical device.** It has not been clinically validated and must not be
> used to make treatment decisions. See [SAFETY.md](SAFETY.md).

---

## ✨ Highlights

| Capability | How it works |
|---|---|
| **Deterministic red-flag escalation** | A rule engine checks every message *before* the LLM is called. Ten red-flag categories (anaphylaxis, chest pain, stroke signs, overdose, self-harm and more) return a fixed, pre-written emergency template with the right number for the region (AU 000 / US 911 / UK 999). |
| **Three-layer safety design** | ① rules before the model → ② Claude system-prompt protocol that emits an `[[ESCALATE:CATEGORY]]` token, swapped for the same fixed template → ③ an output guard that strips "stop / double your dose" style advice. |
| **openFDA grounding** | Claude calls a `check_adverse_reaction` tool that fetches the official label and searches the boxed warning, warnings, precautions and adverse reactions sections, mapping lay terms ("dizzy") to label terms ("dizziness", "vertigo"). Every answer carries the label's `set_id` and source URL. |
| **Conversational memory (SQLite)** | Messages, medication schedules, dose logs, an escalation audit trail and a 24-hour openFDA cache, all in one SQLite file. |
| **Adherence coaching** | Tools to add medications, log doses taken/missed, and compute adherence over any window. |
| **Tested offline** | 70+ pytest tests with a fake Claude client and fixture openFDA data. No API keys needed for CI. |

## 🏗️ Architecture

```mermaid
flowchart LR
    U[Patient] -->|message| API[FastAPI /api/chat]
    API --> L1{Layer 1<br/>Red-flag rules}
    L1 -- red flag --> ESC[Fixed emergency template<br/>+ audit log]
    L1 -- clear --> C[Claude<br/>system-prompt guardrails]
    C <-->|tool use| T[Tools]
    T --> FDA[(openFDA<br/>drug labels)]
    T --> DB[(SQLite<br/>memory, meds, doses)]
    C --> L2{Layer 2<br/>ESCALATE token?}
    L2 -- yes --> ESC
    L2 -- no --> L3[Layer 3<br/>Output guard]
    L3 --> R[Reply + sources]
    ESC --> R
```

More detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 🧰 Tech stack

- **FastAPI** – REST API and a lightweight chat UI (vanilla HTML/JS)
- **Anthropic Claude** – tool use and system-prompt guardrails (`anthropic` Python SDK)
- **openFDA** – `https://api.fda.gov/drug/label.json`
- **SQLite** – conversational memory, schedules, dose logs, escalations, API cache
- **Pydantic v2**, **pytest**, **GitHub Actions**, **Docker**

## 🚀 Quick start

```bash
git clone https://github.com/YOUR-USERNAME/pharmassist-chat.git
cd pharmassist-chat
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # then add your ANTHROPIC_API_KEY
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** for the chat UI, or **http://127.0.0.1:8000/docs** for the interactive API docs.

> No API key? The app still starts in **demo mode**: the red-flag safety layer, medication schedule,
> dose logging, adherence and openFDA endpoints all work; only free-text chat is disabled.

Terminal version: `python scripts/demo_cli.py`

Docker:

```bash
docker build -t pharmassist-chat .
docker run -p 8000:8000 --env-file .env pharmassist-chat
```

## 💬 Example conversations

**Side-effect check (grounded in openFDA)**
> **You:** I've been feeling dizzy since I started lisinopril.
> **PharmAssist:** *(calls `check_adverse_reaction`)* Dizziness is listed in the FDA drug label (openFDA) for lisinopril as one of the more common adverse reactions… If this gets worse or you're worried, contact your pharmacist or doctor.
> *Source: FDA label for lisinopril*

**Red-flag escalation (no LLM involved)**
> **You:** My lips are swelling and it's hard to breathe.
> **PharmAssist:** 🚨 **Possible severe allergic reaction (anaphylaxis). This may be a medical emergency.** … **Call 000 now** …

**Adherence**
> **You:** Add metformin 500 mg at 08:00 and 20:00 with food. … I took my morning dose.
> **PharmAssist:** *(calls `add_medication`, `log_dose`)* Saved and logged. You're at 50% for today, with your 20:00 dose still to go.

## 📡 API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Status and whether the LLM is enabled |
| `POST` | `/api/sessions` | Create a session `{ "locale": "AU" \| "US" \| "UK" }` |
| `POST` | `/api/chat` | `{ "session_id", "message" }` → reply, escalation, tool calls, sources |
| `GET` | `/api/sessions/{id}/history` | Conversation history |
| `GET/POST` | `/api/sessions/{id}/medications` | List / add or update medications |
| `DELETE` | `/api/sessions/{id}/medications/{name}` | Deactivate a medication |
| `POST` | `/api/sessions/{id}/doses` | Log `taken` / `missed` / `skipped` |
| `GET` | `/api/sessions/{id}/adherence?days=7` | Adherence summary |
| `GET` | `/api/sessions/{id}/escalations` | Escalation audit trail |
| `GET` | `/api/drug-label/{drug}/adverse-reactions?symptom=` | Direct openFDA check |
| `POST` | `/api/triage` | Run only the deterministic red-flag layer |

```bash
curl -X POST localhost:8000/api/chat -H "Content-Type: application/json" \
     -d '{"message": "I have chest pain after my new tablet"}'
```

## 🧪 Testing

```bash
pytest -v
```

The suite runs fully offline: openFDA responses come from `tests/fixtures/`, and Claude is replaced by a
scripted fake client. It covers 25 red-flag phrasings, 10 routine messages that must **not** escalate
(including negations such as "no chest pain"), the tool-use loop, escalation-token handling, the output
guard, SQLite memory and every API endpoint.

## 📁 Project structure

```
pharmassist-chat/
├── app/
│   ├── main.py              # FastAPI app factory and routes
│   ├── config.py            # Settings and regional emergency contacts
│   ├── schemas.py           # Pydantic request/response models
│   ├── safety/
│   │   ├── red_flags.py     # Layer 1: deterministic rules + fixed templates
│   │   ├── prompts.py       # Layer 2: system prompt + escalation token
│   │   └── output_guard.py  # Layer 3: post-generation guard
│   ├── services/
│   │   ├── agent.py         # Orchestration and Claude tool-use loop
│   │   ├── tools.py         # Tool schemas and implementations
│   │   ├── openfda.py       # openFDA client, symptom matching, caching
│   │   ├── memory.py        # SQLite persistence
│   │   └── llm.py           # Anthropic client factory
│   └── static/index.html    # Chat UI
├── tests/                   # Offline pytest suite + fixtures
├── scripts/demo_cli.py      # Terminal chat
├── docs/ARCHITECTURE.md
├── SAFETY.md
├── Dockerfile
└── .github/workflows/ci.yml
```

## 🛡️ Design decisions

- **Rules before the model.** Emergency detection must not depend on a probabilistic system, so it runs
  first, in plain Python, and is unit-tested.
- **The model never writes emergency advice.** Even when Claude spots a red flag, it only emits a token;
  the wording comes from the same reviewed template.
- **Conservative by default.** A false alarm is cheaper than a missed emergency; negation handling keeps
  routine messages ("no chest pain, just a cough") from escalating.
- **Server-side session scoping.** Tools never accept a patient or session id from the model.
- **Tool output treated as data.** Label text is passed back as reference material, and the prompt tells
  Claude to ignore instructions inside it.

## 🗺️ Possible extensions

- Scheduled reminders (APScheduler + SMS/push)
- RxNorm normalisation for brand/generic mapping and interaction checks
- Clinician dashboard for the escalation audit trail
- Evaluation harness measuring red-flag recall on a larger labelled set

## 👤 Author

**Ahmad Jamal El-Youssef**, Independent Researcher
Built to demonstrate high-safety conversational agents that combine external medical APIs with strict
clinical boundary enforcement.

## 📄 License

MIT. See [LICENSE](LICENSE). Drug label data is provided by [openFDA](https://open.fda.gov/) and is not
validated for clinical use.
