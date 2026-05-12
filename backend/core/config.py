"""
backend/core/config.py
Centralized configuration for the DentalQuest backend.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Path resolution: backend/core/config.py -> backend/ -> project root
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
CHAPTERS_DIR = os.path.join(DATA_DIR, "chapters")
MODELS_DIR = os.path.join(PROJECT_ROOT, "models")

# Model configuration
EMBED_MODEL_NAME = "dmis-lab/biobert-base-cased-v1.1"
EMB_DIM = 768
MEDGEMMA_MODEL_ID = "google/medgemma-4b-it"

# Environment variables
HF_TOKEN = os.getenv("HF_TOKEN")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
UPSTASH_REDIS_URL = os.getenv("UPSTASH_REDIS_URL")
UPSTASH_REDIS_TOKEN = os.getenv("UPSTASH_REDIS_TOKEN")

# CORS origins for the Next.js frontend
CORS_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
