"""
src/api/main.py

The main entry point for the FastAPI application.
This file wires HTTP endpoints to the AI logic in src/core.py.
"""

from fastapi import FastAPI
import torch

from src.api.schemas import (
    HealthResponse, 
    QuizRequest,
    QuizResponse,
    AnswerSubmitRequest,
    AnswerSubmitResponse
)
from src.core import ModelManager, init_system, BayesianKT
import src.core  # Import the module itself to read live globals
from src.config import settings

# In the prototype, we store the student state in memory.
# In Phase 3 (Database), this variable will be removed and we will read/write to Postgres.
app_kt_state = BayesianKT()

# Create the FastAPI application instance
# This is what the web server (Uvicorn) will run
app = FastAPI(
    title="DentalQuest API",
    description="Adaptive learning API for dental education",
    version=settings.VERSION if hasattr(settings, "VERSION") else "0.2.0",
)

# --- Startup Event ---
# This function runs exactly once when the server boots up, BEFORE it accepts any traffic.
# This is where we pay the "startup cost" (loading JSONs, building the FAISS index).
@app.on_event("startup")
def startup_event():
    print("Starting up DentalQuest API...")
    # This populates the _SYSTEM singleton in core.py
    init_system()
    
    # We optionally try to load the heavy MedGemma model.
    # We call ModelManager.get() to trigger the loading process.
    ModelManager.get()

# --- Endpoints ---

@app.get("/health", response_model=HealthResponse, tags=["Monitoring"])
def health_check():
    """
    Check the health of the application.
    Used by load balancers and container orchestrators.
    """
    # 1. GPU Check
    gpu_ok = torch.cuda.is_available()
    
    # 2. Retriever Check
    # We must read src.core._SYSTEM, not a locally imported `_SYSTEM`.
    # A local import caches the `None` value from when the app first booted.
    retriever_ok = src.core._SYSTEM is not None
    
    # 3. Model Check
    model_ok = ModelManager.get().available
    
    # Determine overall status
    if not retriever_ok:
         status = "error"
         details = "System components (KB/KG) failed to load."
    elif not model_ok:
         status = "degraded"
         details = "MedGemma LLM unavailable. Running with TF-IDF fallback."
    else:
         status = "ok"
         details = None

    # We return a dictionary that exactly matches the Pydantic schema we designed.
    # FastAPI automatically validates this and turns it into JSON.
    return {
        "status": status,
        "model_ready": model_ok,
        "retriever_ready": retriever_ok,
        "gpu_available": gpu_ok,
        "version": app.version,
        "details": details
    }


@app.post("/quiz", response_model=QuizResponse, tags=["Education"])
def generate_quiz(request: QuizRequest):
    """
    Finds the concept in the Knowledge Base, extracts its context,
    and asks MedGemma to generate an MCQ based on that text.
    """
    if src.core._SYSTEM is None:
        return {"question": "System loading", "options": ["A"], "correct_answer": "A", "is_fallback": True}

    # 1. Find the concept in the Knowledge Base
    kb = src.core._SYSTEM["kb"]
    context_text = "No context found."
    for entry in kb:
        # Simple string match (case insensitive)
        if entry["concept"].lower() == request.concept.lower():
            context_text = entry["explanation"]
            break

    # 2. Ask MedGemma to generate the MCQ using the context we just found
    # (This uses the safe extract() logic you reviewed earlier)
    result = src.core.generate_mcq_from_context(request.concept, context_text)

    return {
        "question": result["question"],
        "options": result["options"],
        "correct_answer": result["answer"],
        "is_fallback": result.get("is_fallback", False)
    }


@app.post("/quiz/answer", response_model=AnswerSubmitResponse, tags=["Education"])
def submit_answer(request: AnswerSubmitRequest):
    """
    Receives whether the student got the question right or wrong,
    and updates their Bayesian Knowledge Tracing scores.
    """
    # 1. Update the math (p_learn, p_guess, p_slip) based on their answer
    new_score = app_kt_state.update(request.concept, request.is_correct)

    # 2. Ask the math engine for the student's top 3 weakest concepts overall
    weakest = app_kt_state.weakest_concepts(top_n=3)

    return {
        "concept": request.concept,
        "new_mastery_level": new_score,
        "weakest_concepts": weakest
    }
