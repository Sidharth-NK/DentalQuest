# DentalQuest Technical Architecture & Codebase Audit

This report presents a rigorous architectural audit of the **DentalQuest** repository. It maps the end-to-end processing pipeline, traces data flow across the restructured monorepo, describes mathematical modeling mechanisms, and details environment configurations.

---

## 1. High-Level Architectural Diagram

The system operates in two core phases: **Offline Knowledge Preparation (Ingestion)** and the **Online Adaptive Learning Loop (RAG + BKT)**.

```mermaid
graph TD
    %% Phase 1: Ingestion
    subgraph Offline Ingestion Pipeline
        RawPDF[chapX.pdf] -->|Manual Extraction| RawText[chXX_raw.txt]
        RawText -->|ingest_chapter.py| ParsedKB[Structured Concept KB]
        ParsedKB -->|SentenceTransformer S-BioBert| Embeds[Numpy Embeddings]
        ParsedKB -->|FAISS Indexing| FAISSIndex[chapterX_faiss.index]
        ParsedKB -->|NetworkX| KG[Knowledge Graph]
        ParsedKB -->|Supabase SDK| DB_Chapters[(Supabase: chapters & concepts)]
    end

    %% Phase 2: Online Loop
    subgraph Online Adaptive Learning Loop
        Frontend[Next.js App] <-->|HTTP JSON + JWT| Backend[FastAPI Router]
        Backend -->|bkt_service.py| BKT_DB[(Supabase: bkt_state)]
        Backend -->|ai_service.py| KG_Ref[Traverse KG & BKT Mastery]
        KG_Ref -->|KG Guided Selection| SelectedConcepts[Concept Set]
        SelectedConcepts -->|FAISS + BioBERT| RAG[Retrieve Context]
        RAG -->|Gemini 3.5 Flash| MCQ[MCQ with KG Distractor Guidance]
        MCQ -->|API Response| Frontend
        Frontend -->|User Submits Answer| Grade[Grade & Apply BKT Update]
        Grade -->|bkt_service.py| BKT_DB
    end
```

---

## 2. Codebase REST-Restructuring Audit

The project has transitioned from a monolithic directory layout (`src/` + `app.py`) to a production-grade **monorepo** layout containing separate, decoupled `backend` and `frontend` microservices.

### Repository Map

```text
DentalQuest/
├── backend/                  # FastAPI Backend API
│   ├── core/                 # AI algorithms and GNN modeling
│   │   ├── config.py         # Directory paths and model metadata
│   │   ├── core.py           # Flat KB parsing, KG construction, and FAISS retriever
│   │   └── gnn_train.py      # Graph Neural Network training module
│   ├── services/             # Core business logic services
│   │   ├── ai_service.py     # KG-guided selection & Gemini API MCQ generation
│   │   ├── bkt_service.py    # Persistent Bayesian Knowledge Tracing (Supabase backed)
│   │   └── supabase_service.py # Singleton Supabase client and JWT parser
│   ├── routers/              # FastAPI Router endpoints
│   │   ├── chapters.py       # Chapter indexing & overall user progress
│   │   ├── quiz.py           # Adaptive quiz sessions (start, grade, complete)
│   │   └── user.py           # Performance and progress analytics
│   ├── main.py               # Main API launch & lifespan manager
│   ├── dependencies.py       # Bearer-token JWT auth middleware
│   └── requirements.txt      # Python dependencies
│
├── frontend/                 # Next.js React App (App Router)
│   ├── app/                  # Route layouts and pages
│   │   ├── (auth)/           # Authentication layout, login, and signup
│   │   ├── (app)/            # User routes: dashboard, profile, quiz, results
│   │   └── globals.css       # Styling & animations
│   ├── components/           # Reusable components (Navbar, MasteryBar, etc.)
│   ├── lib/                  # REST client, types, and client-side Supabase SDK
│   │   ├── api.ts            # Typed endpoint methods with JWT auth injection
│   │   ├── supabase.ts       # Public client SDK
│   │   ├── supabase-server.ts# Server component client SDK
│   │   └── types.ts          # TypeScript interfaces for API integration
│   └── tailwind.config.ts    # Design token system
│
├── data/                     # Ingestion inputs and indexes
│   ├── book_chapters/        # Raw source PDFs (untracked)
│   ├── chapters/             # Cleansed raw text files and concept JSONs
│   └── indexes/              # FAISS indexes & pickled embeddings (untracked)
│
├── scripts/                  # Command line operational scripts
│   ├── ingest_chapter.py     # PDF-to-graph & database seeding pipeline
│   └── test_endpoints.py     # End-to-end endpoints test suite
```

---

## 3. Mathematical & Algorithmic Foundations

### A. Graph Neural Network (GNN) and Knowledge Graph Topology
`backend/core/core.py` builds a domain-specific `networkx` graph of concepts. Edges are established via two rules:
1. **Sequential Edges:** Concepts occurring in sequence inside the same chapter are linked with a `same_chapter` relation to represent learning progression.
2. **Semantic Word-Overlap Edges:** Calculated using Jaccard Similarity on extracted keywords:
   $$\text{Jaccard}(A, B) = \frac{|K_A \cap K_B|}{|K_A \cup K_B|}$$
   If $\text{Jaccard}(A, B) > 0$, a `keyword_overlap` edge is added with the calculated similarity as its weight.

`backend/core/gnn_train.py` feeds this topology into a Graph Convolutional Network (GCN) using `torch_geometric` to refine semantic BioBERT embeddings, capturing topological associations.

### B. Persistent Bayesian Knowledge Tracing (BKT)
Traditional RAG generates static evaluations. DentalQuest uses BKT inside `backend/services/bkt_service.py` to dynamically adjust concepts and track user mastery level ($P(L_t)$ or `p_know`) in database table `bkt_state`.

#### 1. Prior Hyper-Parameters (`_DEFAULTS`)
*   **$P(L_0)$ (Initial Mastery):** `0.30`
*   **$P(T)$ (Learning Transition Probability):** `0.10`
*   **$P(G)$ (Guess Probability):** `0.20`
*   **$P(S)$ (Slip Probability):** `0.10`

#### 2. Posterior Probability Update
Upon receiving a graded answer ($C$: correct, $I$: incorrect):
*   **If correct ($C$):**
    $$P(L_{t|C}) = \frac{P(L_t) \cdot (1 - P(S))}{P(L_t) \cdot (1 - P(S)) + (1 - P(L_t)) \cdot P(G)}$$
*   **If incorrect ($I$):**
    $$P(L_{t|I}) = \frac{P(L_t) \cdot P(S)}{P(L_t) \cdot P(S) + (1 - P(L_t)) \cdot (1 - P(G))}$$

#### 3. Mastery Prediction / Transition
$$P(L_{t+1}) = P(L_{t|\text{response}}) + (1 - P(L_{t|\text{response}})) \cdot P(T)$$

---

## 4. Adaptive Learning Mechanics

### A. KG-Guided Concept Selection
`backend/services/ai_service.py` selects quiz concepts by combining Knowledge Graph structure and BKT state:
1.  **Foundational Indexing:** Concepts are ranked by their Node Degree (number of connections) in the chapter subgraph.
2.  **State Classification:** User's concept masteries are read from `bkt_state` and grouped:
    *   **Weak:** `p_know < 0.4`
    *   **Medium:** `0.4 <= p_know <= 0.7`
    *   **Strong:** `p_know > 0.7`
    *   **Unvisited:** No entry in DB.
3.  **Concept Sorting Logic:**
    *   *Priority 1:* **Weak concepts** and their direct **KG neighbors** who are unvisited or non-strong (`p_know < 0.7`).
    *   *Priority 2:* **Medium concepts**.
    *   *Priority 3:* **Unvisited concepts** ordered by degree (foundational first).
    *   *Priority 4:* **Strong concepts** (used as fallback fillers).

### B. Gemini RAG Question Generation with KG Distractor Hints
When a concept is selected:
1.  **Context Retrieval:** RAG retrieves the top 3 matches using BioBERT + FAISS from the chapter-specific index.
2.  **Topological Distractor Selection:** The concept's direct KG neighbors (up to 5) are identified.
3.  **Gemini Prompting:** Gemini API (`gemini-3.5-flash`) is passed the context and the KG neighbors, instructed to craft three **incorrect but highly plausible distractors** based on those related concepts, preventing weak "A/B/C/D" options and producing clinically rigorous MCQs.
4.  **Fallback Ingestion:** If Gemini fails or keys are missing, the system dynamically generates a template-based QA based on the flat KB entry and fills distractors using related KG neighbor explanations.

---

## 5. System Environments & DNS Audit Disclosures

We conducted a forensic analysis of the workspace environment and successfully restored crucial configurations and files from the neighboring copy `/home/sid/Documents/DentalQuest-book-app/`:

### A. Environment Files Restored
1.  **`backend/.env`** — Contains the central endpoints and credentials.
2.  **`frontend/.env.local`** — Configures the client-side Next.js connections.

### B. Code Library Restoration
*   **`frontend/lib/`** directory has been completely restored to the active workspace containing:
    *   `api.ts` (Typed backend client)
    *   `supabase.ts` & `supabase-server.ts` (Client and server Supabase instantiators)
    *   `types.ts` (Next.js TypeScript schemas)

### C. Critical DNS Disclosure ⚠️
The backend `.env` file points to the Supabase host:
`SUPABASE_URL=https://vinkvccddsshtpdbjygz.supabase.co`

Our domain analysis returns `NXDOMAIN` (Name or service not known) for this hostname. This indicates that **the Supabase free tier project has been paused or deleted due to inactivity** (typically occurs after 7-14 days without active API hits).

> [!WARNING]
> Because the remote Supabase project is currently unreachable, any database dependent commands (such as `scripts/test_endpoints.py`, `scripts/ingest_chapter.py`, and starting the FastAPI server) will raise a `ConnectError` when attempting queries.

---

## 6. Actionable Recovery Plan

To restore full functionality, please follow these steps:

```mermaid
sequenceDiagram
    participant U as User
    participant S as Supabase Console
    participant Env as .env Configuration
    participant DB as scripts/ingest_chapter.py
    
    U->>S: 1. Unpause Project or Create New Supabase Project
    S->>U: 2. Provide Project URL, Anon Key, & Service Role Key
    U->>Env: 3. Update backend/.env & frontend/.env.local
    U->>DB: 4. Re-run Ingestion to seed database
```

### Setup Checklist:
1.  **Supabase Setup:**
    *   Unpause the project in your [Supabase Dashboard](https://supabase.com).
    *   *If the project was deleted:* Create a new project, navigate to **Settings → API**, and copy the credentials.
2.  **Environment Sync:**
    *   Update `backend/.env` with your new `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY`.
    *   Update `frontend/.env.local` with `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY`.
3.  **Database Seeding:**
    *   Run the ingestion script for the book chapters to generate the databases, schemas, and FAISS embedding files:
        ```bash
        /home/sid/Documents/DentalQuest-book-app/.venv-app/bin/python scripts/ingest_chapter.py data/chapters/ch01_raw.txt --chapter ch01
        /home/sid/Documents/DentalQuest-book-app/.venv-app/bin/python scripts/ingest_chapter.py data/chapters/ch02_raw.txt --chapter ch02
        /home/sid/Documents/DentalQuest-book-app/.venv-app/bin/python scripts/ingest_chapter.py data/chapters/ch03_raw.txt --chapter ch03
        ```
4.  **Local Execution:**
    *   Start the FastAPI backend:
        ```bash
        /home/sid/Documents/DentalQuest-book-app/.venv-app/bin/uvicorn backend.main:app --reload --port 8000
        ```
    *   Start the Next.js frontend:
        ```bash
        cd frontend && npm run dev
        ```
