"""
backend/services/ai_service.py
Bridge between the existing core.py AI pipeline and the FastAPI layer.

GENERATION STRATEGY (in priority order):
1. Gemini API  — high-quality LLM-generated MCQs via Google's free API
2. Template     — basic fallback if the API key is missing or the call fails

CONCEPT SELECTION STRATEGY (KG-guided):
- Uses the Knowledge Graph to traverse from foundational concepts (high
  degree) to dependent concepts (low degree).
- Integrates BKT mastery state: weak concepts (p_know < 0.4) and their
  KG neighbours are prioritised; strong concepts (p_know > 0.7) are
  deprioritised unless nothing weaker remains.

DISTRACTOR STRATEGY (KG-based):
- For each question, the concept's KG neighbours are passed to Gemini
  so it generates plausible distractors from related — but distinct —
  dental concepts rather than random ones.
"""
from __future__ import annotations

import os
import re
import json
import logging
import random
from pathlib import Path
from typing import Dict, List, Optional, Any
from backend.services.supabase_service import supabase

logger = logging.getLogger("dentalquest.ai_service")

# ---------------------------------------------------------------------------
# Gemini API client (lazy init)
# ---------------------------------------------------------------------------
_gemini_client = None


def _get_gemini_client():
    """Lazily initialise and return the Gemini client."""
    global _gemini_client
    if _gemini_client is not None:
        return _gemini_client

    # Load the key from environment
    from dotenv import load_dotenv
    env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(env_path)

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        logger.warning("GEMINI_API_KEY not set — will use template fallback.")
        return None

    try:
        from google import genai
        _gemini_client = genai.Client(api_key=api_key)
        logger.info("Gemini client initialised successfully.")
        return _gemini_client
    except Exception as exc:
        logger.error("Failed to initialise Gemini client: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Knowledge Graph helpers
# ---------------------------------------------------------------------------
def _get_knowledge_graph():
    """Return the networkx KG from the ModelManager singleton."""
    mm = ModelManager()
    if not mm.is_ready:
        mm.initialize()
    return mm.system.get("kg")


def _get_chapter_nodes(kg, chapter_slug: str) -> List[str]:
    """Return all concept names (nodes) that belong to the given chapter."""
    if kg is None:
        return []
    return [
        node for node, attrs in kg.nodes(data=True)
        if attrs.get("chapter", "").lower() == chapter_slug.lower()
    ]


def _get_kg_neighbours(kg, concept_name: str) -> List[str]:
    """Return the names of all direct neighbours of a concept in the KG.

    Returns an empty list if the concept is not in the graph.
    """
    if kg is None or concept_name not in kg:
        return []
    return list(kg.neighbors(concept_name))


def _select_concepts_kg_guided(
    chapter_slug: str,
    all_concepts: List[dict],
    user_id: Optional[str],
    num_questions: int,
) -> List[dict]:
    """Select and order concepts using the Knowledge Graph + BKT state.

    Selection strategy:
    1. Identify foundational concepts (highest degree in the chapter sub-graph).
    2. Fetch BKT mastery for the user. Split concepts into weak/medium/strong.
    3. Prioritise weak concepts and their KG neighbours.
    4. Fill remaining slots by traversing from foundational → dependent.
    5. If no BKT state exists (first quiz), use pure graph traversal.

    Returns an ordered list of concept dicts (max ``num_questions`` items).
    """
    kg = _get_knowledge_graph()

    # Build a name → concept dict for fast lookup
    concept_by_name: Dict[str, dict] = {}
    for c in all_concepts:
        name = c.get("name") or c.get("concept", "")
        concept_by_name[name] = c

    # If no KG available, fall back to random
    if kg is None:
        logger.warning("Knowledge Graph unavailable — falling back to random selection.")
        return random.sample(all_concepts, min(num_questions, len(all_concepts)))

    # --- Step 1: Get chapter nodes and their degrees ---
    chapter_nodes = _get_chapter_nodes(kg, chapter_slug)
    if not chapter_nodes:
        logger.warning("No KG nodes for chapter '%s' — falling back to random.", chapter_slug)
        return random.sample(all_concepts, min(num_questions, len(all_concepts)))

    # Sort by degree (descending) — foundational concepts first
    node_degrees = [(node, kg.degree(node)) for node in chapter_nodes]
    node_degrees.sort(key=lambda x: x[1], reverse=True)

    # --- Step 2: Fetch BKT state for this user ---
    bkt_map: Dict[str, float] = {}  # concept_name → p_know
    has_bkt_data = False

    if user_id:
        try:
            # Get concept IDs for this chapter
            concept_ids = {c.get("id"): c.get("name") for c in all_concepts if c.get("id")}
            if concept_ids:
                bkt_res = (
                    supabase.table("bkt_state")
                    .select("concept_id, p_know")
                    .eq("user_id", user_id)
                    .in_("concept_id", list(concept_ids.keys()))
                    .execute()
                )
                for row in (bkt_res.data or []):
                    name = concept_ids.get(row["concept_id"])
                    if name:
                        bkt_map[name] = row["p_know"]
                        has_bkt_data = True
        except Exception as exc:
            logger.warning("Failed to fetch BKT state: %s", exc)

    # --- Step 3: Classify concepts ---
    weak: List[str] = []     # p_know < 0.4
    medium: List[str] = []   # 0.4 <= p_know <= 0.7
    strong: List[str] = []   # p_know > 0.7
    unvisited: List[str] = []  # no BKT record

    for node, _ in node_degrees:
        if node not in concept_by_name:
            continue
        if node in bkt_map:
            p = bkt_map[node]
            if p < 0.4:
                weak.append(node)
            elif p > 0.7:
                strong.append(node)
            else:
                medium.append(node)
        else:
            unvisited.append(node)

    # --- Step 4: Build the ordered selection list ---
    selected_names: List[str] = []
    seen = set()

    def _add(name: str):
        if name in seen or name not in concept_by_name:
            return
        seen.add(name)
        selected_names.append(name)

    if has_bkt_data:
        # Priority 1: Weak concepts and their KG neighbours
        for name in weak:
            _add(name)
            for neighbour in _get_kg_neighbours(kg, name):
                if neighbour in concept_by_name and neighbour not in bkt_map:
                    _add(neighbour)  # unvisited neighbour of weak concept
                elif neighbour in concept_by_name and bkt_map.get(neighbour, 1.0) < 0.7:
                    _add(neighbour)
            if len(selected_names) >= num_questions:
                break

        # Priority 2: Medium concepts
        for name in medium:
            _add(name)
            if len(selected_names) >= num_questions:
                break

        # Priority 3: Unvisited concepts (graph order — foundational first)
        for name in unvisited:
            _add(name)
            if len(selected_names) >= num_questions:
                break

        # Priority 4: Strong concepts (only if slots remain)
        for name in strong:
            _add(name)
            if len(selected_names) >= num_questions:
                break
    else:
        # First quiz — pure graph traversal from foundational to dependent
        logger.info("No BKT state found — using pure KG traversal for concept order.")
        for node, _ in node_degrees:
            _add(node)
            if len(selected_names) >= num_questions:
                break

    # Trim to requested count
    selected_names = selected_names[:num_questions]

    # Convert back to concept dicts
    return [concept_by_name[name] for name in selected_names]


# ---------------------------------------------------------------------------
# Gemini-based MCQ generator (with KG-distractor hints)
# ---------------------------------------------------------------------------
def _generate_gemini_question(
    concept_name: str,
    context: str,
    all_concepts: list,
    kg_neighbours: List[str],
) -> Optional[dict]:
    """Call Gemini API to generate a single high-quality MCQ.

    If ``kg_neighbours`` is non-empty, the prompt instructs Gemini to base
    its three incorrect options on those closely related concepts.

    Returns a dict with keys: question, options, correct_answer, explanation,
    concept_name, kg_neighbours — or None if the call fails.
    """
    client = _get_gemini_client()
    if client is None:
        return None

    # Build distractor guidance from KG neighbours
    if kg_neighbours:
        neighbour_list = ", ".join(kg_neighbours[:5])  # cap at 5
        distractor_instruction = (
            f"\n\nDistractor guidance: The correct answer is based on \"{concept_name}\". "
            f"The following are closely related concepts from the same chapter that should "
            f"be used as the basis for your three incorrect answer options: {neighbour_list}. "
            f"Make the distractors plausible but clearly distinguishable from the correct "
            f"answer to an informed student."
        )
    else:
        distractor_instruction = ""

    prompt = f"""You are an expert dental radiology professor creating exam questions.

Generate ONE multiple-choice question for a dental student about the concept: "{concept_name}"

Base the question ONLY on this context:
\"\"\"{context}\"\"\"{distractor_instruction}

Requirements:
- The question should test understanding, not just recall
- All 4 options should be plausible to a student
- Include a brief 1-2 sentence explanation of why the correct answer is right

Respond in this EXACT JSON format and nothing else:
{{
  "question": "Your question here?",
  "options": {{
    "A": "First option",
    "B": "Second option",
    "C": "Third option",
    "D": "Fourth option"
  }},
  "correct_answer": "B",
  "explanation": "Brief explanation of the correct answer."
}}"""

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=prompt,
        )

        # Extract the text from the response
        raw_text = response.text.strip()

        # Strip markdown code fences if present (```json ... ```)
        if raw_text.startswith("```"):
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
            raw_text = re.sub(r"\s*```$", "", raw_text)

        # Parse the JSON
        data = json.loads(raw_text)

        # Validate required fields
        if not all(k in data for k in ("question", "options", "correct_answer")):
            logger.warning("Gemini response missing required fields.")
            return None

        correct = data["correct_answer"].upper()
        if correct not in ("A", "B", "C", "D"):
            logger.warning("Gemini returned invalid correct_answer: %s", correct)
            return None

        return {
            "question": data["question"],
            "options": data["options"],
            "correct_answer": correct,
            "explanation": data.get("explanation", context[:200]),
            "concept_name": concept_name,
            "kg_neighbours": kg_neighbours,
        }

    except json.JSONDecodeError as exc:
        logger.warning("Gemini returned invalid JSON: %s", exc)
        return None
    except Exception as exc:
        logger.warning("Gemini API call failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Robust MCQ parser (kept for potential future local-model use)
# ---------------------------------------------------------------------------
def parse_mcq_output(raw_text: str) -> dict:
    """Extract the correct-answer letter from free-form LLM output."""
    patterns = [
        r'ANS[WER]*[\s:\.]+([A-D])',
        r'[Cc]orrect\s+[Aa]nswer[\s:\.]+([A-D])',
        r'[Aa]nswer[\s:\.]+([A-D])',
        r'[Tt]he\s+answer\s+is[\s:\.]+([A-D])',
        r'^\s*([A-D])[\.|)]\s+is\s+correct',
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
# Template-based fallback question generator (when Gemini is unavailable)
# ---------------------------------------------------------------------------
def _generate_fallback_question(
    concept_name: str,
    explanation: str,
    all_concepts: list,
    kg_neighbours: List[str],
) -> dict:
    """Build a reasonable MCQ from concept data without an LLM.

    If ``kg_neighbours`` are provided, distractors are drawn from them
    first before falling back to random concepts.
    """
    # Truncate explanation to first 2 sentences for the question stem
    sentences = re.split(r'(?<=[.!?])\s+', explanation)
    if len(sentences) >= 2:
        question = f"Regarding {concept_name}, which of the following statements is correct?"
        correct_option = sentences[0][:120] + ("…" if len(sentences[0]) > 120 else "")
    else:
        question = f"Which of the following best describes {concept_name}?"
        correct_option = explanation[:120] + ("…" if len(explanation) > 120 else "")

    # Pick distractors — prefer KG neighbours for plausible wrong answers
    distractor_pool = []

    # First: use KG-neighbour explanations
    if kg_neighbours:
        for c in all_concepts:
            cname = c.get("name", c.get("concept", ""))
            if cname in kg_neighbours and cname != concept_name:
                expl = c.get("explanation", "")
                if expl:
                    distractor_pool.append(expl[:120] + ("…" if len(expl) > 120 else ""))

    # Fill remaining slots from other concepts
    other_concepts = [
        c for c in all_concepts
        if c.get("name", c.get("concept", "")) != concept_name
        and c.get("name", c.get("concept", "")) not in kg_neighbours
    ]
    if other_concepts:
        sampled = random.sample(other_concepts, min(3 - len(distractor_pool), len(other_concepts)))
        for s in sampled:
            expl = s.get("explanation", "")
            distractor_pool.append(expl[:120] + ("…" if len(expl) > 120 else ""))

    distractors = distractor_pool[:3]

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
        "kg_neighbours": kg_neighbours,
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


def generate_questions(
    chapter_slug: str,
    num_questions: int = 10,
    user_id: Optional[str] = None,
) -> List[dict]:
    """Generate MCQs for the given chapter.

    Pipeline:
    1. Select concepts via KG-guided traversal weighted by BKT mastery.
    2. For each concept, retrieve RAG context via BioBERT + FAISS.
    3. Query KG for direct neighbours (used for distractor guidance).
    4. Generate question via Gemini (with KG-distractor hints) or fallback.
    5. Store kg_neighbours in each question dict for session analytics.
    """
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

    # ── Change 1: KG-guided concept selection ──
    kg = _get_knowledge_graph()
    selected = _select_concepts_kg_guided(chapter_slug, all_concepts, user_id, num_questions)

    logger.info(
        "KG-guided selection for '%s': %s",
        chapter_slug,
        [c.get("name", c.get("concept")) for c in selected],
    )

    final_questions: List[dict] = []

    for entry in selected:
        concept_name = entry.get("name") or entry.get("concept")
        explanation = entry.get("explanation", "")

        # ── Change 2: Get KG neighbours for distractor guidance ──
        kg_neighbours = _get_kg_neighbours(kg, concept_name)

        # Retrieve relevant context using RAG
        indices = retriever.retrieve(concept_name, top_k=3)
        idx_list = [i for i, score in indices]
        rag_context = retriever.get_context(idx_list)
        context = rag_context if rag_context else explanation

        # Strategy 1: Try Gemini (with KG-distractor hints)
        q = _generate_gemini_question(concept_name, context, all_concepts, kg_neighbours)

        if q is not None:
            logger.info("Gemini generated question for concept: %s", concept_name)
            final_questions.append(q)
        else:
            # Strategy 2: Template fallback (also KG-aware)
            logger.info("Using template fallback for concept: %s", concept_name)
            q = _generate_fallback_question(concept_name, explanation, all_concepts, kg_neighbours)
            final_questions.append(q)

        if len(final_questions) >= num_questions:
            break

    return final_questions
