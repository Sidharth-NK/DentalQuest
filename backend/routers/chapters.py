"""
backend/routers/chapters.py
Chapter-related endpoints — placeholder for Part 4.
"""
from fastapi import APIRouter, Depends
from backend.dependencies import get_current_user

router = APIRouter(prefix="/chapters", tags=["chapters"])


@router.get("/")
async def list_chapters(user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}


@router.get("/{chapter_slug}")
async def get_chapter(chapter_slug: str, user_id: str = Depends(get_current_user)):
    return {"status": "not implemented"}
