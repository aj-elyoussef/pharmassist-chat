"""openFDA drug-label client.

Looks up a medication's Structured Product Label via https://api.fda.gov/drug/label.json
and searches its safety sections for a patient-reported symptom.

Uses only the Python standard library for HTTP so it is easy to test (inject a
``fetcher``) and has no extra runtime dependency.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from app.services.memory import MemoryStore

log = logging.getLogger(__name__)

# Label sections searched, in order of clinical importance.
SAFETY_SECTIONS: tuple[str, ...] = (
    "boxed_warning",
    "warnings_and_cautions",
    "warnings",
    "adverse_reactions",
    "precautions",
)

# Patient language -> terms used in FDA labels.
SYMPTOM_SYNONYMS: dict[str, list[str]] = {
    "dizzy": ["dizziness", "dizzy", "vertigo", "lightheaded", "light-headed"],
    "dizziness": ["dizziness", "dizzy", "vertigo", "lightheaded", "light-headed"],
    "lightheaded": ["dizziness", "lightheaded", "light-headed", "hypotension"],
    "headache": ["headache"],
    "upset stomach": ["nausea", "dyspepsia", "abdominal discomfort", "stomach upset", "abdominal pain"],
    "stomach ache": ["abdominal pain", "abdominal discomfort", "dyspepsia"],
    "stomach pain": ["abdominal pain", "abdominal discomfort", "dyspepsia"],
    "nausea": ["nausea"],
    "feel sick": ["nausea"],
    "feeling sick": ["nausea"],
    "vomiting": ["vomiting"],
    "throwing up": ["vomiting"],
    "diarrhea": ["diarrhea", "diarrhoea"],
    "diarrhoea": ["diarrhea", "diarrhoea"],
    "constipation": ["constipation"],
    "tired": ["fatigue", "somnolence", "tiredness", "asthenia"],
    "tiredness": ["fatigue", "somnolence", "tiredness", "asthenia"],
    "fatigue": ["fatigue", "asthenia", "tiredness"],
    "sleepy": ["somnolence", "drowsiness", "sedation"],
    "drowsy": ["somnolence", "drowsiness", "sedation"],
    "can't sleep": ["insomnia", "sleep disturbance"],
    "insomnia": ["insomnia", "sleep disturbance"],
    "rash": ["rash"],
    "itchy": ["pruritus", "itching"],
    "itching": ["pruritus", "itching"],
    "cough": ["cough"],
    "dry cough": ["cough"],
    "muscle pain": ["myalgia", "muscle pain", "muscle ache"],
    "muscle ache": ["myalgia", "muscle pain", "muscle ache"],
    "joint pain": ["arthralgia", "joint pain"],
    "dry mouth": ["dry mouth", "xerostomia"],
    "swollen ankles": ["edema", "oedema", "peripheral edema", "swelling"],
    "swelling": ["edema", "oedema", "swelling"],
    "metallic taste": ["dysgeusia", "taste disturbance", "metallic taste", "taste"],
    "hair loss": ["alopecia", "hair loss"],
    "weight gain": ["weight gain", "weight increased"],
    "weight loss": ["weight loss", "weight decreased", "anorexia"],
    "loss of appetite": ["decreased appetite", "anorexia", "appetite"],
    "flushing": ["flushing"],
    "palpitations": ["palpitations"],
    "blurred vision": ["blurred vision", "vision blurred", "visual disturbance"],
    "anxiety": ["anxiety", "nervousness"],
    "sweating": ["hyperhidrosis", "sweating"],
    "bruising": ["bruising", "ecchymosis", "bleeding"],
    "low blood sugar": ["hypoglycemia", "hypoglycaemia"],
    "shaky": ["tremor", "hypoglycemia"],
    "tremor": ["tremor"],
}

DISCLAIMER = (
    "Information from the FDA drug label via openFDA. openFDA data is not validated for "
    "clinical use, and a symptom not appearing here does not rule it out."
)

Fetcher = Callable[[str, int], dict[str, Any] | None]


def _default_fetcher(url: str, timeout: int) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={"User-Agent": "PharmAssist-Chat/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # openFDA returns 404 when nothing matches
            return None
        raise


def symptom_terms(symptom: str) -> list[str]:
    s = symptom.strip().lower().replace("’", "'")
    terms = list(SYMPTOM_SYNONYMS.get(s, []))
    for phrase, mapped in SYMPTOM_SYNONYMS.items():
        if phrase in s and phrase != s:
            terms.extend(mapped)
    terms.append(s)
    # de-duplicate, keep order
    seen: set[str] = set()
    return [t for t in terms if not (t in seen or seen.add(t))]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.;])\s+", text) if s.strip()]


def _excerpt(sentence: str, limit: int = 300) -> str:
    sentence = re.sub(r"\s+", " ", sentence)
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


class OpenFDAClient:
    def __init__(
        self,
        base_url: str = "https://api.fda.gov/drug/label.json",
        api_key: str | None = None,
        timeout: int = 10,
        store: MemoryStore | None = None,
        cache_ttl_hours: int = 24,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.store = store
        self.cache_ttl_hours = cache_ttl_hours
        self._fetch = fetcher or _default_fetcher

    def _build_url(self, field: str, drug: str) -> str:
        safe = re.sub(r'[^a-z0-9 \-]', "", drug.lower()).strip()
        params = {"search": f'{field}:"{safe}"', "limit": "1"}
        if self.api_key:
            params["api_key"] = self.api_key
        return f"{self.base_url}?{urllib.parse.urlencode(params)}"

    def fetch_label(self, drug: str) -> dict[str, Any] | None:
        """Return the first label matching the generic, then brand, then substance name."""
        cache_key = f"label:{drug.strip().lower()}"
        if self.store:
            cached = self.store.cache_get(cache_key, self.cache_ttl_hours)
            if cached is not None:
                return cached or None  # {} cached means "not found"

        label: dict[str, Any] | None = None
        for field in ("openfda.generic_name", "openfda.brand_name", "openfda.substance_name"):
            url = self._build_url(field, drug)
            try:
                data = self._fetch(url, self.timeout)
            except Exception as exc:  # network errors should not crash the chat
                log.warning("openFDA request failed for %s: %s", drug, exc)
                raise OpenFDAError(f"openFDA is unavailable right now ({exc.__class__.__name__}).") from exc
            if data and data.get("results"):
                label = data["results"][0]
                label["_source_url"] = url.split("&api_key=")[0]
                break

        if self.store:
            self.store.cache_set(cache_key, label or {})
        return label

    def check_adverse_reaction(self, drug: str, symptom: str, max_matches: int = 4) -> dict[str, Any]:
        try:
            label = self.fetch_label(drug)
        except OpenFDAError as exc:
            return {"drug": drug, "symptom": symptom, "label_found": False, "error": str(exc)}

        if not label:
            return {
                "drug": drug,
                "symptom": symptom,
                "label_found": False,
                "message": "No FDA label found for this name. Check the spelling or try the generic name.",
            }

        openfda = label.get("openfda", {})
        terms = symptom_terms(symptom)
        patterns = [re.compile(r"\b" + re.escape(t), re.IGNORECASE) for t in terms]

        matches: list[dict[str, str]] = []
        sections_checked = []
        for section in SAFETY_SECTIONS:
            texts = label.get(section)
            if not texts:
                continue
            sections_checked.append(section)
            for text in texts:
                for sentence in _sentences(text):
                    if any(p.search(sentence) for p in patterns):
                        matches.append({"section": section, "excerpt": _excerpt(sentence)})
                        break  # one excerpt per text block keeps results short
                if len(matches) >= max_matches:
                    break
            if len(matches) >= max_matches:
                break

        return {
            "drug": drug,
            "symptom": symptom,
            "label_found": True,
            "matched": bool(matches),
            "search_terms": terms,
            "matches": matches,
            "sections_checked": sections_checked,
            "brand_names": openfda.get("brand_name", [])[:3],
            "generic_names": openfda.get("generic_name", [])[:3],
            "set_id": label.get("set_id"),
            "label_effective_date": label.get("effective_time"),
            "source": label.get("_source_url"),
            "disclaimer": DISCLAIMER,
        }


class OpenFDAError(RuntimeError):
    pass
