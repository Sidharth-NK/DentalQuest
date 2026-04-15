"""
src/config.py
Central configuration module for DentalQuest.

WHAT THIS FILE DOES:
    1. Reads all environment variables in one place.
    2. Validates that required variables are present and paths exist.
    3. Exposes a single `settings` object that every other module imports.
    4. Calls validate() at import time — so the server fails immediately
       at startup if config is broken, not silently 10 minutes later when
       a user triggers the broken code path.

PRODUCTION PRINCIPLE — "Fail loud at boot, not silent at runtime":
    Bad:  Server starts. User asks a question. Server returns empty answer.
          You have no idea why. You spend 2 hours debugging.
    Good: Server refuses to start. Prints exactly what's wrong. You fix it
          in 2 minutes and restart.

HOW OTHER MODULES USE THIS:
    # Instead of scattered os.getenv() calls everywhere:
    from src.config import settings
    token = settings.HF_TOKEN
    data_dir = settings.DATA_DIR
"""

import os
import sys
import logging
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Load the .env file before we read any env vars.
# python-dotenv reads the file and sets the variables into os.environ,
# so all subsequent os.getenv() calls will see these values.
# If .env doesn't exist, this is a no-op (won't crash).
load_dotenv()

# ---------------------------------------------------------------------------
# The Settings dataclass
# ---------------------------------------------------------------------------
# A dataclass is Python's clean way to define a plain data-holding class.
# It auto-generates __init__, __repr__, and __eq__ for you.
#
# Using a dataclass instead of a raw dict means:
#   - settings.HF_TOKEN  (attribute access — typo-safe, IDE autocomplete)
#   - vs settings["HF_TOKEN"]  (dict access — silent KeyError on typos)
#
# The `field(default=...)` syntax is used for fields that have defaults
# (i.e., optional configuration values).

@dataclass
class Settings:
    # ---- Required ----
    # These MUST be set. validate() will abort startup if they're missing.
    HF_TOKEN: str

    # ---- Derived / with defaults ----
    # BASE_DIR is always the root of the repo (parent of src/).
    # We compute it from this file's own location so it works regardless of
    # where the user runs the command from (fixes the CWD bug in the prototype).
    BASE_DIR: str = field(default_factory=lambda: (
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ))

    # DATA_DIR can be overridden via env var, but defaults to <repo>/data
    DATA_DIR: str = ""          # filled in by _apply_defaults()

    # Where trained GNN embeddings are saved/loaded from
    MODELS_DIR: str = ""        # filled in by _apply_defaults()

    # Knowledge graph tuning — exposed here so it can be changed without
    # touching core.py code
    KG_JACCARD_THRESHOLD: float = 0.25

    # Logging level — INFO in prod, DEBUG locally for verbose output
    LOG_LEVEL: str = "INFO"


# ---------------------------------------------------------------------------
# Internal helpers — not called directly by other modules
# ---------------------------------------------------------------------------

def _build_settings() -> Settings:
    """
    Reads from os.environ and builds the Settings object.
    Called once at module load time. Not called directly by other modules.
    """
    # Read optional env vars with defaults
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    data_dir = os.getenv("DATA_DIR") or os.path.join(base_dir, "data")
    models_dir = os.path.join(base_dir, "models")

    threshold_raw = os.getenv("KG_JACCARD_THRESHOLD", "0.25")
    try:
        threshold = float(threshold_raw)
    except ValueError:
        # If someone sets KG_JACCARD_THRESHOLD=banana in .env, use the safe default
        threshold = 0.25

    log_level = os.getenv("LOG_LEVEL", "INFO").upper()

    return Settings(
        HF_TOKEN=os.getenv("HF_TOKEN", ""),   # empty string if not set
        BASE_DIR=base_dir,
        DATA_DIR=data_dir,
        MODELS_DIR=models_dir,
        KG_JACCARD_THRESHOLD=threshold,
        LOG_LEVEL=log_level,
    )


def _validate(s: Settings) -> None:
    """
    Validates the settings object. If anything is wrong, prints a clear
    human-readable error message and calls sys.exit(1).

    sys.exit(1) immediately stops the Python process with exit code 1,
    which signals to the operating system (and Docker, systemd, etc.) that
    the process failed. This is how all production servers signal startup
    failure — the process manager sees exit code 1 and knows not to route
    traffic to this instance.

    WHY NOT RAISE AN EXCEPTION?
    We could raise, but exceptions can be accidentally caught somewhere
    up the call stack. sys.exit() cannot be caught (except by BaseException
    handlers, which nobody writes). It's the strongest possible signal.
    """
    errors = []

    # --- HF_TOKEN ---
    # We only warn, not error, because the system can still run in
    # degraded mode (TF-IDF retrieval + no MCQ generation).
    # This matches the ModelManager behaviour in core.py.
    if not s.HF_TOKEN:
        # Not a hard error — just warn. The ModelManager will handle it.
        pass  # warning is logged below

    # --- DATA_DIR ---
    # This IS a hard error. Without data, the entire system is useless.
    if not os.path.isdir(s.DATA_DIR):
        errors.append(
            f"  ✗ DATA_DIR does not exist: {s.DATA_DIR}\n"
            f"      → Create the directory, add your JSON files, or set DATA_DIR in .env"
        )

    # --- JSON files inside DATA_DIR ---
    if os.path.isdir(s.DATA_DIR):
        json_files = [f for f in os.listdir(s.DATA_DIR) if f.endswith(".json")]
        if not json_files:
            errors.append(
                f"  ✗ DATA_DIR exists but contains no .json files: {s.DATA_DIR}\n"
                f"      → Add your dental knowledge JSON files to this directory"
            )

    # --- Jaccard threshold range ---
    if not (0.0 < s.KG_JACCARD_THRESHOLD <= 1.0):
        errors.append(
            f"  ✗ KG_JACCARD_THRESHOLD={s.KG_JACCARD_THRESHOLD} is out of range.\n"
            f"      → Must be between 0.0 (exclusive) and 1.0 (inclusive)"
        )

    # --- Print and exit if there are hard errors ---
    # We print directly here (before logging is configured) because this
    # runs at import time, before any logger setup.
    if errors:
        print("\n" + "=" * 60)
        print("DentalQuest startup failed — configuration errors:\n")
        for err in errors:
            print(err)
        print("\nSee .env.example for all required variables.")
        print("=" * 60 + "\n")
        sys.exit(1)

    # --- Non-fatal warnings (printed but don't stop startup) ---
    if not s.HF_TOKEN:
        print(
            "[CONFIG WARN] HF_TOKEN is not set.\n"
            "              MedGemma will be disabled. MCQ generation will be unavailable.\n"
            "              Add HF_TOKEN to your .env file to enable it."
        )


# ---------------------------------------------------------------------------
# Module-level execution — this runs once when any file does:
#   from src.config import settings
# ---------------------------------------------------------------------------
# This is the key design decision: validation happens at import time.
# The moment the server process starts and imports this module,
# _validate() runs. If config is broken, the server never starts.
# If it passes, `settings` is a fully validated, ready-to-use object.

settings: Settings = _build_settings()
_validate(settings)


# ---------------------------------------------------------------------------
# Logging configuration — done here after settings is built
# ---------------------------------------------------------------------------
# We configure the root logger once here. Every other module gets a child
# logger via logging.getLogger(__name__), which inherits this format.
# This replaces the logging.basicConfig() that was in core.py.
#
# WHY CONFIGURE LOGGING IN config.py?
# Because the log level (DEBUG vs INFO) is a configuration value —
# it should be controlled by the same system that controls everything else.

_LOG_LEVEL_MAP = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}

logging.basicConfig(
    level=_LOG_LEVEL_MAP.get(settings.LOG_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# A logger for this module itself (for debugging config loading)
_logger = logging.getLogger(__name__)
_logger.info(f"Configuration loaded. DATA_DIR={settings.DATA_DIR}, LOG_LEVEL={settings.LOG_LEVEL}")
if settings.HF_TOKEN:
    _logger.info("HF_TOKEN is set. MedGemma will be available on first request.")
