#!/usr/bin/env python3
"""
Human review tool for the golden test dataset.

Usage:
  python review.py                        # all cases
  python review.py --phase profiling      # profiling only
  python review.py --phase post           # post-onboarding only
  python review.py --vertical med_spa     # one vertical
  python review.py --path form            # form inputs only
  python review.py --path chat            # chat inputs only
  python review.py --intent ACTION_REQUEST
  python review.py --step                 # pause between cases (press Enter)
  python review.py --id ms_lc_prof_chat_01  # single case by ID
"""

import argparse
import json
from pathlib import Path

DATASET = json.loads((Path(__file__).parent / "dataset.json").read_text())
CASES = DATASET["cases"]

INTENT_COLORS = {
    "METRICS_QUERY":  "\033[36m",   # cyan
    "DATA_UPDATE":    "\033[33m",   # yellow
    "ACTION_REQUEST": "\033[32m",   # green
    "SUPPORT":        "\033[31m",   # red
    "CUSTOM_METRIC":  "\033[35m",   # magenta
    None:             "\033[37m",   # white
}
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
BLUE   = "\033[34m"


def _color(text, code):
    return f"{code}{text}{RESET}"


def _print_case(i, total, case):
    intent = case["expected"].get("routing_intent")
    ic = INTENT_COLORS.get(intent, RESET)

    print()
    print(_color("─" * 72, DIM))
    print(
        f"{BOLD}[{i}/{total}]{RESET}  "
        f"{_color(case['id'], BLUE)}  "
        f"{_color(case['vertical'], DIM)}/{_color(case['business_subtype'], DIM)}"
    )
    print(
        f"  Phase: {case['phase']}  "
        f"Stage: {case['stage']}  "
        f"Path: {BOLD}{case['path'].upper()}{RESET}"
    )
    print(f"  {DIM}{case['description']}{RESET}")
    if case.get("note"):
        print(f"  {_color('NOTE', BOLD)}: {case['note']}")

    print()
    print(f"{BOLD}INPUT{RESET}  ({case['path']} path):")
    for line in case["input"].split("\n"):
        print(f"  {line}")

    exp = case["expected"]
    print()
    print(f"{BOLD}EXPECTED{RESET}:")
    if intent:
        print(f"  routing_intent  →  {_color(intent, ic + BOLD)}")
    if exp.get("profile_must_extract"):
        print(f"  profile fields  →  {exp['profile_must_extract']}")
    if exp.get("vertical_expected"):
        print(f"  vertical        →  {exp['vertical_expected']}")
    if exp.get("subtype_expected"):
        print(f"  subtype         →  {exp['subtype_expected']}")
    if exp.get("response_must_contain_any"):
        kws = " | ".join(exp["response_must_contain_any"])
        print(f"  must contain    →  {kws}")
    if exp.get("response_must_not_contain"):
        print(f"  must NOT have   →  {exp['response_must_not_contain']}")


def main():
    p = argparse.ArgumentParser(description="Human review of golden test cases")
    p.add_argument("--phase",    help="profiling | post (post_onboarding)")
    p.add_argument("--vertical", help="med_spa | boutique_fitness | lbe | pet_care")
    p.add_argument("--path",     help="form | chat")
    p.add_argument("--intent",   help="METRICS_QUERY | DATA_UPDATE | ACTION_REQUEST | SUPPORT | CUSTOM_METRIC")
    p.add_argument("--id",       help="exact case ID")
    p.add_argument("--step",     action="store_true", help="pause between cases")
    args = p.parse_args()

    cases = CASES

    if args.id:
        cases = [c for c in cases if c["id"] == args.id]
    if args.phase:
        phase_filter = "post_onboarding" if args.phase.startswith("post") else args.phase
        cases = [c for c in cases if c["phase"] == phase_filter]
    if args.vertical:
        cases = [c for c in cases if c["vertical"] == args.vertical]
    if args.path:
        cases = [c for c in cases if c["path"] == args.path]
    if args.intent:
        cases = [c for c in cases if c["expected"].get("routing_intent") == args.intent]

    if not cases:
        print("No matching cases.")
        return

    print(f"\n{BOLD}RevSharrk Golden Dataset Review{RESET}  —  {len(cases)} case(s)")

    for i, case in enumerate(cases, 1):
        _print_case(i, len(cases), case)
        if args.step and i < len(cases):
            print()
            try:
                input(_color("  → Press Enter for next case (Ctrl-C to quit) ... ", DIM))
            except (KeyboardInterrupt, EOFError):
                print()
                break

    print()
    print(_color("─" * 72, DIM))
    print(f"{BOLD}Done.{RESET}  {len(cases)} case(s) shown.")
    print()


if __name__ == "__main__":
    main()
