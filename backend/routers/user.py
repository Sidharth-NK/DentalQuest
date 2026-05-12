from fastapi import APIRouter, Depends, HTTPException
from backend.dependencies import get_current_user
from backend.services.supabase_service import supabase

router = APIRouter(prefix="/user", tags=["user"])

@router.get("/progress")
async def get_user_progress(current_user: dict = Depends(get_current_user)):
    """
    GET /user/progress — authenticated.
    Fetch progress grouped by chapter.
    """
    try:
        # 1. Fetch all bkt_state for user
        bkt_res = supabase.table("bkt_state") \
            .select("p_know, concepts(name, chapter_id, chapters(slug, title))") \
            .eq("user_id", current_user["id"]) \
            .execute()
        
        # 2. Fetch all quiz_sessions for user
        sessions_res = supabase.table("quiz_sessions") \
            .select("*, chapters(slug, title)") \
            .eq("user_id", current_user["id"]) \
            .order("started_at", desc=True) \
            .execute()

        # 3. Group by chapter
        progress_map = {}

        # Process BKT data
        for row in bkt_res.data:
            concept = row["concepts"]
            chapter = concept["chapters"]
            ch_slug = chapter["slug"]
            
            if ch_slug not in progress_map:
                progress_map[ch_slug] = {
                    "chapter_title": chapter["title"],
                    "chapter_slug": ch_slug,
                    "concepts": [],
                    "sessions": []
                }
            
            progress_map[ch_slug]["concepts"].append({
                "concept_name": concept["name"],
                "p_know": row["p_know"]
            })

        # Process Session data
        for sess in sessions_res.data:
            ch_slug = sess["chapters"]["slug"]
            if ch_slug not in progress_map:
                 progress_map[ch_slug] = {
                    "chapter_title": sess["chapters"]["title"],
                    "chapter_slug": ch_slug,
                    "concepts": [],
                    "sessions": []
                }
            
            progress_map[ch_slug]["sessions"].append({
                "id": sess["id"],
                "started_at": sess["started_at"],
                "completed_at": sess["completed_at"],
                "score": sess["score"]
            })

        return {
            "user_id": current_user["id"],
            "progress_by_chapter": list(progress_map.values())
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
