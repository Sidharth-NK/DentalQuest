"""
backend/services/ai_service.py
Bridge between the existing core.py AI pipeline and the FastAPI layer.

Exposes:
    - ModelManager    (singleton — initialised once in the lifespan handler)
    - get_retriever   (cached per chapter slug)
    - generate_questions
    - parse_mcq_output (robust multi-pattern MCQ answer parser)
"""
from __future__ import annotations

import re
import logging
from typing import Dict, List, Optional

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
    """Lazy singleton that wraps the heavy core.py initialisation.

    Call ``ModelManager().initialize()`` once during the FastAPI lifespan
    startup so MedGemma and the FAISS index are warm before the first
    request arrives.
    """

    _instance: Optional["ModelManager"] = None
    _initialized: bool = False

    def __new__(cls) -> "ModelManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    # -- public API --------------------------------------------------------

    def initialize(self) -> None:
        """Trigger the expensive imports and model loads from core.py."""
        if self._initialized:
            logger.info("ModelManager already initialised — skipping.")
            return

        logger.info("ModelManager: importing core pipeline …")
        from backend.core.core import init_system  # heavy import

        self._system = init_system()
        self._retrievers: Dict[str, object] = {}  # chapter_slug -> Retriever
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
    """Return a Retriever for *chapter_slug*, cached after first build.

    If a chapter-specific FAISS index exists it is loaded; otherwise we
    fall back to the global retriever built from all JSON files.
    """
    mm = ModelManager()
    if not mm.is_ready:
        mm.initialize()

    # Return cached retriever if available
    if chapter_slug in mm._retrievers:
        return mm._retrievers[chapter_slug]

    # Try to build a chapter-specific retriever
    from backend.core.core import Retriever, build_flat_kb, load_all_jsons

    system = mm.system
    kb = system["kb"]

    # Filter KB entries whose chapter field matches the slug
    chapter_kb = [e for e in kb if e.get("chapter", "").lower() == chapter_slug.lower()]

    if chapter_kb:
        retriever = Retriever(chapter_kb)
    else:
        # Fall back to the global retriever
        logger.warning("No KB entries for chapter '%s' — using global retriever.", chapter_slug)
        retriever = system["retriever"]

    mm._retrievers[chapter_slug] = retriever
    return retriever


def generate_questions(chapter_slug: str, num_questions: int = 10) -> List[dict]:
    """Generate *num_questions* MCQs for the given chapter.

    Uses the chapter retriever to find relevant concepts, then calls
    ``generate_mcq_from_context`` for each.  On a parse failure the
    generation is retried once.
    """
    from backend.core.core import generate_mcq_from_context

    retriever = get_retriever(chapter_slug)
    kb = retriever.kb

    if not kb:
        logger.warning("Empty KB for chapter '%s' — cannot generate questions.", chapter_slug)
        return []

    import random
    selected = random.sample(kb, min(num_questions, len(kb)))

    questions: List[dict] = []
    for entry in selected:
        concept = entry["concept"]
        context = entry["explanation"]

        # First attempt
        raw = generate_mcq_from_context(concept, context)
        parsed = parse_mcq_output(raw.get("question", "") + " " + str(raw))

        # Retry once on parse failure
        if not parsed["parsed"]:
            logger.info("Retrying MCQ generation for concept: %s", concept)
            raw = generate_mcq_from_context(concept, context)
            parsed = parse_mcq_output(raw.get("question", "") + " " + str(raw))

        options = raw.get("options", ["A", "B", "C", "D"])
        option_dict = {
            "A": options[0] if len(options) > 0 else "",
            "B": options[1] if len(options) > 1 else "",
            "C": options[2] if len(options) > 2 else "",
            "D": options[3] if len(options) > 3 else "",
        }

        questions.append({
            "question": raw.get("question", f"Question about {concept}"),
            "options": option_dict,
            "correct_answer": parsed["answer"] or raw.get("answer", "A"),
            "explanation": context,
            "concept_name": concept,
        })

    return questions
