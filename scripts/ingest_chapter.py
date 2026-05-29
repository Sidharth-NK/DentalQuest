#!/usr/bin/env python3
"""
scripts/ingest_chapter.py
Offline PDF ingestion pipeline — converts raw extracted chapter text
into the knowledge graph the AI system uses.

Usage:
    python scripts/ingest_chapter.py data/chapters/ch01_raw.txt --chapter ch01
    python scripts/ingest_chapter.py data/chapters/ch02_raw.txt --chapter ch02
    python scripts/ingest_chapter.py data/chapters/ch03_raw.txt --chapter ch03
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import pickle
import re
import string
import sys
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------------------
# Project bootstrap
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / "backend" / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)-30s  %(levelname)-8s  %(message)s",
)
logger = logging.getLogger("dentalquest.ingest")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DATA_DIR = PROJECT_ROOT / "data"
CHAPTERS_DIR = DATA_DIR / "chapters"
INDEXES_DIR = DATA_DIR / "indexes"

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "are", "were", "be",
    "been", "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "could", "should", "may", "might", "shall", "can", "need",
    "that", "which", "who", "whom", "this", "these", "those", "it", "its",
    "not", "no", "nor", "so", "if", "then", "than", "too", "very", "just",
    "about", "above", "after", "again", "all", "also", "any", "because",
    "before", "between", "both", "each", "few", "more", "most", "other",
    "some", "such", "only", "own", "same", "into", "over", "under",
    "until", "while", "during", "through", "their", "there", "they",
    "them", "what", "when", "where", "here", "how", "many", "much",
    "used", "using", "uses", "based", "within", "without", "since",
    "often", "well", "however", "although", "thus", "therefore",
}

# Chapter title lookup (matches Supabase seed data)
CHAPTER_TITLES = {
    "ch01": "The Genesis and Evolution of Cone-Beam Computed Tomography",
    "ch02": "The X-Ray Tube: Principles, Engineering and CBCT Practice",
    "ch03": "Image Acquisition: Sensors, Field of View, and the Formation of the Digital Volume",
}

# Block markers — every pattern that signals a new content block.
# Used as stop-conditions when extracting multi-line blocks.
_BLOCK_MARKERS = [
    r'Definition:',
    r'Clinical Correlation:',
    r'Common Misconception:',
    r'Failure Mode:',
    r'Historical Note:',
    r'Did You Know\?',
    r'Key Concept:',
    r'Clinical Note:',
    r'Chapter Summary',
    r'Self-Assessment Questions',
    r'References\b',
    r'Table\s+\d+\.\d+',
    r'\d+\.\d+(?:\.\d+)?\s+[A-Z]',      # section numbers like 1.0.1, 2.3
]
BLOCK_STOP = '|'.join(_BLOCK_MARKERS)


# ═══════════════════════════════════════════════════════════════════════
# Step 1 — Clean the raw text
# ═══════════════════════════════════════════════════════════════════════
def clean_raw_text(raw: str) -> str:
    """Remove image tags, garbled pages, and post-summary appendix material."""
    # Remove <image:...> and <image: DeviceRGB,...> lines
    lines = [ln for ln in raw.splitlines()
             if not re.match(r'\s*<image[:\s].*>', ln)]
    text = "\n".join(lines)

    # Split by page markers
    page_pattern = r'---\s*Page\s+\d+\s*---'
    parts = re.split(page_pattern, text)

    clean_pages: list[str] = []
    for page in parts:
        if not page.strip():
            continue
        total = len(page)
        if total == 0:
            continue
        bad = sum(1 for c in page
                  if ord(c) > 127 or (ord(c) < 32 and c not in "\n\r\t"))
        if bad / total > 0.3:
            logger.warning("Discarding garbled page (%.1f%% non-ASCII)",
                           bad / total * 100)
            continue
        clean_pages.append(page)

    text = "\n".join(clean_pages)

    # Trim everything after "Self-Assessment Questions" — not concept material
    idx = text.find("Self-Assessment Questions")
    if idx != -1:
        text = text[:idx].strip()

    return text


# ═══════════════════════════════════════════════════════════════════════
# Step 2 — Extract structured content
# ═══════════════════════════════════════════════════════════════════════
def _extract_noun_phrases(text: str) -> list[str]:
    """Simple frequency-based keyword extraction."""
    words = re.findall(r'\b[A-Za-z][A-Za-z\-]{3,}\b', text)
    words = [w.lower() for w in words if w.lower() not in STOPWORDS and len(w) > 4]
    counter = Counter(words)
    return [w for w, _ in counter.most_common(8)]


def _extract_multiline_bullets(block: str) -> list[str]:
    """Split a block into multi-line bullet items (• delimited)."""
    parts = re.split(r'\n\s*•\s*', block)
    result = []
    for b in parts:
        b = re.sub(r'^[•\-\*]\s*', '', b)
        b = re.sub(r'\s+', ' ', b).strip()
        if b and len(b) > 10:
            result.append(b)
    return result


def extract_chapter_objectives(text: str) -> list[str]:
    """Bullet list after 'Chapter Objectives' before first section heading."""
    pat = r'Chapter\s+Objectives\s*\n(.*?)(?=\n\d+\.\d+\s+[A-Z]|\Z)'
    m = re.search(pat, text, re.DOTALL | re.IGNORECASE)
    if not m:
        return []
    return _extract_multiline_bullets(m.group(1))


def _extract_block(text: str, marker: str) -> list[dict]:
    """Generic extractor for named blocks.

    Finds blocks starting with `marker Title\\n` and collects body text
    until the next recognised block marker.
    """
    results: list[dict] = []
    escaped = re.escape(marker)
    pat = (
        rf'{escaped}\s*(.+?)\n'
        rf'((?:(?!{BLOCK_STOP}).)+)'
    )
    for m in re.finditer(pat, text, re.DOTALL):
        name = m.group(1).strip().rstrip(".")
        expl = re.sub(r'\s+', ' ', m.group(2)).strip()
        if len(expl) < 20:
            continue
        results.append({"concept": name, "explanation": expl})
    return results


def extract_definition_boxes(text: str) -> list[dict]:
    """Blocks starting with 'Definition:' followed by concept + explanation."""
    defs = _extract_block(text, "Definition:")
    for d in defs:
        d["source_box"] = "definition"
        d["keywords"] = _extract_noun_phrases(d["explanation"])
    return defs


def extract_sections(text: str) -> list[dict]:
    """Split by section-number patterns (e.g. 1.0.1, 1.1, 2.3)."""
    sec_pat = r'(\d+\.\d+(?:\.\d+)?)\s+([A-Z].*?)(?:\n)'
    matches = list(re.finditer(sec_pat, text))
    sections: list[dict] = []
    for i, m in enumerate(matches):
        sec_num = m.group(1)
        title = m.group(2).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        # Stop at major section boundaries
        for stop in ("Chapter Summary", "Chapter Objectives",
                      "Self-Assessment Questions", "References"):
            idx = body.find(stop)
            if idx != -1:
                body = body[:idx].strip()
        sections.append({
            "section": sec_num,
            "title": title,
            "body": re.sub(r'\s+', ' ', body),
        })
    return sections


def extract_clinical_correlations(text: str) -> list[dict]:
    """Blocks starting with 'Clinical Correlation:'."""
    corrs = _extract_block(text, "Clinical Correlation:")
    for c in corrs:
        c["source_box"] = "clinical_correlation"
    return corrs


def extract_additional_blocks(text: str) -> list[dict]:
    """Extract Common Misconception, Failure Mode, Historical Note,
    Key Concept, and Clinical Note blocks."""
    additional: list[dict] = []
    markers = {
        "Common Misconception:": "misconception",
        "Failure Mode:": "failure_mode",
        "Historical Note:": "historical_note",
        "Key Concept:": "key_concept",
        "Clinical Note:": "clinical_note",
    }
    for marker, source_type in markers.items():
        blocks = _extract_block(text, marker)
        for b in blocks:
            b["source_box"] = source_type
            b["keywords"] = _extract_noun_phrases(b["explanation"])
            additional.append(b)
    return additional


def extract_chapter_summary(text: str) -> list[str]:
    """Bullet list in Chapter Summary section."""
    pat = r'Chapter\s+Summary[:\s].*?\n(.*?)(?=Self-Assessment|References|\Z)'
    m = re.search(pat, text, re.DOTALL | re.IGNORECASE)
    if not m:
        return []
    return _extract_multiline_bullets(m.group(1))


# ═══════════════════════════════════════════════════════════════════════
# Step 3 — Build concept list
# ═══════════════════════════════════════════════════════════════════════
def build_concept_list(
    definitions: list[dict],
    sections: list[dict],
    correlations: list[dict],
    additional: list[dict],
    chapter_slug: str,
) -> list[dict]:
    concepts: list[dict] = []
    defined_names: set[str] = set()

    # Definition box concepts (highest confidence)
    for d in definitions:
        d["chapter"] = chapter_slug
        concepts.append(d)
        defined_names.add(d["concept"].lower())

    # Clinical correlations
    for c in correlations:
        c["chapter"] = chapter_slug
        c["keywords"] = _extract_noun_phrases(c["explanation"])
        concepts.append(c)
        defined_names.add(c["concept"].lower())

    # Additional blocks (misconceptions, failure modes, etc.)
    for a in additional:
        a["chapter"] = chapter_slug
        concepts.append(a)
        defined_names.add(a["concept"].lower())

    # Section concepts — only if no definition/other box already covers it
    for s in sections:
        if s["title"].lower() in defined_names:
            continue
        body = s["body"]
        sentences = re.split(r'(?<=[.!?])\s+', body)
        explanation = " ".join(sentences[:3]) if sentences else body[:300]
        concepts.append({
            "concept": s["title"],
            "explanation": explanation,
            "chapter": chapter_slug,
            "keywords": _extract_noun_phrases(explanation),
            "source_box": "section",
            "section": s["section"],
        })

    # Deduplicate by concept name
    seen: set[str] = set()
    unique: list[dict] = []
    for c in concepts:
        key = c["concept"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


# ═══════════════════════════════════════════════════════════════════════
# Step 4 — Generate / enrich keywords
# ═══════════════════════════════════════════════════════════════════════
def enrich_keywords(concepts: list[dict]) -> list[dict]:
    for c in concepts:
        kw = c.get("keywords", [])
        if len(kw) < 4:
            extra = _extract_noun_phrases(c["explanation"])
            merged = list(dict.fromkeys(kw + extra))
            c["keywords"] = merged[:8]
    return concepts


# ═══════════════════════════════════════════════════════════════════════
# Step 5 — Output JSON
# ═══════════════════════════════════════════════════════════════════════
def write_concepts_json(
    concepts: list[dict],
    chapter_slug: str,
    chapter_title: str,
) -> str:
    out_dir = CHAPTERS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    output = {
        "chapter": chapter_slug,
        "title": chapter_title,
        "concepts": concepts,
    }
    path = out_dir / f"{chapter_slug}_concepts.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    logger.info("Wrote %d concepts → %s", len(concepts), path)
    return str(path)


# ═══════════════════════════════════════════════════════════════════════
# Step 6 — Load into Supabase
# ═══════════════════════════════════════════════════════════════════════
def load_to_supabase(concepts: list[dict], chapter_slug: str) -> None:
    try:
        from backend.services.supabase_service import supabase
    except Exception:
        supabase = None

    if supabase is None:
        logger.warning("Supabase not configured — skipping DB insert.")
        return

    try:
        # Look up the chapter_id
        ch_resp = (
            supabase.table("chapters")
            .select("id")
            .eq("slug", chapter_slug)
            .single()
            .execute()
        )
        if not ch_resp.data:
            logger.error("Chapter '%s' not found in Supabase.", chapter_slug)
            return
        chapter_id = ch_resp.data["id"]

        # Delete existing concepts for this chapter (re-runnable)
        supabase.table("concepts").delete().eq("chapter_id", chapter_id).execute()
        logger.info("Cleared existing concepts for %s.", chapter_slug)

        # Insert new concepts
        rows = []
        for c in concepts:
            rows.append({
                "chapter_id": chapter_id,
                "name": c["concept"],
                "explanation": c["explanation"],
                "keywords": c.get("keywords", []),
            })

        if rows:
            supabase.table("concepts").insert(rows).execute()
            logger.info("Inserted %d concepts into Supabase for %s.",
                         len(rows), chapter_slug)
    except Exception as exc:
        logger.warning("Supabase insert failed (network?): %s", exc)


# ═══════════════════════════════════════════════════════════════════════
# Step 7 — Build FAISS index
# ═══════════════════════════════════════════════════════════════════════
def build_faiss_index(concepts: list[dict], chapter_slug: str) -> bool:
    """Build FAISS index from concepts using the existing Retriever."""
    INDEXES_DIR.mkdir(parents=True, exist_ok=True)

    try:
        from backend.core.core import (
            build_flat_kb, build_knowledge_graph, Retriever,
        )
    except ImportError as exc:
        logger.warning("Could not import core pipeline: %s", exc)
        return False

    # Build flat KB entries in the format core.py expects
    entries = []
    for i, c in enumerate(concepts):
        entries.append({
            "concept": c["concept"],
            "explanation": c["explanation"],
            "chapter": c["chapter"],
            "keywords": c.get("keywords", []),
            "id": f"{c['chapter']}_{i}",
        })

    kb = build_flat_kb(entries)
    if not kb:
        logger.warning("Empty KB — cannot build FAISS index.")
        return False

    kg = build_knowledge_graph(kb)
    logger.info("Knowledge graph: %d nodes, %d edges.",
                kg.number_of_nodes(), kg.number_of_edges())

    retriever = Retriever(kb)

    # Save FAISS index
    if retriever.faiss_index is not None:
        import faiss as faiss_lib
        idx_path = INDEXES_DIR / f"{chapter_slug}_faiss.index"
        faiss_lib.write_index(retriever.faiss_index, str(idx_path))
        logger.info("FAISS index → %s", idx_path)
    elif retriever.emb_matrix is not None:
        logger.info("No FAISS available — saving numpy embeddings only.")
    else:
        logger.warning("No embeddings generated — TF-IDF only mode.")

    # Save embeddings
    if retriever.emb_matrix is not None:
        emb_path = INDEXES_DIR / f"{chapter_slug}_embeddings.pkl"
        with open(emb_path, "wb") as f:
            pickle.dump({"embeddings": retriever.emb_matrix, "kb": kb}, f)
        logger.info("Embeddings → %s", emb_path)
        return True

    return False


# ═══════════════════════════════════════════════════════════════════════
# Validation & Summary Report
# ═══════════════════════════════════════════════════════════════════════
def _fuzzy_match(needle: str, haystack_items: list[str]) -> bool:
    """Check if any concept name partially matches a needle string."""
    needle_lower = needle.lower()
    needle_words = set(re.findall(r'\b\w{4,}\b', needle_lower))
    for item in haystack_items:
        item_lower = item.lower()
        if item_lower in needle_lower or needle_lower in item_lower:
            return True
        item_words = set(re.findall(r'\b\w{4,}\b', item_lower))
        if needle_words & item_words:
            return True
    return False


def print_summary(
    chapter_slug: str,
    concepts: list[dict],
    objectives: list[str],
    summary_bullets: list[str],
    n_additional: int,
) -> None:
    concept_names = [c["concept"] for c in concepts]
    n_def = sum(1 for c in concepts if c.get("source_box") == "definition")
    n_sec = sum(1 for c in concepts if c.get("source_box") == "section")
    n_cc = sum(1 for c in concepts
               if c.get("source_box") == "clinical_correlation")

    obj_covered = sum(1 for o in objectives
                      if _fuzzy_match(o, concept_names))
    sum_covered = sum(1 for s in summary_bullets
                      if _fuzzy_match(s, concept_names))

    faiss_exists = (INDEXES_DIR / f"{chapter_slug}_faiss.index").exists()
    emb_exists = (INDEXES_DIR / f"{chapter_slug}_embeddings.pkl").exists()

    print("\n" + "=" * 60)
    print(f"  SUMMARY REPORT — {chapter_slug}")
    print("=" * 60)
    print(f"  Total concepts extracted  : {len(concepts)}")
    print(f"  Definition boxes          : {n_def}")
    print(f"  Section concepts          : {n_sec}")
    print(f"  Clinical correlations     : {n_cc}")
    print(f"  Additional blocks         : {n_additional}")
    print(f"  Chapter objectives        : {len(objectives)}")
    print(f"    └─ covered by concepts  : {obj_covered}/{len(objectives)}")
    print(f"  Summary bullets           : {len(summary_bullets)}")
    print(f"    └─ covered by concepts  : {sum_covered}/{len(summary_bullets)}")
    print(f"  FAISS index exists        : {'✅' if faiss_exists else '❌'}")
    print(f"  Embeddings file exists    : {'✅' if emb_exists else '❌'}")
    if len(concepts) < 8:
        print(f"  ⚠️  Fewer than 8 concepts — check raw text quality.")
    print("=" * 60 + "\n")


# ═══════════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════════
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest a raw chapter text file into the DentalQuest KG.")
    parser.add_argument("input_file", help="Path to the raw chapter text file.")
    parser.add_argument("--chapter", required=True,
                        help="Chapter slug, e.g. ch01")
    args = parser.parse_args()

    chapter_slug = args.chapter
    chapter_title = CHAPTER_TITLES.get(
        chapter_slug,
        f"Chapter {chapter_slug}",
    )

    # Read raw text
    input_path = Path(args.input_file)
    if not input_path.exists():
        logger.error("Input file not found: %s", input_path)
        sys.exit(1)

    raw = input_path.read_text(encoding="utf-8")
    logger.info("Read %d chars from %s", len(raw), input_path)

    # Step 1 — Clean
    text = clean_raw_text(raw)
    logger.info("After cleaning: %d chars", len(text))

    # Step 2 — Extract
    objectives = extract_chapter_objectives(text)
    logger.info("Objectives: %d", len(objectives))

    definitions = extract_definition_boxes(text)
    logger.info("Definition boxes: %d", len(definitions))

    sections = extract_sections(text)
    logger.info("Sections: %d", len(sections))

    correlations = extract_clinical_correlations(text)
    logger.info("Clinical correlations: %d", len(correlations))

    additional = extract_additional_blocks(text)
    logger.info("Additional blocks (misconceptions, etc.): %d", len(additional))

    summary_bullets = extract_chapter_summary(text)
    logger.info("Summary bullets: %d", len(summary_bullets))

    # Step 3 — Build concept list
    concepts = build_concept_list(definitions, sections, correlations,
                                  additional, chapter_slug)
    logger.info("Concepts (after dedup): %d", len(concepts))

    # Step 4 — Enrich keywords
    concepts = enrich_keywords(concepts)

    # Step 5 — Write JSON
    json_path = write_concepts_json(concepts, chapter_slug, chapter_title)

    # Step 6 — Load into Supabase
    load_to_supabase(concepts, chapter_slug)

    # Step 7 — Build FAISS index
    build_faiss_index(concepts, chapter_slug)

    # Summary report
    print_summary(chapter_slug, concepts, objectives, summary_bullets,
                  len(additional))


if __name__ == "__main__":
    main()
