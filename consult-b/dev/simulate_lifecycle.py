#!/usr/bin/env python3
"""One-click lifecycle simulation for consult-b demo/QA purposes.

Drives the REAL backend (real LLM calls via the live /chat endpoint, real RAG
retrieval, real Supabase writes) through: profiling -> paywall bypass -> a
compressed tour of all 4 reachable ladder steps (Fix Profitability, Fix
Retention Crisis, Fix Acquisition Efficiency, Optimize Revenue) so the
resulting playbook recommendations can be reviewed for practicality.

ponytail: two moments use a direct Supabase write instead of a real chat
message, because there's no product-facing way to fast-forward real time or
fake a Stripe payment: (1) flipping subscription_status to skip the paywall,
and (2) backdating checkin_schedule so a monthly check-in can be forced on
demand instead of waiting ~30 real days. Every OTHER message in this script
goes through the real /chat endpoint exactly like ConsultBChat.tsx does.

Usage:
    python dev/simulate_lifecycle.py --vertical med_spa
    python dev/simulate_lifecycle.py --vertical pet_care --user-id <existing-uuid>

Requires the consult-b server running locally (uvicorn main:app) and the same
env (.env.local) it uses for Supabase/Groq.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import logging
import sys
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))  # so `config`/`core` resolve when run standalone

from config import settings  # noqa: E402
from core import profile_store  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("simulate_lifecycle")

HERE = Path(__file__).parent
GOLDEN = HERE.parent / "tests" / "golden" / "conversations.json"
REPORTS_DIR = HERE.parent / "tests" / "golden" / "simulated-runs"

_CONVO_BY_VERTICAL = {
    "med_spa": "ms_laser_full_chat",
    "boutique_fitness": "bf_pilates_full_chat",
    "lbe": "lbe_gokart_full_chat",
    "pet_care": "pc_grooming_full_chat",
}
_FIRST_NAME_BY_VERTICAL = {"med_spa": "Sarah", "boutique_fitness": "Jen", "lbe": "Alex", "pet_care": "Kim"}

# Ladder-step tour order + the profile field overrides that deterministically
# force _determine_ladder_step() to land on each one — see
# consult-b/agents/business_reporter.py:_determine_ladder_step for the exact
# gpm/churn/ltgp_cac/avg_wait_time_peak thresholds these values are chosen
# against. All 8 steps in the ladder are reachable; each round's dict is
# complete (not a diff) since overrides merge into the persisted profile.
_LADDER_TOUR = [
    ("Fix Profitability",          {"gross_profit_margin": 35, "churn_rate": 10, "ltgp_cac": 4.0}),
    ("Fix Retention Crisis",       {"gross_profit_margin": 65, "churn_rate": 28, "ltgp_cac": 4.0}),
    ("Fix Acquisition Efficiency", {"gross_profit_margin": 65, "churn_rate": 10, "ltgp_cac": 2.0}),
    ("Optimize Revenue",           {"gross_profit_margin": 65, "churn_rate": 10, "ltgp_cac": 4.0}),
    ("Refine Retention",           {"gross_profit_margin": 85, "churn_rate": 18, "ltgp_cac": 6.0}),
    ("Maximize Margins",           {"gross_profit_margin": 85, "churn_rate": 8,  "ltgp_cac": 6.0}),
    ("Enhance Experience",         {"gross_profit_margin": 92, "churn_rate": 5,  "ltgp_cac": 12.0, "avg_wait_time_peak": 22}),
    ("Scale / Innovate",           {"gross_profit_margin": 95, "churn_rate": 2,  "ltgp_cac": 15.0, "avg_wait_time_peak": 8}),
]

# Filler answers for the check-in Q&A. Position 0-3 are always revenue / new
# customers / returning customers / action progress (checkin_agent.py's fixed
# _MONTHLY_QS order); anything after that is vertical-specific or dynamic
# (playbook tracked metrics, item groups, custom metrics) and gets a generic
# but plausible filler value — see _drain_checkin() below.
_CORE_CHECKIN_ANSWERS = ["$52,000", "18", "22"]  # action_progress is set per-round in run_simulation
_GENERIC_FILLER = ["45", "60", "12", "30", "20", "15", "10"]

_ACTION_FOLLOWUP_ANSWERS = [
    "Nothing structured yet, mostly word of mouth so far.",
    "Small team, a modest budget, and a few hours a week to dedicate to this.",
]


class Report:
    """Minimal markdown builder — same conventions as tests/golden/gen_playbook.py."""

    def __init__(self):
        self.lines: list[str] = []

    def h(self, level: int, text: str) -> None:
        self.lines += [f"{'#' * level} {text}", ""]

    def p(self, text: str = "") -> None:
        self.lines.append(text)

    def send(self, text: str) -> None:
        self.lines += ["**You send:**", "```", text.strip(), "```", ""]

    def recv(self, text: str) -> None:
        self.lines += ["**RevSharrk replies:**", "> " + text.replace("\n", "\n> "), ""]

    def rule(self) -> None:
        self.lines += ["---", ""]

    def write(self, path: Path) -> None:
        path.write_text("\n".join(self.lines))


class ChatDriver:
    """Thin client for the real /chat endpoint — same request/response contract
    ConsultBChat.tsx uses, so every generated message is produced by the real
    graph (real LLM calls, real RAG retrieval), not a mock."""

    def __init__(self, base_url: str, api_key: str, user_id: str, session_id: str):
        self.client = httpx.AsyncClient(base_url=base_url, timeout=90.0)
        self.api_key = api_key
        self.user_id = user_id
        self.session_id = session_id
        self.stage = 1
        self.profile: dict = {}
        self.target_metric: str | None = None
        self.action_follow_up_step = 0

    async def send(self, message: str) -> dict:
        # ponytail: fixed pacing, not real human typing speed — but back-to-back
        # requests with zero delay trigger Groq rate-limit fallback cascades that
        # a real conversation's natural pacing wouldn't hit. /chat itself is also
        # slowapi-limited to 10/minute per IP (main.py) — 7s keeps us under that
        # with margin even when several consecutive replies come back fast
        # (e.g. degraded fallback responses during a provider-wide outage,
        # confirmed live: 2s pacing tripped our own rate limiter and crashed
        # the whole run with an unhandled 429 partway through a check-in).
        await asyncio.sleep(7)
        for attempt in range(3):
            resp = await self.client.post(
                "/chat",
                headers={"x-api-key": self.api_key},
                json={
                    "session_id": self.session_id,
                    "message": message,
                    "stage": self.stage,
                    "business_profile": self.profile,
                    "target_metric": self.target_metric,
                    "action_follow_up_step": self.action_follow_up_step,
                    "user_id": self.user_id,
                },
            )
            if resp.status_code == 429 and attempt < 2:
                logger.warning("hit our own /chat rate limit, backing off 20s")
                await asyncio.sleep(20)
                continue
            if resp.status_code == 504 and attempt < 2:
                # confirmed live: a genuine 504 (whole provider fallback chain
                # exhausted within main.py's 60s budget) crashed the entire
                # simulation run via an unhandled raise_for_status() — a real
                # user's client would just show an error and let them retry,
                # so this driver should too instead of losing all progress.
                logger.warning("hit a 504, backing off 15s and retrying")
                await asyncio.sleep(15)
                continue
            break
        resp.raise_for_status()
        data = resp.json()
        self.stage = data.get("conversation_stage", self.stage)
        if data.get("business_profile"):
            self.profile = data["business_profile"]
        if data.get("target_metric"):
            self.target_metric = data["target_metric"]
        if isinstance(data.get("action_follow_up_step"), int):
            self.action_follow_up_step = data["action_follow_up_step"]
        return data

    async def aclose(self) -> None:
        await self.client.aclose()


async def _ensure_demo_user(user_id: str, first_name: str) -> None:
    """Insert a users row only if one doesn't already exist — never clobbers a
    real developer account's identity fields when the button is run against
    the logged-in user's own id."""
    sb = await profile_store._get_client()
    existing = await sb.table("users").select("id").eq("id", user_id).maybe_single().execute()
    # supabase-py's .maybe_single() returns None outright (not a response object
    # with data=None) when zero rows match — confirmed empirically here, and the
    # same unguarded pattern exists in main.py's checkout endpoint (see fix there).
    if existing and existing.data:
        return
    await sb.table("users").insert({
        "id": user_id,
        "first_name": first_name,
        "last_name": "Demo",
        "email": f"demo-sim-{user_id[:8]}@revsharrk.test",
        "subscription_status": "trial",
    }).execute()


async def _bypass_paywall(user_id: str) -> None:
    sb = await profile_store._get_client()
    await sb.table("users").update({"subscription_status": "active"}).eq("id", user_id).execute()


# Realistic, complete med_spa profile — the exact field values from a real
# live conversation captured earlier (Sarah, laser clinic, Austin), not
# invented numbers. Used by --quickstart to skip the slow profiling replay
# (already separately verified working) and go straight to testing what
# profiling *feeds into* — the ladder tour, check-ins, and playbook
# generation — which is the part that's never actually completed end-to-end.
_QUICKSTART_PROFILE = {
    "vertical": "med_spa",
    "business_subtype": "laser_clinic",
    "business_name": "Sarah's Med Spa",
    "business_location": "Austin, TX",
    "monthly_revenue": 48000,
    "main_problem": "leaving money on the table",
    "short_term_goal": "grow revenue by 25% in 6 months without adding a 4th provider",
    "provider_count": 3,
    "treatment_rooms": 4,
    "avg_treatment_price": 380,
    "rebooking_rate": 62,
    "new_client_pct": 28,
    "cogs_estimate": 0.32,
    "marketing_spend": 2500,
    "churn_rate": 15,
    "repeat_customer_percentage": 85,
    "new_customers_per_day": 6,
    "days_open_per_week": 5,
    "average_order_value": 380,
    "average_visit_frequency": 1.2,
    "past_attempts": "Nothing structured yet, mostly word of mouth so far.",
}


async def _seed_quickstart_profile(user_id: str) -> None:
    """Write a complete stage-9 profile directly, computing metrics/ladder
    step via the real business_reporter functions (not hand-typed numbers)
    so it's guaranteed consistent with what the live system would produce."""
    from agents.business_reporter import _compute_metrics, _determine_ladder_step

    profile = dict(_QUICKSTART_PROFILE)
    today = datetime.date.today().isoformat()
    profile["checkin_schedule"] = {
        "first_session_date": today,
        "last_daily_date": today,
        "last_monthly_date": today,
        "last_quarterly_date": today,
        "last_annual_date": today,
    }
    profile["follow_up"] = {"state": "ACTIVE"}

    metrics = _compute_metrics(profile)
    ladder_step = _determine_ladder_step(metrics)
    report = {"metrics": metrics, "target_metric": ladder_step["name"], "ladder_step": ladder_step}

    await profile_store.save(
        user_id, profile, report, ladder_step["name"], 9,
        user_preferences=[], rejected_actions=[], messages=[], messages_summary=None,
        custom_metrics=[],
    )


async def _patch_profile(user_id: str, mutate) -> dict:
    """Read-modify-write consult_b_profiles.profile — the only direct-DB path
    this script uses beyond the paywall bypass, for the two things a real chat
    message can't do: override which metric crosses a ladder threshold, and
    backdate check-in due-dates so a round can be forced on demand."""
    saved = await profile_store.load(user_id)
    profile = dict(saved["business_profile"]) if saved else {}
    mutate(profile)
    sb = await profile_store._get_client()
    await sb.table("consult_b_profiles").upsert(
        {"user_id": user_id, "profile": profile, "stage": (saved or {}).get("stage", 9)},
        on_conflict="user_id",
    ).execute()
    return profile


async def _drain_action_followup(driver: ChatDriver, report: Report) -> None:
    """Answer rag_action_agent's Q0/Q1 (past attempts, resources) until it
    delivers the recommendation (action_follow_up_step >= 3)."""
    guard = 0
    while driver.action_follow_up_step in (0, 1, 2) and guard < len(_ACTION_FOLLOWUP_ANSWERS):
        answer = _ACTION_FOLLOWUP_ANSWERS[guard]
        reply = await driver.send(answer)
        report.send(answer)
        report.recv(reply.get("message", ""))
        guard += 1
        if driver.action_follow_up_step >= 3:
            break


async def _drain_checkin(driver: ChatDriver, report: Report, action_progress: str, vertical_answers: list[str]) -> None:
    """Nudge the supervisor's overdue-checkin detector, then answer whatever
    checkin_agent asks — the fixed first 4 questions (revenue, new/returning
    customers, action progress), any vertical-specific follow-ups, and any
    dynamic playbook/item/custom-metric questions — until the reply starts
    with "Check-in complete" (checkin_agent's own completion marker)."""
    answers = iter(_CORE_CHECKIN_ANSWERS + [action_progress] + vertical_answers + _GENERIC_FILLER)

    reply = await driver.send("hey")
    report.send("hey")
    report.recv(reply.get("message", ""))

    guard = 0
    while not reply.get("message", "").startswith("Check-in complete") and guard < 25:
        text = reply.get("message", "")
        answer = "yes" if text.rstrip().endswith("right?") else next(answers, "N/A")
        reply = await driver.send(answer)
        report.send(answer)
        report.recv(reply.get("message", ""))
        guard += 1


async def _spread_checkin_history_over_year(user_id: str, num_rounds: int) -> None:
    """Cosmetic-only relabel of checkin_history month keys so the trend chart
    shows a full year instead of N entries crammed into 'this month'. Every
    number in each entry was computed for real by the live check-in flow —
    only the display label changes."""
    def _mutate(profile: dict) -> None:
        history = list(profile.get("checkin_history") or [])
        if not history:
            return
        today = datetime.date.today().replace(day=1)
        n = len(history)
        for i, entry in enumerate(history):
            months_back = round((n - i) * (12 / n))
            y, m = today.year, today.month - months_back
            while m <= 0:
                m += 12
                y -= 1
            entry["month"] = f"{y}-{m:02d}"
        profile["checkin_history"] = history

    await _patch_profile(user_id, _mutate)


async def run_simulation(
    vertical: str, base_url: str, user_id: str | None, trace_file: Path, quickstart: bool = False,
) -> str:
    import os
    os.environ["CONSULT_B_SIM_TRACE"] = str(trace_file)

    convo_id = _CONVO_BY_VERTICAL[vertical]
    convo = next(c for c in json.loads(GOLDEN.read_text())["conversations"] if c["id"] == convo_id)
    first_name = _FIRST_NAME_BY_VERTICAL[vertical]

    user_id = user_id or str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    report = Report()
    title = "Lifecycle simulation (quickstart)" if quickstart else "Lifecycle simulation"
    report.h(1, f"{title} — {vertical} ({convo['business_subtype']})")
    report.p(f"user_id: `{user_id}`  |  session_id: `{session_id}`")
    report.p()

    # Written incrementally (after each phase/round below), not just at the
    # very end — a run that gets killed or 504s partway through (a monitoring
    # timeout, a manual stop, a real crash) previously left NO artifact at
    # all, even though most of its content was perfectly good and worth
    # reading.
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = REPORTS_DIR / f"{stamp}_{vertical}.md"

    await _ensure_demo_user(user_id, first_name)
    driver = ChatDriver(base_url, settings.api_key, user_id, session_id)

    try:
        if quickstart:
            # Skip the (already separately verified) profiling replay and
            # paywall dance entirely — seed a complete, realistic stage-9
            # profile directly and go straight to what's never actually been
            # exercised end-to-end: the post-paywall ladder tour, and (below)
            # pushing one step past its curated-action catalog on purpose.
            report.h(2, "Quickstart — seeded profile (profiling skipped)")
            report.p(
                "*This run intentionally skips the profiling conversation — already verified "
                "working in prior runs — to focus entirely on the post-paywall ladder tour and "
                "action-catalog-exhaustion behavior, which had never been tested end-to-end.*"
            )
            await _seed_quickstart_profile(user_id)
            driver.stage = 9
            driver.profile = dict(_QUICKSTART_PROFILE)
            driver.target_metric = None  # let the real report's target_metric win on first load
            await _bypass_paywall(user_id)
            report.p(f"Seeded profile: {json.dumps(_QUICKSTART_PROFILE, indent=2)}")
            report.p()
            report.write(out_path)
        else:
            # ---- Phase 1: profiling — replay the real golden-dataset chat transcript ----
            report.h(2, "Phase 1 — Profiling")
            for turn in convo["turns"]:
                if turn["you"].startswith("("):
                    continue  # placeholder turn (e.g. "report delivered automatically") — nothing to send
                reply = await driver.send(turn["you"])
                report.send(turn["you"])
                report.recv(reply.get("message", ""))
                logger.info("[%s] stage=%s target=%s", turn["label"], driver.stage, driver.target_metric)

            # The golden transcript ends mid-way through the free action Q&A — finish it.
            await _drain_action_followup(driver, report)
            if not driver.profile.get("playbook"):
                reply = await driver.send("What's the single highest-ROI thing I should do right now?")
                report.send("What's the single highest-ROI thing I should do right now?")
                report.recv(reply.get("message", ""))
                await _drain_action_followup(driver, report)
            report.write(out_path)

            # ---- Phase 2: paywall ----
            report.h(2, "Phase 2 — Paywall")
            reply = await driver.send("Sounds good, what's next?")
            report.send("Sounds good, what's next?")
            report.recv(reply.get("message", ""))
            if not reply.get("paywall_triggered"):
                logger.warning("paywall_triggered was not set — continuing anyway")
            await _bypass_paywall(user_id)
            report.p("*(bypassed here: `subscription_status` set to `active` directly in Supabase — no real Stripe checkout, matching how the rest of this codebase bypasses payment for test/dev accounts)*")
            report.p()
            report.write(out_path)

        # ---- Phase 3: ladder tour ----
        report.h(2, "Phase 3 — Ladder tour (one round per reachable step)")
        vertical_qs = {
            "med_spa": ["68"],
            "lbe": ["140", "3"],
            "boutique_fitness": ["120", "14", "3"],
            "pet_care": ["210", "22"],
        }[vertical]

        # In quickstart mode, run the FIRST step 9 times in a row (instead of
        # once) before moving to the rest of the tour — the curated catalog
        # for each vertical x ladder-step cell has exactly 8 actions, so a
        # 9th consecutive round on the same step is the earliest point that
        # genuinely exhausts it and exercises the "past the catalog" fallback
        # path, which has never been tested even once before this.
        tour = _LADDER_TOUR
        if quickstart:
            first_step = [_LADDER_TOUR[0]] * 9
            tour = first_step + _LADDER_TOUR[1:]

        for i, (step_name, overrides) in enumerate(tour, start=1):
            report.h(3, f"Round {i} — {step_name}")

            await _patch_profile(user_id, lambda p: p.update(overrides))
            await _patch_profile(user_id, lambda p: p.setdefault("checkin_schedule", {}).update(
                {"last_monthly_date": (datetime.date.today() - datetime.timedelta(days=31)).isoformat()}
            ))

            action_progress = "completed" if i > 1 else "in progress"
            await _drain_checkin(driver, report, action_progress, vertical_qs)

            if driver.profile.get("pending_priority_shift"):
                reply = await driver.send("yes, let's switch")
                report.send("yes, let's switch")
                report.recv(reply.get("message", ""))

            reply = await driver.send("What should I focus on now?")
            report.send("What should I focus on now?")
            report.recv(reply.get("message", ""))
            await _drain_action_followup(driver, report)

            report.p(f"*Ladder step requested: `{step_name}` — step reached: `{driver.target_metric}`*")
            report.rule()
            report.write(out_path)

        await _spread_checkin_history_over_year(user_id, len(_LADDER_TOUR))

    finally:
        await driver.aclose()

    report.write(out_path)
    logger.info("Report written: %s", out_path)
    logger.info("RAG retrieval trace: %s", trace_file)
    logger.info("user_id: %s", user_id)
    return user_id


_DEFAULT_PORT = 8100  # ponytail: literal, not settings.port — that field matches
# any env var named PORT case-insensitively, which collides with Next.js's own
# PORT (typically 3000) when this script is spawned as its child process. A
# collision here means silently talking to the wrong server, not an error.


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vertical", choices=sorted(_CONVO_BY_VERTICAL), default="med_spa")
    parser.add_argument("--base-url", default=None, help=f"defaults to http://localhost:{_DEFAULT_PORT}")
    parser.add_argument("--user-id", default=None, help="reuse an existing user id (e.g. your own dev account) instead of creating a new demo user")
    parser.add_argument("--quickstart", action="store_true", help="skip profiling, seed a complete profile directly, and push the first ladder step past its 8-action catalog to test exhaustion")
    args = parser.parse_args()

    base_url = args.base_url or f"http://localhost:{_DEFAULT_PORT}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    trace_file = REPORTS_DIR / f"{stamp}_{args.vertical}.trace.jsonl"

    asyncio.run(run_simulation(args.vertical, base_url, args.user_id, trace_file, quickstart=args.quickstart))


if __name__ == "__main__":
    main()
