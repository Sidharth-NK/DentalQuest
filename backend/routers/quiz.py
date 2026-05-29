from fastapi import APIRouter, Depends, HTTPException, Body
from typing import List, Dict, Any
from datetime import datetime, timezone
from backend.dependencies import get_current_user
from backend.services.supabase_service import supabase
from backend.services import ai_service, bkt_service

router = APIRouter(prefix="/quiz", tags=["quiz"])

@router.post("/start")
async def start_quiz(payload: Dict[str, str] = Body(...), current_user: dict = Depends(get_current_user)):
    """
    POST /quiz/start — authenticated.
    Body: {chapter_slug: str}.
    """
    chapter_slug = payload.get("chapter_slug")
    if not chapter_slug:
        raise HTTPException(status_code=400, detail="chapter_slug is required")

    try:
        # 1. Look up chapter_id
        ch_res = supabase.table("chapters").select("id").eq("slug", chapter_slug).single().execute()
        if not ch_res.data:
            raise HTTPException(status_code=404, detail="Chapter not found")
        chapter_id = ch_res.data["id"]

        # 2. Call ai_service.generate_questions
        questions = ai_service.generate_questions(chapter_slug, num_questions=10, user_id=current_user["id"])
        if not questions:
            raise HTTPException(status_code=500, detail="Failed to generate questions")

        # 3. Look up concept_id for each concept_name and enrich questions_json
        # Also strip correct_answer for frontend
        full_questions_for_db = []
        frontend_questions = []

        # Get all concept mappings for this chapter to avoid multiple queries
        concepts_res = supabase.table("concepts").select("id, name").eq("chapter_id", chapter_id).execute()
        concept_map = {c["name"]: c["id"] for c in concepts_res.data}

        for q in questions:
            concept_id = concept_map.get(q["concept_name"])
            
            full_q = dict(q)
            full_q["concept_id"] = concept_id
            full_questions_for_db.append(full_q)

            frontend_q = {
                "question": q["question"],
                "options": q["options"]
            }
            frontend_questions.append(frontend_q)

        # 4. Create quiz_session row in Supabase
        session_res = supabase.table("quiz_sessions").insert({
            "user_id": current_user["id"],
            "chapter_id": chapter_id,
            "questions_json": full_questions_for_db,
            "score": 0.0
        }).execute()
        
        if not session_res.data:
            raise HTTPException(status_code=500, detail="Failed to create quiz session")
        
        session_id = session_res.data[0]["id"]

        return {
            "session_id": session_id,
            "questions": frontend_questions
        }
    except Exception as e:
        if isinstance(e, HTTPException): raise e
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/answer")
async def submit_answer(
    payload: Dict[str, Any] = Body(...), 
    current_user: dict = Depends(get_current_user)
):
    """
    POST /quiz/answer — authenticated.
    Body: {session_id: str, question_index: int, selected_option: str}.
    """
    session_id = payload.get("session_id")
    question_index = payload.get("question_index")
    selected_option = payload.get("selected_option")

    if session_id is None or question_index is None or selected_option is None:
        raise HTTPException(status_code=400, detail="Missing required fields")

    try:
        # 1. Fetch quiz_session
        session_res = supabase.table("quiz_sessions").select("*").eq("id", session_id).single().execute()
        if not session_res.data:
            raise HTTPException(status_code=404, detail="Session not found")
        
        session = session_res.data
        if session["user_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Forbidden")

        questions_json = session["questions_json"]
        if question_index < 0 or question_index >= len(questions_json):
            raise HTTPException(status_code=400, detail="Invalid question_index")

        question_data = questions_json[question_index]
        correct_answer = question_data["correct_answer"]
        concept_id = question_data["concept_id"]
        concept_name = question_data["concept_name"]

        # 2. Compare selected_option to correct_answer
        is_correct = selected_option.upper() == correct_answer.upper()

        # 3. Update BKT state
        updated_state = {"p_know": 0.0}
        if concept_id:
            updated_state = bkt_service.update_bkt_state(current_user["id"], concept_id, is_correct)

        # 4. Store user's answer in questions_json and update session
        question_data["user_answer"] = selected_option
        question_data["is_correct"] = is_correct
        
        supabase.table("quiz_sessions").update({
            "questions_json": questions_json
        }).eq("id", session_id).execute()

        return {
            "is_correct": is_correct,
            "correct_option": correct_answer,
            "explanation": question_data["explanation"],
            "p_know": updated_state["p_know"],
            "concept_name": concept_name
        }
    except Exception as e:
        if isinstance(e, HTTPException): raise e
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/complete")
async def complete_quiz(
    payload: Dict[str, str] = Body(...), 
    current_user: dict = Depends(get_current_user)
):
    """
    POST /quiz/complete — authenticated.
    Body: {session_id: str}.
    """
    session_id = payload.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")

    try:
        # 1. Fetch quiz_session
        session_res = supabase.table("quiz_sessions").select("*").eq("id", session_id).single().execute()
        if not session_res.data:
            raise HTTPException(status_code=404, detail="Session not found")
        
        session = session_res.data
        if session["user_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Forbidden")

        questions_json = session["questions_json"]
        
        # 2. Count correct answers and calculate score
        correct_count = sum(1 for q in questions_json if q.get("is_correct") is True)
        total_questions = len(questions_json)
        score = correct_count / total_questions if total_questions > 0 else 0.0

        # 3. Set completed_at and score
        completed_at = datetime.now(timezone.utc).isoformat()
        supabase.table("quiz_sessions").update({
            "completed_at": completed_at,
            "score": score
        }).eq("id", session_id).execute()

        # 4. Get per-concept mastery summary
        # Group by concept_id to get latest p_know
        concept_ids = list(set(q["concept_id"] for q in questions_json if q.get("concept_id")))
        mastery_list = []
        
        if concept_ids:
            bkt_res = supabase.table("bkt_state") \
                .select("p_know, concepts(name)") \
                .eq("user_id", current_user["id"]) \
                .in_("concept_id", concept_ids) \
                .execute()
            
            for row in bkt_res.data:
                mastery_list.append({
                    "concept_name": row["concepts"]["name"],
                    "p_know": row["p_know"]
                })

        return {
            "final_score": score,
            "total_questions": total_questions,
            "correct_answers": correct_count,
            "per_concept_mastery": mastery_list
        }
    except Exception as e:
        if isinstance(e, HTTPException): raise e
        raise HTTPException(status_code=500, detail=str(e))
