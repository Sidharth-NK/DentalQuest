"""
backend/routers/user.py
User profile / progress endpoints — placeholder for Part 4.
"""
from fastapi import APIRouter, Depends
from backend.dependencies import get_current_user

router = APIRouter(prefix="/user", tags=["user"])


@router.get("/me")
async def get_profile(user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}


@router.get("/progress")
async def get_progress(user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}
