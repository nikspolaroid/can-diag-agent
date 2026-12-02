"""Command line:

    python -m diag build                        # step 2: build both vector stores
    python -m diag diagnose data/cases/<case>   # step 3: diagnose one measurement
    python -m diag diagnose <case> --show-prompt
    python -m diag evaluate                     # accuracy on measurements not in the library
"""
from __future__ import annotations

import argparse
import warnings

warnings.filterwarnings("ignore")


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m diag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="build the CAN and knowledge vector stores")
    d = sub.add_parser("diagnose", help="diagnose one case folder")
    d.add_argument("case")
    d.add_argument("--no-llm", action="store_true", help="skip the LLM, show evidence only")
    d.add_argument("--show-prompt", action="store_true")
    e = sub.add_parser("evaluate", help="benchmark the similarity vote")
    e.add_argument("--seed", type=int, default=4)
    a = ap.parse_args()

    if a.cmd == "build":
        from .vectorstore import build_all
        build_all()
    elif a.cmd == "diagnose":
        from .rag import OLLAMA_MODEL, diagnose
        r = diagnose(a.case, use_llm=not a.no_llm)
        fault, cls = r["verdict"]
        print(f"Abnormal windows : {len(r['abnormal'])} of {len(r['features'])}")
        print(f"Similarity vote  : {fault} ({cls})")
        for (f, c), n in r["votes"].most_common(3):
            print(f"   {f:22s} {n} votes")
        if a.show_prompt or r["answer"] is None:
            print("\n" + "=" * 30 + " PROMPT " + "=" * 30 + "\n" + r["prompt"])
        if r["answer"]:
            print("\n" + "=" * 30 + " LLM DIAGNOSIS " + "=" * 30 + "\n" + r["answer"])
        elif not a.no_llm:
            print(f"\n(no LLM answer: Ollama is not running. Install it from ollama.com, then "
                  f"`ollama pull {OLLAMA_MODEL}` and run this again.)")
    elif a.cmd == "evaluate":
        from .rag import evaluate
        df = evaluate(a.seed)
        print(df.to_string(index=False))
        print(f"\naccuracy: {df.correct.mean():.0%} ({df.correct.sum()}/{len(df)})")


if __name__ == "__main__":
    main()
