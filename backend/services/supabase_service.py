"""
backend/services/supabase_service.py
Singleton Supabase client initialised once on import.
All other services import `supabase` from here.
"""
import os
import logging
from pathlib import Path
from dotenv import load_dotenv

# Load .env from backend/ directory regardless of working directory
_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_ENV_PATH)
logger = logging.getLogger("dentalquest.supabase")

_SUPABASE_URL = os.getenv("SUPABASE_URL")
_SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase = None

if _SUPABASE_URL and _SUPABASE_SERVICE_ROLE_KEY:
    try:
        from supabase import create_client, Client
        supabase: Client = create_client(_SUPABASE_URL, _SUPABASE_SERVICE_ROLE_KEY)
        logger.info("Supabase client initialised.")
    except Exception as e:
        logger.warning("Supabase client failed to initialise: %s", e)
else:
    logger.warning("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY missing. Supabase disabled.")


def get_user_from_jwt(token: str) -> dict:
    """Validate a Supabase JWT and return the user object.

    Calls supabase.auth.get_user(token) using the service-role client,
    which has permission to inspect any user's token.

    Returns:
        dict with at minimum ``id``, ``email``, ``role`` keys.

    Raises:
        ValueError: if the client is not configured or the token is invalid.
    """
    if supabase is None:
        raise ValueError("Supabase client is not configured.")

    try:
        response = supabase.auth.get_user(token)
        user = response.user
        if user is None:
            raise ValueError("Invalid or expired token.")
        return {
            "id": user.id,
            "email": user.email,
            "role": user.role,
        }
    except ValueError:
        raise
    except Exception as exc:
        logger.warning("JWT validation failed: %s", exc)
        raise ValueError(f"Could not validate credentials: {exc}") from exc
