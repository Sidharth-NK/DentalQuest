"""
backend/services/ai_service.py
Bridge between the existing core.py AI pipeline and the FastAPI layer.
"""
from __future__ import annotations

import re
import logging
import random
from typing import Dict, List, Optional, Any
from backend.services.supabase_service import supabase

logger = logging.getLogger("dentalquest.ai_service")

# ---------------------------------------------------------------------------
# Robust MCQ parser
# ---------------------------------------------------------------------------
def parse_mcq_output(raw_text: str) -> dict:
    """Extract the correct-answer letter from free-form LLM output."""
    patterns = [
        r'ANS[WER]*[\s:\.]+([A-D])',
        r'[Cc]orrect\s+[Aa]nswer[\s:\.]+([A-D])',
        r'[Aa]nswer[\s:\.]+([A-D])',
        r'[Tt]he\s+answer\s+is[\s:\.]+([A-D])',
        r'^\s*([A-D])[\.|\)]\s+is\s+correct',
    ]
    for pattern in patterns:
        match = re.search(pattern, raw_text, re.MULTILINE)
        if match:
            return {"answer": match.group(1).upper(), "parsed": True}
    return {"answer": None, "parsed": False}


# ---------------------------------------------------------------------------
# ModelManager singleton
# ---------------------------------------------------------------------------
class ModelManager:
    """Lazy singleton that wraps the heavy core.py initialisation."""

    _instance: Optional["ModelManager"] = None
    _initialized: bool = False

    def __new__(cls) -> "ModelManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def initialize(self) -> None:
        """Trigger the expensive imports and model loads from core.py."""
        if self._initialized:
            return

        logger.info("ModelManager: importing core pipeline …")
        from backend.core.core import init_system
        self._system = init_system()
        self._retrievers: Dict[str, Any] = {}
        self._initialized = True
        logger.info("ModelManager: initialisation complete.")

    @property
    def system(self) -> dict:
        if not self._initialized:
            self.initialize()
        return self._system

    @property
    def is_ready(self) -> bool:
        return self._initialized


# ---------------------------------------------------------------------------
# Template-based fallback question generator (when MedGemma is offline)
# ---------------------------------------------------------------------------
def _generate_fallback_question(concept_name: str, explanation: str, all_concepts: list) -> dict:
    """Build a reasonable MCQ from concept data without an LLM."""
    # Truncate explanation to first 2 sentences for the question stem
    sentences = re.split(r'(?<=[.!?])\s+', explanation)
    if len(sentences) >= 2:
        # Use a fill-in-the-blank style
        key_sentence = sentences[0]
        question = f"Regarding {concept_name}, which of the following statements is correct?"
        correct_option = sentences[0][:120] + ("…" if len(sentences[0]) > 120 else "")
    else:
        question = f"Which of the following best describes {concept_name}?"
        correct_option = explanation[:120] + ("…" if len(explanation) > 120 else "")

    # Pick 3 distractor explanations from other concepts
    other_concepts = [c for c in all_concepts if c.get("name", c.get("concept", "")) != concept_name]
    distractors = []
    if other_concepts:
        sampled = random.sample(other_concepts, min(3, len(other_concepts)))
        for s in sampled:
            expl = s.get("explanation", "")
            distractors.append(expl[:120] + ("…" if len(expl) > 120 else ""))

    # Pad if needed
    while len(distractors) < 3:
        distractors.append("None of the above")

    # Shuffle options and track correct answer
    options = [correct_option] + distractors[:3]
    correct_idx = 0
    combined = list(enumerate(options))
    random.shuffle(combined)

    labels = ["A", "B", "C", "D"]
    option_dict = {}
    correct_letter = "A"
    for i, (orig_idx, text) in enumerate(combined):
        option_dict[labels[i]] = text
        if orig_idx == correct_idx:
            correct_letter = labels[i]

    return {
        "question": question,
        "options": option_dict,
        "correct_answer": correct_letter,
        "explanation": explanation,
        "concept_name": concept_name,
    }


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def get_retriever(chapter_slug: str):
    """Return a chapter-specific Retriever."""
    mm = ModelManager()
    if not mm.is_ready:
        mm.initialize()

    if chapter_slug in mm._retrievers:
        return mm._retrievers[chapter_slug]

    from backend.core.core import Retriever
    system = mm.system
    kb = system["kb"]

    chapter_kb = [e for e in kb if e.get("chapter", "").lower() == chapter_slug.lower()]

    if chapter_kb:
        retriever = Retriever(chapter_kb)
    else:
        logger.warning("No KB entries for '%s' — using global retriever.", chapter_slug)
        retriever = system["retriever"]

    mm._retrievers[chapter_slug] = retriever
    return retriever


def generate_questions(chapter_slug: str, num_questions: int = 10) -> List[dict]:
    """Generate MCQs for the given chapter using RAG + LLM or fallback."""
    from backend.core.core import generate_mcq_from_context, GENERATOR_AVAILABLE

    retriever = get_retriever(chapter_slug)
    kb = retriever.kb

    if not kb:
        return []

    # Get concepts from Supabase for this chapter
    ch_res = supabase.table("chapters").select("id").eq("slug", chapter_slug).single().execute()
    chapter_id = ch_res.data["id"] if ch_res.data else None

    all_concepts = []
    if chapter_id:
        concepts_res = supabase.table("concepts").select("id, name, explanation").eq("chapter_id", chapter_id).execute()
        all_concepts = concepts_res.data or []

    # Use KB entries if Supabase query returns empty
    if not all_concepts:
        all_concepts = [{"name": e["concept"], "explanation": e["explanation"]} for e in kb]

    selected = random.sample(all_concepts, min(num_questions, len(all_concepts)))
    final_questions: List[dict] = []

    for entry in selected:
        concept_name = entry.get("name") or entry.get("concept")
        explanation = entry.get("explanation", "")

        if not GENERATOR_AVAILABLE:
            # Fallback: generate from template
            q = _generate_fallback_question(concept_name, explanation, all_concepts)
            final_questions.append(q)
            continue

        # LLM path: retrieve context and generate
        indices = retriever.retrieve(concept_name, top_k=3)
        idx_list = [i for i, score in indices]
        rag_context = retriever.get_context(idx_list)
        context = rag_context if rag_context else explanation

        raw = generate_mcq_from_context(concept_name, context)

        # Try to get answer from the raw dict first, then parse
        answer = raw.get("answer")
        if answer and len(answer) == 1 and answer in "ABCD":
            correct_answer = answer
        else:
            full_text = f"{raw.get('question', '')} ANS: {raw.get('answer', '')}"
            parsed = parse_mcq_output(full_text)
            if not parsed["parsed"]:
                # Retry
                raw = generate_mcq_from_context(concept_name, context + "\nFormat your answer as: ANS: A")
                answer = raw.get("answer")
                if answer and len(answer) == 1 and answer in "ABCD":
                    correct_answer = answer
                else:
                    parsed = parse_mcq_output(f"{raw.get('question', '')} ANS: {raw.get('answer', '')}")
                    if not parsed["parsed"]:
                        # Use fallback
                        q = _generate_fallback_question(concept_name, explanation, all_concepts)
                        final_questions.append(q)
                        continue
                    correct_answer = parsed["answer"]
            else:
                correct_answer = parsed["answer"]

        options = raw.get("options", ["N/A", "N/A", "N/A", "N/A"])
        if len(options) < 4:
            options = (options + ["N/A"] * 4)[:4]

        final_questions.append({
            "question": raw.get("question", f"Question about {concept_name}"),
            "options": {
                "A": options[0],
                "B": options[1],
                "C": options[2],
                "D": options[3],
            },
            "correct_answer": correct_answer,
            "explanation": explanation,
            "concept_name": concept_name,
        })

        if len(final_questions) >= num_questions:
            break

    return final_questions
