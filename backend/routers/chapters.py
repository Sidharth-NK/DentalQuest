from fastapi import APIRouter, Depends, HTTPException, File, UploadFile, Form
import os
import shutil
from typing import List
from backend.dependencies import get_current_user
from backend.services.supabase_service import supabase
from backend.services.ingest_service import process_and_ingest_material
from backend.core.config import PROJECT_ROOT

router = APIRouter(prefix="/chapters", tags=["chapters"])

@router.get("/")
async def get_chapters(current_user: dict = Depends(get_current_user)):
    """
    GET /chapters — authenticated.
    Query Supabase chapters table ordered by chapter_number.
    For each chapter, determine status based on quiz_sessions.
    Calculate overall mastery from bkt_state.
    """
    try:
        # 1. Fetch chapters
        chapters_res = supabase.table("chapters").select("*").order("chapter_number").execute()
        chapters = chapters_res.data

        # 2. Fetch quiz sessions for user
        sessions_res = supabase.table("quiz_sessions").select("*").eq("user_id", current_user["id"]).execute()
        sessions = sessions_res.data

        # 3. Fetch BKT state for user mastery
        bkt_res = supabase.table("bkt_state").select("p_know").eq("user_id", current_user["id"]).execute()
        bkt_data = bkt_res.data
        overall_mastery = 0.0
        if bkt_data:
            overall_mastery = sum(d["p_know"] for d in bkt_data) / len(bkt_data)

        # 4. Process each chapter
        result = []
        for ch in chapters:
            ch_sessions = [s for s in sessions if s["chapter_id"] == ch["id"]]
            
            status = "not_started"
            if ch_sessions:
                if any(s["completed_at"] is not None for s in ch_sessions):
                    status = "completed"
                else:
                    status = "in_progress"
            
            # Get average mastery for concepts in this chapter
            # We need to join bkt_state with concepts to filter by chapter_id
            ch_bkt_res = supabase.table("bkt_state") \
                .select("p_know, concepts!inner(chapter_id)") \
                .eq("user_id", current_user["id"]) \
                .eq("concepts.chapter_id", ch["id"]) \
                .execute()
            
            ch_mastery = 0.0
            if ch_bkt_res.data:
                ch_mastery = sum(d["p_know"] for d in ch_bkt_res.data) / len(ch_bkt_res.data)

            result.append({
                "id": ch["id"],
                "chapter_number": ch["chapter_number"],
                "title": ch["title"],
                "slug": ch["slug"],
                "status": status,
                "mastery": ch_mastery
            })

        return {
            "chapters": result,
            "overall_mastery": overall_mastery
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{slug}")
async def get_chapter_detail(slug: str, current_user: dict = Depends(get_current_user)):
    """
    GET /chapters/{slug} — authenticated.
    Return chapter detail plus the user's latest quiz_session for that chapter if it exists.
    """
    try:
        # 1. Get chapter
        ch_res = supabase.table("chapters").select("*").eq("slug", slug).single().execute()
        if not ch_res.data:
            raise HTTPException(status_code=404, detail="Chapter not found")
        chapter = ch_res.data

        # 2. Get latest quiz session
        session_res = supabase.table("quiz_sessions") \
            .select("*") \
            .eq("user_id", current_user["id"]) \
            .eq("chapter_id", chapter["id"]) \
            .order("started_at", desc=True) \
            .limit(1) \
            .execute()
        
        latest_session = session_res.data[0] if session_res.data else None

        return {
            "chapter": chapter,
            "latest_session": latest_session
        }
    except Exception as e:
        if isinstance(e, HTTPException): raise e
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/upload")
async def upload_chapter(
    title: str = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    """
    POST /chapters/upload — authenticated.
    Receives custom study materials (PDF, Slide Deck, or Audio),
    saves them to a temporary workspace directory, queries Gemini,
    seeds Supabase, and updates ModelManager on-the-fly.
    """
    # 1. Setup temporary workspace directory (MUST be inside project workspace)
    temp_dir = os.path.join(PROJECT_ROOT, "data", "temp")
    os.makedirs(temp_dir, exist_ok=True)
    
    file_path = os.path.join(temp_dir, file.filename)
    
    try:
        # 2. Save file locally in the workspace
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        # 3. Determine MIME type
        mime_type = file.content_type or "application/octet-stream"
        
        # 4. Ingest and parse via ingest_service
        result = process_and_ingest_material(
            title=title,
            file_path=file_path,
            mime_type=mime_type
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        # 5. Clean up temporary file from the workspace
        if os.path.exists(file_path):
            os.remove(file_path)

