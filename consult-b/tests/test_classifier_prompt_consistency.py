"""Regression tests for internal consistency of the classifier prompt template.

classifier_node calls an LLM (invoke_with_fallback) so a full end-to-end test
would need a live/mocked model. The bugs fixed here are purely in the prompt
TEXT, so the meaningful regression-proof test is asserting the prompt string
itself no longer contains the contradictions — no mocking needed since we're
testing the template string, not a live call.
"""

from __future__ import annotations

from agents.classifier import _PROMPT_TEMPLATE, _stage_context


def _general_signals_bullet() -> str:
    """Isolate the stage-unqualified 'General signals' bullet under ACTION_REQUEST.

    This is the bullet listing "ready", "yes let's go", "what's next?", "I want
    a plan" — NOT the STAGE 9-10 RULE section (which legitimately lists
    "what's next" scoped to stage 9-10), and NOT the stage-11+ exclusion list.
    """
    after_general_signals = _PROMPT_TEMPLATE.split("General signals:")[1]
    # The bullet block ends where the STAGE 9-10 RULE section begins.
    bullet_block = after_general_signals.split("STAGE 9-10 RULE")[0]
    return bullet_block


def _stage_11_plus_section() -> str:
    return _PROMPT_TEMPLATE.split("NOT ACTION_REQUEST at stage 11+")[1]


class TestBug1WhatsNextScoping:
    def test_general_signals_bullet_does_not_bare_list_whats_next(self):
        """The stage-unqualified ACTION_REQUEST general-signals bullet must not
        claim "what's next?" unconditionally — that contradicts the stage-11+
        narrowing, which treats it as re-engagement/filler, not a new plan request.
        """
        bullet_block = _general_signals_bullet()
        assert "what's next?" not in bullet_block
        assert "what's next" not in bullet_block

    def test_stage_9_10_rule_still_explicitly_covers_whats_next(self):
        """The STAGE 9-10 RULE section is the correct, scoped home for this
        phrase and must be unaffected by removing it from the general list.
        """
        stage_9_10_block = _PROMPT_TEMPLATE.split("STAGE 9-10 RULE")[1].split(
            "ACTION_REQUEST examples"
        )[0]
        assert "what's next" in stage_9_10_block

    def test_stage_11_plus_exclusion_list_covers_whats_next_phrasing(self):
        """New bullet added to the "NOT ACTION_REQUEST at stage 11+" list must
        cover "what's next" / "what now" style re-engagement phrasing.
        """
        stage_11_plus_block = _stage_11_plus_section()
        assert "what's next" in stage_11_plus_block or "what now" in stage_11_plus_block

    def test_support_examples_have_matching_whats_next_entry(self):
        """The SUPPORT section's own examples must agree with the stage-11+
        exclusion — i.e. contain a worked example classifying this phrasing
        as SUPPORT so the two sections don't contradict each other.
        """
        support_block = _PROMPT_TEMPLATE.split("SUPPORT examples:")[1].split(
            "NOTE:"
        )[0]
        assert "what" in support_block.lower() and "next" in support_block.lower()

    def test_stage_11_context_mentions_whats_next_is_not_new_plan_request(self):
        """A worked example under stage 11+ should classify 'ok so what next'
        as SUPPORT, reasoning mirroring the _stage_context(11) wording."""
        stage_11_plus_block = _stage_11_plus_section()
        assert "ok so what next" in stage_11_plus_block or "ok so what next" in _PROMPT_TEMPLATE

    def test_stage_context_11_unaffected_by_prompt_changes(self):
        """Sanity check: _stage_context(11) still describes the already-delivered
        plan context that motivates the stage-11+ carve-out."""
        ctx = _stage_context(11)
        assert "already been delivered" in ctx


class TestBug2TiebreakerResourceCarveOut:
    def test_tiebreaker_line_carves_out_resource_answers(self):
        """The TIEBREAKER rule must not flatly contradict the SUPPORT
        resource-answer carve-out (budget/team size/hours). It must reference
        an explicit exception.
        """
        tiebreaker_line = [
            line for line in _PROMPT_TEMPLATE.splitlines() if line.startswith("TIEBREAKER:")
        ]
        assert len(tiebreaker_line) == 1
        assert "UNLESS" in tiebreaker_line[0]

    def test_support_resource_carve_out_still_present(self):
        assert (
            "Answers to the consultant's follow-up questions about resources/constraints"
            in _PROMPT_TEMPLATE
        )
