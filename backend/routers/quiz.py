"""
backend/routers/quiz.py
Quiz / MCQ endpoints — placeholder for Part 4.
"""
from fastapi import APIRouter, Depends
from backend.dependencies import get_current_user

router = APIRouter(prefix="/quiz", tags=["quiz"])


@router.post("/generate")
async def generate_quiz(user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}


@router.post("/submit")
async def submit_answer(user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}
