"""
src/api/schemas.py

This file defines the 'shapes' of our data using Pydantic.
FastAPI uses these to:
1. Validate incoming data (e.g., did the user send a string when we needed an int?)
2. Format outgoing data.
3. Automatically generate the API documentation (Swagger UI).
"""

from pydantic import BaseModel, Field
from typing import Optional

class HealthResponse(BaseModel):
    """
    Response schema for the GET /health endpoint.
    Based on the production requirements for monitoring.
    """
    status: str = Field(..., description="Overall status: 'ok', 'degraded', or 'error'")
    model_ready: bool = Field(..., description="Is the LLM (MedGemma) loaded and ready?")
    retriever_ready: bool = Field(..., description="Is the knowledge base and index loaded?")
    gpu_available: bool = Field(..., description="Is PyTorch seeing the GPU?")
    version: str = Field("0.2.0", description="Application version")
    
    # We can add an optional field for details if something is degraded
    details: Optional[str] = Field(None, description="Additional info if status is degraded/error")

# --- Quiz Generation Schemas ---

class QuizRequest(BaseModel):
    """
    Request to generate a new MCQ.
    """
    concept: str = Field(..., description="The dental concept to generate a question for (e.g. 'Centric Relation')")

class QuizResponse(BaseModel):
    """
    The generated MCQ to display in the UI.
    """
    question: str = Field(..., description="The text of the question")
    options: list[str] = Field(..., description="List of four possible answers")
    correct_answer: str = Field(..., description="The exact text of the correct option")
    is_fallback: bool = Field(False, description="True if LLM failed and this is a dummy question")

# --- Mastery Tracking Schemas ---

class AnswerSubmitRequest(BaseModel):
    """
    Sent by the frontend AFTER the student tries to answer the MCQ.
    """
    concept: str = Field(..., description="The concept that was tested")
    is_correct: bool = Field(..., description="True if the student chose the correct option")

class AnswerSubmitResponse(BaseModel):
    """
    The updated Bayesian Knowledge Tracing state.
    """
    concept: str = Field(..., description="The concept that was updated")
    new_mastery_level: float = Field(..., description="The updated mastery score (0.0 to 1.0)")
    weakest_concepts: list[str] = Field(..., description="The student's top 3 weakest concepts right now")


