#!/usr/bin/env python3
"""Generate PLAYBOOK.md from dataset.json + conversations.json — a human-readable conversation guide."""

import json
from pathlib import Path

HERE = Path(__file__).parent
dataset = json.loads((HERE / "dataset.json").read_text())
cases = dataset["cases"]
convos = json.loads((HERE / "conversations.json").read_text())["conversations"]

VERTICAL_LABELS = {
    "med_spa": "Med Spa",
    "boutique_fitness": "Boutique Fitness",
    "lbe": "Entertainment (LBE)",
    "pet_care": "Pet Care",
}
SUBTYPE_LABELS = {
    "laser_clinic": "Laser Clinic",
    "iv_drip_bar": "IV Drip Bar",
    "pilates": "Pilates Studio",
    "martial_arts": "Martial Arts School",
    "go_kart": "Go-Kart Venue",
    "golf_simulator": "Golf Simulator Bar",
    "grooming": "Pet Grooming Salon",
    "boarding": "Dog Boarding & Daycare",
}
INTENT_LABELS = {
    "METRICS_QUERY":  "📊 Metrics Query",
    "DATA_UPDATE":    "📝 Data Update",
    "ACTION_REQUEST": "🎯 Action Request",
    "SUPPORT":        "🆘 Support",
    "CUSTOM_METRIC":  "🔧 Custom Metric",
}

lines = []

def h(level, text):
    lines.append(f"{'#' * level} {text}")
    lines.append("")

def p(text=""):
    lines.append(text)

def rule():
    lines.append("---")
    lines.append("")

def blockquote(text):
    for line in text.split("\n"):
        lines.append(f"> {line}")
    lines.append("")

def send_block(text):
    lines.append("**You send:**")
    lines.append("```")
    lines.append(text.strip())
    lines.append("```")
    lines.append("")

def expect_block(expected):
    parts = []
    if expected.get("routing_intent"):
        intent = expected["routing_intent"]
        parts.append(f"- **Routing intent:** `{intent}` — {INTENT_LABELS.get(intent, intent)}")
    if expected.get("vertical_expected"):
        parts.append(f"- **Vertical detected:** `{expected['vertical_expected']}`")
    if expected.get("subtype_expected"):
        parts.append(f"- **Subtype detected:** `{expected['subtype_expected']}`")
    if expected.get("profile_must_extract"):
        fields = ", ".join(f"`{f}`" for f in expected["profile_must_extract"])
        parts.append(f"- **Profile fields extracted:** {fields}")
    if expected.get("response_must_contain_any"):
        kws = " / ".join(f"`{k}`" for k in expected["response_must_contain_any"])
        parts.append(f"- **Response should mention:** {kws}")
    if expected.get("response_must_not_contain"):
        kws = ", ".join(f"`{k}`" for k in expected["response_must_not_contain"])
        parts.append(f"- **Response must NOT say:** {kws}")
    if expected.get("stage_should_advance"):
        parts.append("- **Stage advances** after this message")

    lines.append("**What to check:**")
    lines.extend(parts)
    lines.append("")


# ── Header ──────────────────────────────────────────────────────────────────

h(1, "RevSharrk Conversation Playbook")
p("Use this alongside the RevSharrk UI at `/consult-b`.")
p()
p("**How to use:**")
p("1. Open `/consult-b` in one window, this file in another")
p("2. Pick a scenario and start a **fresh conversation**")
p("3. Send the messages in order — copy them exactly")
p("4. Check each response against **What to look for** before sending the next message")
p("5. Flag anything off — wrong routing, missing keywords, too generic = bug")
p()
p("> **Chat path** = type naturally, as a real user would (what to test for the non-form path)  ")
p("> **Form path** = paste the structured block — simulates the sidebar form submission")
p()

rule()

# ── SECTION 0: FULL SESSION SCRIPTS (CHAT PATH) ──────────────────────────────

h(2, "Section 1 — Full Chat Sessions (Non-Form Path)")
p("These are the complete multi-turn conversation flows to test the non-form path end-to-end.")
p("Each session goes: **natural language profiling (stages 1–7) → report (stage 8) → post-onboarding queries**.")
p("Start a new conversation for each one. Do NOT use the sidebar form.")
p()

for convo in convos:
    vlabel = VERTICAL_LABELS.get(convo["vertical"], convo["vertical"])
    slabel = SUBTYPE_LABELS.get(convo["business_subtype"], convo["business_subtype"])
    h(3, f"{vlabel} — {slabel}")
    p(f"*{convo['description']}*")
    p()

    for turn in convo["turns"]:
        is_wait = turn["you"].startswith("(wait")
        h(4, f"Turn {turn['turn']} — {turn['label']}  *(Stage {turn['stage']})*")

        if is_wait:
            p(f"> ⏳ {turn['you']}")
            p()
        else:
            send_block(turn["you"])

        p(f"**What to look for:** {turn['expect']}")
        p()

        if turn.get("revsharrk_example"):
            lines.append("**Expected RevSharrk response:**")
            lines.append("> " + turn["revsharrk_example"].replace("\n", "\n> "))
            p()

    rule()

# ── SECTION 1: PROFILING FLOWS (single-message) ─────────────────────────────

h(2, "Section 2 — Single-Message Profiling Tests")
p("Spot-checks for individual profiling messages — both form and chat paths.")
p()

profiling_cases = [c for c in cases if c["phase"] == "profiling"]
# Group by vertical → subtype
from collections import defaultdict
by_vs = defaultdict(list)
for c in profiling_cases:
    by_vs[(c["vertical"], c["business_subtype"])].append(c)

for (vertical, subtype), group in sorted(by_vs.items()):
    vlabel = VERTICAL_LABELS.get(vertical, vertical)
    slabel = SUBTYPE_LABELS.get(subtype, subtype)
    h(3, f"{vlabel} — {slabel}")

    for case in group:
        path_label = "FORM PATH" if case["path"] == "form" else "CHAT PATH"
        h(4, f"{path_label}  ·  Stage {case['stage']}  ·  `{case['id']}`")
        p(f"*{case['description']}*")
        p()
        send_block(case["input"])
        expect_block(case["expected"])

rule()

# ── SECTION 2: POST-ONBOARDING — by routing intent ───────────────────────────

h(2, "Section 3 — Post-Onboarding Conversations (Stage 11)")
p("These test the classifier routing and response quality once the business profile is set.")
p("Each scenario includes the pre-loaded profile context so you know what state the system should be in.")
p()

post_cases = [c for c in cases if c["phase"] == "post_onboarding"]
INTENT_ORDER = ["METRICS_QUERY", "DATA_UPDATE", "ACTION_REQUEST", "SUPPORT", "CUSTOM_METRIC"]

for intent in INTENT_ORDER:
    intent_cases = [c for c in post_cases if c["expected"].get("routing_intent") == intent]
    if not intent_cases:
        continue

    h(3, f"{INTENT_LABELS[intent]} — `{intent}`")

    for case in intent_cases:
        vlabel = VERTICAL_LABELS.get(case["vertical"], case["vertical"])
        slabel = SUBTYPE_LABELS.get(case["business_subtype"], case["business_subtype"])
        path_label = "form" if case["path"] == "form" else "chat"
        h(4, f"{vlabel} — {slabel}  ·  {path_label.upper()} PATH  ·  `{case['id']}`")
        p(f"*{case['description']}*")
        p()

        # Show profile context
        profile = case.get("business_profile", {})
        if profile:
            lines.append("<details>")
            lines.append("<summary>Pre-loaded profile context (expand)</summary>")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(profile, indent=2))
            lines.append("```")
            lines.append("")
            lines.append("</details>")
            lines.append("")

        send_block(case["input"])
        expect_block(case["expected"])

rule()

# ── SECTION 3: EDGE CASES ────────────────────────────────────────────────────

h(2, "Section 4 — Edge Cases & Classifier Tiebreakers")
p("These test tricky inputs where the classifier must apply tiebreaker rules.")
p()

edge_cases = [c for c in cases if c["id"].startswith("edge_")]
for case in edge_cases:
    vlabel = VERTICAL_LABELS.get(case["vertical"], case["vertical"])
    slabel = SUBTYPE_LABELS.get(case["business_subtype"], case["business_subtype"])
    h(3, f"`{case['id']}` — {vlabel} / {slabel}")
    p(f"*{case['description']}*")
    if case.get("note"):
        p(f"> **Rule:** {case['note']}")
        p()
    send_block(case["input"])
    expect_block(case["expected"])

rule()

# ── Footer ──────────────────────────────────────────────────────────────────
lines.append("*Generated from `consult-b/tests/golden/dataset.json`. Run `python gen_playbook.py` to regenerate.*")

output = "\n".join(lines)
out_path = HERE / "PLAYBOOK.md"
out_path.write_text(output)
print(f"Written: {out_path}  ({len(cases)} cases, {output.count(chr(10))} lines)")
