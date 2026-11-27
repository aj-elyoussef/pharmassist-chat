# Safety Design & Limitations

PharmAssist-Chat is a **portfolio demonstration**. It is not a medical device, has not been clinically
validated, and must not be used to diagnose, treat or make medication decisions.

## Safety layers

| Layer | Where | Deterministic? | What it does |
|---|---|---|---|
| 1. Red-flag rules | `app/safety/red_flags.py` | ✅ Yes | Regex rules with clause-level negation run on every user message **before** the LLM. A match returns a fixed escalation template and the model is never called. |
| 2. Prompt protocol | `app/safety/prompts.py` | Template is ✅ | Claude is instructed to reply only with `[[ESCALATE:CATEGORY]]` when it sees a red flag. The agent swaps the token for the same fixed template, so emergency wording never comes from generated text. |
| 3. Output guard | `app/safety/output_guard.py` | ✅ Yes | Removes sentences that tell the patient to stop, skip, double, increase or decrease a dose, and appends a "talk to your prescriber" note. |

Every escalation is written to the `escalations` table with its category and the layer that caught it.

## Red-flag categories

| Category | Examples | Routed to |
|---|---|---|
| ANAPHYLAXIS | swelling of lips, tongue or throat; hives with wheeze | Emergency number |
| BREATHING | can't breathe, short of breath, wheezing, blue lips | Emergency number |
| CARDIAC | chest pain, pressure or tightness | Emergency number |
| STROKE | face drooping, slurred speech, one-sided weakness | Emergency number |
| LOSS_OF_CONSCIOUSNESS | fainted, collapsed, seizure | Emergency number |
| SEVERE_BLEEDING | vomiting blood, black tarry stools | Emergency number |
| SEVERE_SKIN_REACTION | blistering or peeling skin | Emergency number |
| OVERDOSE | too many tablets, accidental double dose, child swallowed pills | Poisons information line |
| SELF_HARM | thoughts of suicide or self-harm | Crisis line + emergency number |
| LIVER_INJURY | yellow skin or eyes | Same-day clinical review |

Regional contacts (AU / US / UK) are defined in `app/config.py`. Verify them before any real-world use.

## Clinical boundaries enforced in the prompt

- No diagnosis, and no claim that a symptom is definitely caused by a drug.
- No instructions to start, stop, skip or change any dose.
- Side-effect answers must be based on the openFDA tool result, with the source named.
- "Not found in the label" is never presented as "not a side effect".

## Known limitations

- Keyword rules can miss unusual phrasing, misspellings and non-English input (Layer 2 is the backstop,
  but it is probabilistic).
- Negation handling is heuristic, and the rules are tuned to over-escalate.
- openFDA labels are US labels; product names, strengths and warnings can differ elsewhere.
  [openFDA data is not validated for clinical use](https://open.fda.gov/terms/).
- The adherence calculation is simplified (a fixed number of slots per day from the date a medication
  was added).
- No authentication, encryption at rest, or audit-grade logging. Do not store real patient data.

## Before any real-world use you would need

Clinical safety review of the rule set and templates, a labelled evaluation set with measured recall,
privacy and security controls (authentication, encryption, data retention), local regulatory assessment
(e.g. TGA/FDA software-as-a-medical-device guidance), and human oversight of escalations.
