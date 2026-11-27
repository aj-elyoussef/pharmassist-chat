"""Chat with PharmAssist in the terminal (no web server needed).

    python scripts/demo_cli.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.services.agent import PharmAssistAgent  # noqa: E402
from app.services.llm import make_llm  # noqa: E402
from app.services.memory import MemoryStore  # noqa: E402
from app.services.openfda import OpenFDAClient  # noqa: E402


def main() -> None:
    settings = Settings()
    store = MemoryStore(settings.database_path)
    fda = OpenFDAClient(api_key=settings.openfda_api_key, store=store)
    agent = PharmAssistAgent(settings, store, fda, make_llm(settings))
    session_id = store.create_session(settings.default_locale)
    print("PharmAssist-Chat (type 'quit' to exit). Not medical advice.\n")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"quit", "exit"}:
            break
        if not text:
            continue
        result = agent.handle_message(session_id, text)
        tag = " [ESCALATED]" if result.escalated else ""
        print(f"\nPharmAssist{tag}: {result.reply}\n")
        for src in result.sources:
            print(f"  source: {src['url']}")


if __name__ == "__main__":
    main()
