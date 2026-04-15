"""
src/core.py
Core backend of the DentalQuest system.

PRODUCTION CHANGES FROM PROTOTYPE:
  - MedGemma model is no longer loaded at import time. It is lazy-loaded on
    first use via the ModelManager singleton. This prevents OOM crashes when
    multiple server workers start simultaneously.
  - All print() calls replaced with the standard `logging` module.
  - init_system() is now a module-level singleton. The KB/KG/Retriever are
    built once and reused across all requests.
  - generate_mcq_from_context() regex parsing is now non-crashing.
  - generate_formatted_answer() now has proper error handling.
  - Jaccard threshold in build_knowledge_graph raised from > 0.0 to >= 0.25
    to prevent a near-complete dense graph.
  - All configuration now read from src.config.settings instead of
    scattered os.getenv() calls throughout this file.
"""
import os
import json
import glob
import logging
import re
import numpy as np
import networkx as nx
import torch
from typing import List, Dict, Any, Tuple, Optional

# ---------------------------------------------------------------------------
# Configuration — single import, no scattered os.getenv() here
# ---------------------------------------------------------------------------
# WHY: We import from src.config instead of calling os.getenv() directly.
# This means:
#   1. All env-var reading happens in ONE place (config.py).
#   2. Validation already ran before this line — if config is broken,
#      the process would have already exited. So here, settings is SAFE.
#   3. Adding a new config variable = change config.py only, not every file.
from src.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config — all values come from settings, not from os.getenv()
# ---------------------------------------------------------------------------
# These are module-level aliases for convenience inside this file.
# The real values live in src/config.py.
EMBED_MODEL_NAME = "dmis-lab/biobert-base-cased-v1.1"
LLM_MODEL_ID     = "google/medgemma-4b-it"

# ---------------------------------------------------------------------------
# Optional dependency checks
# ---------------------------------------------------------------------------
try:
    from sentence_transformers import SentenceTransformer
    S2_AVAILABLE = True
except ImportError:
    S2_AVAILABLE = False
    logger.warning("sentence_transformers not found. Will use TF-IDF fallback.")

try:
    import faiss
    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False
    logger.warning("faiss not found. Will use numpy cosine similarity search.")

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    logger.error("scikit-learn not found. TF-IDF fallback unavailable.")


# ---------------------------------------------------------------------------
# ModelManager — Lazy-loading Singleton for MedGemma
# ---------------------------------------------------------------------------
# WHY A SINGLETON?
# A singleton is a class that only ever creates one instance of itself.
# The first time you call ModelManager.get(), it loads the model (slow, ~30s).
# Every time after that, it immediately returns the already-loaded model.
#
# WHY LAZY LOADING?
# "Lazy" means we don't load the model at Python import time. We wait until
# the first actual request needs it. This means:
#   - The server starts up in seconds (not minutes)
#   - Only one worker loads the model (not all workers simultaneously)
#   - If MedGemma is unavailable, the server still starts and TF-IDF works
#
# In Phase 2, when we add the task queue (Celery), this class moves into the
# worker process, not the web server process. But the interface stays the same.
class ModelManager:
    """Lazy singleton for MedGemma model and processor."""

    _instance = None       # Holds the single ModelManager object once created
    _model = None          # Holds the loaded model
    _processor = None      # Holds the loaded tokenizer/processor
    _available = None      # None = not yet checked; True/False = checked

    @classmethod
    def get(cls) -> "ModelManager":
        """
        Returns the singleton instance, creating it on first call.
        Thread-safe for single-process servers. If you move to a multi-threaded
        server in Phase 2, add a threading.Lock() here.
        """
        if cls._instance is None:
            cls._instance = cls()
            cls._instance._load()
        return cls._instance

    def _load(self):
        """Actually loads MedGemma. Called exactly once."""
        if not settings.HF_TOKEN:
            logger.warning("HF_TOKEN not set — MedGemma disabled.")
            self._available = False
            return

        try:
            from transformers import (
                AutoModelForImageTextToText,
                AutoProcessor,
                BitsAndBytesConfig,
            )

            logger.info("Loading MedGemma model (this takes ~30s on first boot)...")
            device = "cuda" if torch.cuda.is_available() else "cpu"
            logger.info(f"Inference device: {device}")

            model_kwargs: Dict[str, Any] = {"device_map": "auto"} if device == "cuda" else {}
            if device == "cuda":
                model_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True)

            self._model = AutoModelForImageTextToText.from_pretrained(
                LLM_MODEL_ID, token=settings.HF_TOKEN, **model_kwargs
            )
            self._processor = AutoProcessor.from_pretrained(LLM_MODEL_ID, token=settings.HF_TOKEN)
            self._available = True
            logger.info("MedGemma loaded successfully.")

        except Exception as e:
            self._available = False
            logger.error(f"MedGemma failed to load: {e}", exc_info=True)

    @property
    def available(self) -> bool:
        return bool(self._available)

    @property
    def model(self):
        return self._model

    @property
    def processor(self):
        return self._processor


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------
def normalize_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def load_all_jsons(data_dir: str = "") -> List[Dict[str, Any]]:
    # Default to settings.DATA_DIR. We don't use it as the argument default
    # directly because argument defaults are evaluated at function-definition
    # time (module import), before settings is guaranteed to be ready.
    if not data_dir:
        data_dir = settings.DATA_DIR
    files = glob.glob(os.path.join(data_dir, "*.json"))
    if not files:
        logger.warning(f"No .json files found in {data_dir}")
        return []

    entries: List[Dict[str, Any]] = []
    for fp in sorted(files):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                entries.extend(data)
            elif isinstance(data, dict):
                entries.append(data)
        except Exception as e:
            logger.error(f"Failed to load {fp}: {e}")

    logger.info(f"Loaded {len(entries)} knowledge base entries from {len(files)} files.")
    return entries


def build_flat_kb(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    kb = []
    for i, e in enumerate(entries):
        concept = e.get("concept") or e.get("title") or "unknown"
        explanation = normalize_text(e.get("explanation", "") or e.get("text", ""))
        eid = e.get("id") or f"{e.get('chapter', 'X')}_{i}"
        kb.append({
            "id": eid,
            "chapter": e.get("chapter", ""),
            "concept": concept,
            "explanation": explanation,
            "keywords": e.get("keywords", []),
        })
    return kb


def build_knowledge_graph(kb: List[Dict[str, Any]]) -> nx.Graph:
    G = nx.Graph()

    for item in kb:
        G.add_node(
            item["concept"],
            id=item["id"],
            chapter=item["chapter"],
            explanation=item["explanation"],
        )

    # 1. Sequential edges (same chapter — adjacent concepts are related)
    chapter_map: Dict[str, List[str]] = {}
    for item in kb:
        chapter_map.setdefault(item["chapter"], []).append(item["concept"])

    for ch, concepts in chapter_map.items():
        if ch:
            for i in range(len(concepts) - 1):
                G.add_edge(concepts[i], concepts[i + 1], relation="same_chapter")

    # 2. Keyword overlap edges
    # WHY 0.25 threshold: see KG_JACCARD_THRESHOLD comment at top of file.
    edge_count = 0
    for i in range(len(kb)):
        for j in range(i + 1, len(kb)):
            a, b = kb[i], kb[j]
            ka = {k.lower() for k in a.get("keywords", [])}
            kb_set = {k.lower() for k in b.get("keywords", [])}

            if ka and kb_set:
                union = ka | kb_set
                jacc = len(ka & kb_set) / len(union) if union else 0.0
                if jacc >= settings.KG_JACCARD_THRESHOLD:
                    G.add_edge(
                        a["concept"], b["concept"],
                        relation="keyword_overlap",
                        weight=jacc,
                    )
                    edge_count += 1

    logger.info(
        f"Knowledge graph built: {G.number_of_nodes()} nodes, "
        f"{G.number_of_edges()} edges ({edge_count} keyword-overlap edges)."
    )
    return G


# ---------------------------------------------------------------------------
# Retriever
# ---------------------------------------------------------------------------
class Retriever:
    def __init__(self, kb: List[Dict[str, Any]]):
        self.kb = kb
        self.corpus = [normalize_text(e["explanation"]) for e in kb]
        self.use_emb = False
        self.emb_model = None
        self.emb_matrix: Optional[np.ndarray] = None
        self.tfidf_vect = None
        self.tfidf_matrix = None
        self.faiss_index = None

        if S2_AVAILABLE:
            try:
                logger.info(f"Loading sentence embedding model: {EMBED_MODEL_NAME}")
                self.emb_model = SentenceTransformer(EMBED_MODEL_NAME)
                if self.corpus:
                    self.emb_matrix = self.emb_model.encode(
                        self.corpus,
                        show_progress_bar=True,
                        normalize_embeddings=True,
                    )
                    self.use_emb = True
                    if FAISS_AVAILABLE:
                        self._build_faiss(self.emb_matrix)
            except Exception as e:
                logger.warning(f"Sentence embedding model failed to init: {e}")
                self.use_emb = False

        if not self.use_emb and SKLEARN_AVAILABLE:
            logger.info("Using TF-IDF retrieval fallback.")
            self.tfidf_vect = TfidfVectorizer(ngram_range=(1, 2), min_df=1, max_df=0.95)
            if self.corpus:
                self.tfidf_matrix = self.tfidf_vect.fit_transform(self.corpus)

    def _build_faiss(self, emb_matrix: np.ndarray):
        d = emb_matrix.shape[1]
        self.faiss_index = faiss.IndexFlatIP(d)
        self.faiss_index.add(emb_matrix.astype("float32"))
        logger.info(f"FAISS index built with {self.faiss_index.ntotal} vectors.")

    def load_gnn_embeddings(self, path: str) -> bool:
        import pickle
        try:
            with open(path, "rb") as f:
                data = pickle.load(f)
            self.emb_matrix = data["embeddings"]
            logger.info(f"Loaded GNN embeddings: shape={self.emb_matrix.shape}")
            if FAISS_AVAILABLE:
                self._build_faiss(self.emb_matrix)
            return True
        except Exception as e:
            logger.error(f"Failed to load GNN embeddings from {path}: {e}")
            return False

    def retrieve(self, query: str, top_k: int = 5) -> List[Tuple[int, float]]:
        q = normalize_text(query)

        if self.use_emb and self.emb_model is not None and self.emb_matrix is not None:
            qv = self.emb_model.encode([q], normalize_embeddings=True)
            if self.faiss_index is not None:
                D, I = self.faiss_index.search(qv.astype("float32"), top_k)
                return [(int(i), float(D[0][idx])) for idx, i in enumerate(I[0]) if i != -1]
            else:
                sims = (self.emb_matrix @ qv.T).ravel()
                idx = np.argsort(-sims)[:top_k]
                return [(int(i), float(sims[i])) for i in idx]

        elif SKLEARN_AVAILABLE and self.tfidf_matrix is not None:
            qv = self.tfidf_vect.transform([q])
            sims = cosine_similarity(self.tfidf_matrix, qv).ravel()
            idx = np.argsort(-sims)[:top_k]
            return [(int(i), float(sims[i])) for i in idx]

        return []

    def get_context(self, indices: List[int]) -> str:
        parts = []
        for i in indices:
            if 0 <= i < len(self.kb):
                parts.append(f"{self.kb[i]['concept']}: {self.kb[i]['explanation']}")
        return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Bayesian Knowledge Tracing
# ---------------------------------------------------------------------------
class BayesianKT:
    """
    Tracks per-concept mastery probability using Bayesian Knowledge Tracing.

    PROTOTYPE LIMITATION: mastery state is stored in memory only. This is
    intentional for now — it is correct and functional for a single session.
    In Phase 2 (database layer), this class will be replaced with a version
    that reads/writes mastery values from a PostgreSQL table, keyed by user_id
    and concept_id. The math here does NOT need to change.
    """

    def __init__(self, p_init: float = 0.2, p_learn: float = 0.1,
                 p_guess: float = 0.2, p_slip: float = 0.1):
        self.mastery: Dict[str, float] = {}
        self.p_init = p_init
        self.p_learn = p_learn
        self.p_guess = p_guess
        self.p_slip = p_slip

    def update(self, concept: str, correct: bool) -> float:
        p_know = self.mastery.get(concept, self.p_init)

        if correct:
            num = p_know * (1 - self.p_slip)
            den = num + (1 - p_know) * self.p_guess
        else:
            num = p_know * self.p_slip
            den = num + (1 - p_know) * (1 - self.p_guess)

        if den == 0:
            den = 1e-6

        p_posterior = num / den
        p_new = p_posterior + (1 - p_posterior) * self.p_learn
        self.mastery[concept] = float(np.clip(p_new, 0.0, 1.0))
        return self.mastery[concept]

    def get_mastery(self, concept: str) -> float:
        return self.mastery.get(concept, self.p_init)

    def weakest_concepts(self, top_n: int = 3) -> List[str]:
        if not self.mastery:
            return []
        return [c for c, _ in sorted(self.mastery.items(), key=lambda x: x[1])][:top_n]


# ---------------------------------------------------------------------------
# RAG & MCQ Generation
# ---------------------------------------------------------------------------
def generate_mcq_from_context(concept: str, context: str) -> Dict[str, Any]:
    """
    Generates one MCQ using MedGemma grounded in the provided context.

    Returns a dict with keys: question (str), options (list[str]), answer (str).
    Always returns a valid dict — never raises. On any failure, returns a
    clearly-labelled fallback so the caller can detect and log the degradation.
    """
    mm = ModelManager.get()

    if not mm.available:
        logger.warning("MCQ generation requested but MedGemma is unavailable.")
        return {
            "question": f"[Generator offline] What is {concept}?",
            "options": ["Option A", "Option B", "Option C", "Option D"],
            "answer": "Option A",
            "is_fallback": True,
        }

    prompt = f"""Generate one single, difficult, multiple-choice question for a dental student.
Base the question *only* on the provided context.
The question should be about the concept: {concept}.

Context: "{context}"

Format the output *exactly* as follows and include nothing else:
Q: [Your question]
A: [Option A]
B: [Option B]
C: [Option C]
D: [Option D]
ANS: [Correct option letter, one of A/B/C/D]
"""
    messages = [{"role": "user", "content": prompt}]

    try:
        inputs = mm.processor.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt"
        ).to(mm.model.device)
        input_len = inputs["input_ids"].shape[-1]

        with torch.no_grad():
            out = mm.model.generate(**inputs, max_new_tokens=250)

        text = mm.processor.decode(out[0][input_len:], skip_special_tokens=True)
        logger.debug(f"Raw MCQ output for concept '{concept}':\n{text}")

        # Non-crashing regex parsing
        # WHY: re.search returns None if the pattern isn't found. Calling
        # .group(1) on None raises AttributeError. We check for None first
        # and fall back gracefully.
        #
        # BUG FIX — re.MULTILINE:
        # MedGemma's output is a multi-line string, e.g.:
        #   Q: What is ...
        #   A: Option one
        #   B: Option two
        # Without re.MULTILINE, the ^ anchor only matches the start of the
        # ENTIRE string, not the start of each line. So ^A:, ^B: etc. would
        # never match anything except if A: was the very first character.
        # re.MULTILINE makes ^ match the start of EVERY line — which is
        # what we actually want here.
        def extract(pattern: str, text: str) -> Optional[str]:
            m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            return m.group(1).strip() if m else None

        q   = extract(r"Q:\s*(.*)", text)
        a   = extract(r"^A:\s*(.*)", text)
        b   = extract(r"^B:\s*(.*)", text)
        c   = extract(r"^C:\s*(.*)", text)
        d   = extract(r"^D:\s*(.*)", text)
        ans = extract(r"ANS:\s*([A-D])", text)

        if not all([q, a, b, c, d, ans]):
            logger.warning(
                f"MCQ parsing incomplete for concept '{concept}'. "
                f"Raw output logged at DEBUG level. Returning fallback."
            )
            return {
                "question": f"[Parse error] What is {concept}?",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "answer": "Option A",
                "is_fallback": True,
            }

        opts = {"A": a, "B": b, "C": c, "D": d}
        return {
            "question": q,
            "options": [a, b, c, d],
            "answer": opts.get(ans, a),
            # correct_letter — the A/B/C/D key of the right answer.
            # WHY: The UI needs this to highlight the correct radio button.
            # Without it, the UI has to do a fragile text-equality comparison
            # between `answer` and each option string (breaks if there's any
            # whitespace difference). The letter is unambiguous.
            "correct_letter": ans,
            "is_fallback": False,
        }

    except Exception as e:
        logger.error(f"MCQ generation failed for concept '{concept}': {e}", exc_info=True)
        return {
            "question": f"[Error] What is {concept}?",
            "options": ["Option A", "Option B", "Option C", "Option D"],
            "answer": "Option A",
            "is_fallback": True,
        }


def generate_formatted_answer(query: str, retriever: Retriever, top_k: int = 3) -> str:
    """
    Answers a free-text query using RAG (retrieve + generate).
    Returns a string response. Never raises.
    """
    mm = ModelManager.get()

    if not mm.available:
        return "MedGemma is currently unavailable. Please try again later."

    try:
        res = retriever.retrieve(query, top_k)
        context = retriever.get_context([i for i, _ in res])

        prompt = (
            "You are a dental education assistant. "
            "Answer the following query using only the provided context. "
            "Be concise and accurate.\n\n"
            f"Context:\n{context}\n\n"
            f"Query: {query}\n\n"
            "Answer:"
        )
        messages = [{"role": "user", "content": prompt}]

        inputs = mm.processor.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt"
        ).to(mm.model.device)
        input_len = inputs["input_ids"].shape[-1]

        with torch.no_grad():
            out = mm.model.generate(**inputs, max_new_tokens=200)

        return mm.processor.decode(out[0][input_len:], skip_special_tokens=True)

    except Exception as e:
        logger.error(f"Answer generation failed for query '{query}': {e}", exc_info=True)
        return "An error occurred while generating the answer. Please try again."


# ---------------------------------------------------------------------------
# System Initialisation — Singleton
# ---------------------------------------------------------------------------
# WHY A MODULE-LEVEL SINGLETON:
# The KB, KG, and Retriever are expensive to build (JSON loading, embedding
# encoding, FAISS index construction). They are also read-only at runtime —
# no request modifies the knowledge base. So we build them once at server
# startup and reuse them forever. _SYSTEM is None until init_system() is
# first called, then it holds the dict for the lifetime of the process.
_SYSTEM: Optional[Dict[str, Any]] = None


def init_system() -> Dict[str, Any]:
    """
    Builds and returns the system components (KB, KG, Retriever, BKT).
    Idempotent — safe to call multiple times; only builds once.

    NOTE: BayesianKT is NOT part of the singleton because it holds per-user
    state. Each user session needs its own BayesianKT instance. In Phase 2
    this will be replaced by database reads. For now it is returned fresh
    here as a reminder that it is session-scoped, not system-scoped.
    """
    global _SYSTEM
    if _SYSTEM is None:
        logger.info("Initialising DentalQuest system components...")
        entries = load_all_jsons()
        kb = build_flat_kb(entries)
        kg = build_knowledge_graph(kb)
        retriever = Retriever(kb)

        # Auto-load GNN embeddings if they exist.
        # WHY: Previously, even after running `python -m src.gnn_train`,
        # the app still used plain BioBERT embeddings because init_system()
        # never called load_gnn_embeddings(). Now it checks automatically.
        # If the file doesn't exist yet (first run), it silently skips.
        gnn_path = os.path.join(settings.MODELS_DIR, "gcn_enhanced_embeddings.pkl")
        if os.path.exists(gnn_path):
            logger.info(f"Found GNN embeddings at {gnn_path} — loading...")
            retriever.load_gnn_embeddings(gnn_path)
        else:
            logger.info(
                "No GNN embeddings found. Using BioBERT embeddings. "
                "Run `python -m src.gnn_train` to generate them."
            )

        _SYSTEM = {"kb": kb, "kg": kg, "retriever": retriever}
        logger.info("System components ready.")

    # BKT is session-scoped — always return a fresh instance
    # (caller is responsible for persisting it; see Phase 2 roadmap)
    return {**_SYSTEM, "kt": BayesianKT()}
