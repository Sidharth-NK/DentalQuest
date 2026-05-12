"""
backend/core/core.py
Core backend of the DentalQuest system.
Preserved from the original src/core.py with path updates for the new layout.
"""
import os
import json
import glob
import re
import numpy as np
import networkx as nx
import torch
from typing import List, Dict, Any, Tuple, Optional
from dotenv import load_dotenv

# Load env for HF_TOKEN
load_dotenv()
HF_TOKEN = os.getenv("HF_TOKEN")

# --- Config ---
# Dynamically find the data folder relative to this file
# backend/core/core.py -> backend/ -> project root
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(BASE_DIR, 'data')
EMBED_MODEL_NAME = "pritamdeka/S-BioBert-snli-multinli-stsb"
EMB_DIM = 768

# --- Dependencies Check ---
try:
    from sentence_transformers import SentenceTransformer
    S2_AVAILABLE = True
except ImportError:
    S2_AVAILABLE = False
    print("[WARN] sentence_transformers not found. Will use TF-IDF fallback.")

try:
    import faiss
    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False
    print("[WARN] faiss not found. Will use standard numpy search.")

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    print("[ERROR] scikit-learn not found. TF-IDF fallback is unavailable.")

# --- MedGemma Setup ---
try:
    from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig
    GENERATOR_AVAILABLE = True
    print("[INFO] Loading MedGemma...")

    MODEL_ID = "google/medgemma-4b-it"
    device = "cuda" if torch.cuda.is_available() else "cpu"
    
    model_kwargs = {"device_map": "auto"} if device == "cuda" else {}
    if device == "cuda":
        model_kwargs['quantization_config'] = BitsAndBytesConfig(load_in_4bit=True)

    if HF_TOKEN:
        GEN_MODEL = AutoModelForImageTextToText.from_pretrained(MODEL_ID, token=HF_TOKEN, **model_kwargs)
        GEN_PROCESSOR = AutoProcessor.from_pretrained(MODEL_ID, token=HF_TOKEN)
    else:
        GENERATOR_AVAILABLE = False
        print("[WARN] HF_TOKEN missing. MedGemma disabled.")
except Exception as e:
    GENERATOR_AVAILABLE = False
    print(f"[WARN] MedGemma failed to load: {e}")


# --- Helper Functions ---
def normalize_text(s: str) -> str:
    return re.sub(r'\s+', ' ', (s or '').strip())

def load_all_jsons(data_dir: str = DATA_DIR) -> List[Dict[str,Any]]:
    # Search top-level and subdirectories for JSON files
    files = glob.glob(os.path.join(data_dir, "*.json"))
    files += glob.glob(os.path.join(data_dir, "**", "*.json"), recursive=True)
    # Deduplicate while preserving order
    files = list(dict.fromkeys(files))
    if not files:
        print(f"[WARN] No .json files found in {data_dir}")
        return []
    entries = []
    for fp in sorted(files):
        try:
            with open(fp, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    entries.extend(data)
                elif isinstance(data, dict):
                    # Handle wrapper format: {"chapter":..., "concepts":[...]}
                    if "concepts" in data and isinstance(data["concepts"], list):
                        entries.extend(data["concepts"])
                    else:
                        entries.append(data)
        except Exception as e:
            print(f"[ERROR] {fp}: {e}")
    return entries

def build_flat_kb(entries: List[Dict[str,Any]]) -> List[Dict[str,Any]]:
    kb = []
    for i, e in enumerate(entries):
        concept = e.get('concept') or e.get('title') or "unknown"
        explanation = normalize_text(e.get('explanation','') or e.get('text',''))
        eid = e.get('id') or f"{e.get('chapter','X')}_{i}"
        
        kb.append({
            'id': eid,
            'chapter': e.get('chapter',''),
            'concept': concept, 
            'explanation': explanation, 
            'keywords': e.get('keywords', [])
        })
    return kb

def build_knowledge_graph(kb: List[Dict[str,Any]]) -> nx.Graph:
    G = nx.Graph()
    for item in kb:
        G.add_node(item['concept'], id=item['id'], chapter=item['chapter'], explanation=item['explanation'])
    
    # 1. Sequential edges (Same Chapter)
    chapter_map = {}
    for item in kb:
        chapter_map.setdefault(item['chapter'], []).append(item['concept'])
        
    for ch, concepts in chapter_map.items():
        if ch:
            for i in range(len(concepts)-1):
                G.add_edge(concepts[i], concepts[i+1], relation='same_chapter')
    
    # 2. Keyword Overlap Edges
    for i in range(len(kb)):
        for j in range(i+1, len(kb)):
            a, b = kb[i], kb[j]
            ka = set([k.lower() for k in a.get('keywords',[])])
            kb_set = set([k.lower() for k in b.get('keywords',[])])
            
            if ka and kb_set:
                jacc = len(ka & kb_set) / (len(ka | kb_set) or 1)
                if jacc > 0.0:
                    G.add_edge(a['concept'], b['concept'], relation='keyword_overlap', weight=jacc)
    return G


# --- Retriever Class ---
class Retriever:
    def __init__(self, kb: List[Dict[str,Any]]):
        self.kb = kb
        self.corpus = [normalize_text(e['explanation']) for e in kb]
        self.use_emb = False
        self.emb_model = None
        self.emb_matrix = None
        self.tfidf_vect = None
        self.tfidf_matrix = None
        self.faiss_index = None

        # 1. Try S2 Embeddings
        if S2_AVAILABLE:
            try:
                print(f"[INFO] Loading S2 model: {EMBED_MODEL_NAME}")
                self.emb_model = SentenceTransformer(EMBED_MODEL_NAME)
                if self.corpus:
                    self.emb_matrix = self.emb_model.encode(self.corpus, show_progress_bar=True, normalize_embeddings=True)
                    self.use_emb = True
                    if FAISS_AVAILABLE:
                        self._build_faiss(self.emb_matrix)
            except Exception as e:
                print(f"[WARN] S2 init failed: {e}")
                self.use_emb = False
        
        # 2. TF-IDF Fallback
        if not self.use_emb and SKLEARN_AVAILABLE:
            print("[INFO] Using TF-IDF fallback.")
            self.tfidf_vect = TfidfVectorizer(ngram_range=(1,2), min_df=1, max_df=0.95)
            if self.corpus:
                self.tfidf_matrix = self.tfidf_vect.fit_transform(self.corpus)

    def _build_faiss(self, emb_matrix: np.ndarray):
        d = emb_matrix.shape[1]
        self.faiss_index = faiss.IndexFlatIP(d)
        self.faiss_index.add(emb_matrix.astype('float32'))

    def load_gnn_embeddings(self, path: str):
        import pickle
        try:
            with open(path, 'rb') as f:
                data = pickle.load(f)
            self.emb_matrix = data['embeddings']
            print(f"[INFO] Loaded GNN embeddings: {self.emb_matrix.shape}")
            if FAISS_AVAILABLE:
                self._build_faiss(self.emb_matrix)
            return True
        except Exception as e:
            print(f"[ERROR] Failed to load GNN embeddings: {e}")
            return False

    def retrieve(self, query: str, top_k: int = 5) -> List[Tuple[int, float]]:
        q = normalize_text(query)
        
        # Case A: Embeddings
        if self.use_emb and self.emb_model is not None and self.emb_matrix is not None:
            qv = self.emb_model.encode([q], normalize_embeddings=True)
            if self.faiss_index is not None:
                D, I = self.faiss_index.search(qv.astype('float32'), top_k)
                return [(int(i), float(D[0][idx])) for idx,i in enumerate(I[0]) if i != -1]
            else:
                sims = (self.emb_matrix @ qv.T).ravel()
                idx = np.argsort(-sims)[:top_k]
                return [(int(i), float(sims[i])) for i in idx]
        
        # Case B: TF-IDF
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


# --- Bayesian Knowledge Tracing ---
class BayesianKT:
    def __init__(self, p_init=0.2, p_learn=0.1, p_guess=0.2, p_slip=0.1):
        self.mastery = {}
        self.p_init = p_init
        self.p_learn = p_learn
        self.p_guess = p_guess
        self.p_slip = p_slip

    def update(self, concept, correct):
        p_know = self.mastery.get(concept, self.p_init)
        if correct:
            num = p_know * (1 - self.p_slip)
            den = num + (1 - p_know) * self.p_guess
        else:
            num = p_know * self.p_slip
            den = num + (1 - p_know) * (1 - self.p_guess)
        
        if den == 0: den = 1e-6
        p_posterior = num / den
        p_new = p_posterior + (1 - p_posterior) * self.p_learn
        self.mastery[concept] = float(np.clip(p_new, 0.0, 1.0))
        return self.mastery[concept]

    def get_mastery(self, concept):
        return self.mastery.get(concept, self.p_init)

    def weakest_concepts(self, top_n=3):
        if not self.mastery: return []
        return [c for c, _ in sorted(self.mastery.items(), key=lambda x: x[1])][:top_n]


# --- RAG & MCQ Functions ---
def generate_mcq_from_context(concept: str, context: str) -> Dict[str, Any]:
    if not GENERATOR_AVAILABLE:
        return {'question': f"What is {concept}? (Generator Offline)", 
                'options': ["A", "B", "C", "D"], 'answer': "A"}

    text_prompt = f"""
Generate one single, difficult, multiple-choice question for a dental student.
Base the question *only* on the provided context.
The question should be about the concept: {concept}.

Context: "{context}"

Format the output *exactly* as follows:
Q: [Your question]
A: [Option A]
B: [Option B]
C: [Option C]
D: [Option D]
ANS: [Correct option letter]
"""
    messages = [{"role": "user", "content": text_prompt}]
    
    try:
        inputs = GEN_PROCESSOR.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt").to(GEN_MODEL.device)
        input_len = inputs["input_ids"].shape[-1]
        with torch.no_grad():
            out = GEN_MODEL.generate(**inputs, max_new_tokens=200)
            text = GEN_PROCESSOR.decode(out[0][input_len:], skip_special_tokens=True)
            
        # Parse Logic
        q = re.search(r"Q:\s*(.*)", text).group(1)
        a = re.search(r"A:\s*(.*)", text).group(1)
        b = re.search(r"B:\s*(.*)", text).group(1)
        c = re.search(r"C:\s*(.*)", text).group(1)
        d = re.search(r"D:\s*(.*)", text).group(1)
        ans = re.search(r"ANS:\s*([A-D])", text).group(1)
        
        opts = {'A': a, 'B': b, 'C': c, 'D': d}
        return {'question': q, 'options': [a,b,c,d], 'answer': opts.get(ans, a)}
    except Exception as e:
        print(f"MCQ Gen Error: {e}")
        return {'question': f"Q about {concept}", 'options': ["A","B","C","D"], 'answer': "A"}

def generate_formatted_answer(query: str, retriever: 'Retriever', top_k=3) -> str:
    if not GENERATOR_AVAILABLE: return "MedGemma unavailable."
    
    res = retriever.retrieve(query, top_k)
    context = retriever.get_context([i for i,_ in res])
    
    prompt = f"Answer query using context.\nContext: {context}\nQuery: {query}\nAnswer:"
    messages = [{"role": "user", "content": prompt}]
    
    inputs = GEN_PROCESSOR.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt").to(GEN_MODEL.device)
    input_len = inputs["input_ids"].shape[-1]
    with torch.no_grad():
        out = GEN_MODEL.generate(**inputs, max_new_tokens=150)
    return GEN_PROCESSOR.decode(out[0][input_len:], skip_special_tokens=True)

def init_system():
    entries = load_all_jsons()
    kb = build_flat_kb(entries)
    kg = build_knowledge_graph(kb)
    return {'kb': kb, 'kg': kg, 'retriever': Retriever(kb), 'kt': BayesianKT()}
