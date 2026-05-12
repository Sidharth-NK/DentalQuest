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

    # Filter KB entries for this chapter
    chapter_kb = [e for e in kb if e.get("chapter", "").lower() == chapter_slug.lower()]

    if chapter_kb:
        retriever = Retriever(chapter_kb)
    else:
        logger.warning("No KB entries for chapter '%s' — using global retriever.", chapter_slug)
        retriever = system["retriever"]

    mm._retrievers[chapter_slug] = retriever
    return retriever


def generate_questions(chapter_slug: str, num_questions: int = 10) -> List[dict]:
    """Generate MCQs for the given chapter using RAG."""
    from backend.core.core import generate_mcq_from_context

    retriever = get_retriever(chapter_slug)
    kb = retriever.kb

    if not kb:
        return []

    # Get all concepts for this chapter from Supabase to pick from
    concepts_res = supabase.table("concepts") \
        .select("id, name, explanation, chapters!inner(slug)") \
        .eq("chapters.slug", chapter_slug) \
        .execute()
    
    chapter_concepts = concepts_res.data
    if not chapter_concepts:
        logger.warning("No concepts found in Supabase for chapter %s", chapter_slug)
        # Fallback to KB if DB query fails or is empty
        selected_concepts = random.sample(kb, min(num_questions, len(kb)))
    else:
        selected_concepts = random.sample(chapter_concepts, min(num_questions, len(chapter_concepts)))

    final_questions: List[dict] = []
    
    for concept_entry in selected_concepts:
        concept_name = concept_entry.get("name") or concept_entry.get("concept")
        base_explanation = concept_entry.get("explanation")
        
        # 1. Retrieve top-3 similar context chunks
        indices = retriever.retrieve(concept_name, top_k=3)
        # Convert list of (index, score) to list of indices
        idx_list = [i for i, score in indices]
        rag_context = retriever.get_context(idx_list)
        
        # Use RAG context if found, otherwise fallback to base explanation
        context = rag_context if rag_context else base_explanation

        # 2. Call generator
        def attempt_gen(extra_instr=""):
            raw = generate_mcq_from_context(concept_name, context + "\n" + extra_instr)
            # Combine question and options for parsing if needed
            full_text = f"{raw.get('question', '')} {raw.get('options', '')} {raw.get('answer', '')}"
            parsed = parse_mcq_output(full_text)
            return raw, parsed

        raw, parsed = attempt_gen()

        # 3. Retry once with slightly modified prompt if parsing fails
        if not parsed["parsed"]:
            logger.info("Parse failed for %s, retrying with explicit format instruction...", concept_name)
            raw, parsed = attempt_gen(extra_instr="Format your answer as: ANS: A")

        if not parsed["parsed"]:
            logger.warning("Generation failed twice for %s, skipping.", concept_name)
            continue

        options = raw.get("options", ["A", "B", "C", "D"])
        # Ensure we have 4 options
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
            "correct_answer": parsed["answer"],
            "explanation": base_explanation, # Use the specific explanation for the concept as feedback
            "concept_name": concept_name,
        })

        if len(final_questions) >= num_questions:
            break

    return final_questions
