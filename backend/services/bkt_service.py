"""
backend/services/bkt_service.py
Bayesian Knowledge Tracing — persistent version backed by Supabase.

The in-memory BayesianKT class in core.py is NOT used here.
All state is read from / written to the ``bkt_state`` table so it
survives server restarts and is per-user.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from backend.services.supabase_service import supabase

logger = logging.getLogger("dentalquest.bkt")

# ── Default BKT hyper-parameters (match the table defaults) ──────────────
_DEFAULTS = {
    "p_know": 0.3,
    "p_learn": 0.1,
    "p_guess": 0.2,
    "p_slip": 0.1,
}


# ── Pure BKT math ────────────────────────────────────────────────────────
def apply_bkt_update(state: dict, is_correct: bool) -> dict:
    """Apply one Bayesian Knowledge Tracing update step.

    Mutates *state* in-place and returns it for convenience.
    """
    p_know = state["p_know"]
    p_learn = state["p_learn"]
    p_guess = state["p_guess"]
    p_slip = state["p_slip"]

    if is_correct:
        p_correct_given_know = 1 - p_slip
        p_correct_given_not_know = p_guess
    else:
        p_correct_given_know = p_slip
        p_correct_given_not_know = 1 - p_guess

    # Bayes update
    numerator = p_correct_given_know * p_know
    denominator = numerator + p_correct_given_not_know * (1 - p_know)
    p_know_given_response = numerator / denominator

    # Learning opportunity
    p_know_new = p_know_given_response + (1 - p_know_given_response) * p_learn

    state["p_know"] = round(p_know_new, 4)
    return state


# ── Public API ───────────────────────────────────────────────────────────
def get_bkt_state(user_id: str, concept_id: str) -> dict:
    """Fetch the current BKT state for a (user, concept) pair.

    If no row exists yet, returns the default hyper-parameters.
    """
    if supabase is None:
        logger.warning("Supabase not configured — returning BKT defaults.")
        return dict(_DEFAULTS)

    try:
        response = (
            supabase.table("bkt_state")
            .select("p_know, p_learn, p_guess, p_slip")
            .eq("user_id", user_id)
            .eq("concept_id", concept_id)
            .maybe_single()
            .execute()
        )

        if response.data:
            return {
                "p_know": response.data["p_know"],
                "p_learn": response.data["p_learn"],
                "p_guess": response.data["p_guess"],
                "p_slip": response.data["p_slip"],
            }
    except Exception as exc:
        logger.error("Failed to read bkt_state: %s", exc)

    return dict(_DEFAULTS)


def update_bkt_state(user_id: str, concept_id: str, is_correct: bool) -> dict:
    """Run one BKT update and persist the new state to Supabase.

    1. Fetch current state (or defaults).
    2. Apply the Bayes update.
    3. Upsert back to the ``bkt_state`` table.
    4. Return the updated state dict (callers mainly need ``p_know``).
    """
    state = get_bkt_state(user_id, concept_id)
    state = apply_bkt_update(state, is_correct)

    if supabase is None:
        logger.warning("Supabase not configured — BKT state not persisted.")
        return state

    try:
        supabase.table("bkt_state").upsert(
            {
                "user_id": user_id,
                "concept_id": concept_id,
                "p_know": state["p_know"],
                "p_learn": state["p_learn"],
                "p_guess": state["p_guess"],
                "p_slip": state["p_slip"],
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="user_id,concept_id",
        ).execute()
    except Exception as exc:
        logger.error("Failed to upsert bkt_state: %s", exc)

    return state
