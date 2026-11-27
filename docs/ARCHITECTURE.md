# Architecture

## Request lifecycle (`POST /api/chat`)

```mermaid
sequenceDiagram
    participant P as Patient
    participant API as FastAPI
    participant R as Red-flag rules
    participant DB as SQLite
    participant C as Claude
    participant F as openFDA

    P->>API: message
    API->>DB: save user message
    API->>R: detect_red_flag(text)
    alt red flag
        R-->>API: category
        API->>DB: log escalation
        API-->>P: fixed emergency template
    else clear
        API->>DB: load last N turns
        API->>C: system prompt + history + tools
        loop up to MAX_TOOL_ROUNDS
            C-->>API: tool_use
            API->>F: label lookup (cached in SQLite)
            API->>C: tool_result
        end
        C-->>API: final text
        API->>API: ESCALATE token? → template
        API->>API: output guard
        API->>DB: save reply
        API-->>P: reply + tool calls + sources
    end
```

## Components

| Module | Responsibility |
|---|---|
| `app/main.py` | App factory (`create_app`) with dependency injection so tests can pass fakes |
| `app/services/agent.py` | Pipeline orchestration and the Claude tool-use loop |
| `app/services/tools.py` | JSON-schema tool definitions; implementations scoped to the session server-side |
| `app/services/openfda.py` | Generic → brand → substance-name search, symptom synonym expansion, sentence-level excerpting, caching, error handling |
| `app/services/memory.py` | SQLite schema and queries (thread-safe single connection) |
| `app/safety/*` | The three safety layers |

## Data model (SQLite)

```
sessions(id, locale, escalated, created_at)
messages(id, session_id, role, content, created_at)
medications(id, session_id, name, name_key, dose, times[json], instructions, active, created_at)
dose_logs(id, session_id, medication_id, status, scheduled_time, logged_at)
escalations(id, session_id, category, layer, matched_text, created_at)
fda_cache(cache_key, payload[json], fetched_at)
```

## openFDA matching

1. Query `openfda.generic_name`, then `openfda.brand_name`, then `openfda.substance_name` (`limit=1`).
2. Expand the patient's words with a synonym map (e.g. *tired* → fatigue, somnolence, asthenia).
3. Split the `boxed_warning`, `warnings_and_cautions`, `warnings`, `adverse_reactions` and `precautions`
   sections into sentences and return up to four matching excerpts, each with its section name.
4. Return the label `set_id`, effective date and source URL so the UI can cite it.

## Configuration

All settings come from environment variables (see `.env.example`): model name, token limits, tool
rounds, history length, database path, openFDA key, cache TTL and default region.
