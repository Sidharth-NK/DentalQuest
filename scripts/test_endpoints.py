#!/usr/bin/env python3
"""End-to-end test for DentalQuest API endpoints."""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / "backend" / ".env")

from fastapi.testclient import TestClient
from backend.main import app
from backend.dependencies import get_current_user
from backend.services.supabase_service import supabase

# Get user from profiles table
res = supabase.table("profiles").select("id").limit(1).execute()
if not res.data:
    print("No users in profiles. Run the user creation script first.")
    sys.exit(1)

USER_ID = res.data[0]["id"]
print(f"Testing with user: {USER_ID}")

# Mock auth
async def mock_auth():
    return {"id": USER_ID, "email": "test@dentalquest.dev"}

app.dependency_overrides[get_current_user] = mock_auth
client = TestClient(app, raise_server_exceptions=False)

print("\n--- 1. GET /chapters ---")
r = client.get("/chapters/")
print(f"  Status: {r.status_code}")
if r.status_code == 200:
    d = r.json()
    print(f"  Chapters: {len(d['chapters'])}")
    for ch in d["chapters"]:
        print(f"    {ch['slug']}: {ch['status']}")
else:
    print(f"  Error: {r.text[:200]}")

print("\n--- 2. GET /chapters/ch01 ---")
r = client.get("/chapters/ch01")
print(f"  Status: {r.status_code}")
if r.status_code == 200:
    d = r.json()
    print(f"  Title: {d['chapter']['title']}")
    print(f"  Latest session: {d['latest_session']}")

print("\n--- 3. POST /quiz/start ---")
r = client.post("/quiz/start", json={"chapter_slug": "ch01"})
print(f"  Status: {r.status_code}")
if r.status_code != 200:
    print(f"  Error: {r.text[:300]}")
    sys.exit(1)

d = r.json()
session_id = d["session_id"]
questions = d["questions"]
print(f"  Session: {session_id}")
print(f"  Questions: {len(questions)}")

# Security check
has_leak = any("correct_answer" in q for q in questions)
print(f"  correct_answer leaked: {'YES — FAIL' if has_leak else 'No — PASS'}")
print(f"  Sample Q: {questions[0]['question'][:80]}...")

print("\n--- 4. POST /quiz/answer (q0, option A) ---")
r = client.post("/quiz/answer", json={
    "session_id": session_id,
    "question_index": 0,
    "selected_option": "A"
})
print(f"  Status: {r.status_code}")
if r.status_code == 200:
    d = r.json()
    print(f"  is_correct: {d['is_correct']}")
    print(f"  correct_option: {d['correct_option']}")
    print(f"  p_know: {d['p_know']}")
    print(f"  explanation: {d['explanation'][:80]}...")
else:
    print(f"  Error: {r.text[:300]}")

print("\n--- 5. POST /quiz/complete ---")
r = client.post("/quiz/complete", json={"session_id": session_id})
print(f"  Status: {r.status_code}")
if r.status_code == 200:
    d = r.json()
    print(f"  final_score: {d['final_score']}")
    print(f"  total_questions: {d['total_questions']}")
    print(f"  correct_answers: {d['correct_answers']}")
    print(f"  mastery entries: {len(d['per_concept_mastery'])}")
else:
    print(f"  Error: {r.text[:300]}")

print("\n--- 6. GET /user/progress ---")
r = client.get("/user/progress")
print(f"  Status: {r.status_code}")
if r.status_code == 200:
    d = r.json()
    print(f"  Chapters with progress: {len(d['progress_by_chapter'])}")

print("\n--- DONE ---")
