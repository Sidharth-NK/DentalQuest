"""
backend/services/ingest_service.py
Service for dynamically ingesting, parsing, and seeding custom study materials
(PDFs, Slide Decks, and Audio Lectures) using the Gemini API.
"""
from __future__ import annotations

import os
import re
import json
import logging
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field

from backend.core.config import PROJECT_ROOT, DATA_DIR, CHAPTERS_DIR
from backend.services.supabase_service import supabase
from backend.services.ai_service import _get_gemini_client, ModelManager
from backend.core.core import build_flat_kb, build_knowledge_graph

logger = logging.getLogger("dentalquest.ingest_service")

# --- Structured Output Schema for Gemini ---
class ConceptDetail(BaseModel):
    concept: str = Field(description="Name of the concept, short and precise (e.g. 'Anode Heat Storage', 'Jaccard Index')")
    explanation: str = Field(description="Detailed, comprehensive explanation based ONLY on the provided material (at least 3 detailed sentences)")
    source_box: str = Field(description="The source block style: must be one of: 'definition', 'clinical_correlation', 'misconception', 'failure_mode', 'key_concept', 'clinical_note', or 'section'")
    keywords: List[str] = Field(description="4 to 8 key technical keywords or nouns related to this concept")

class ExtractedConcepts(BaseModel):
    concepts: List[ConceptDetail]

# --- Ingestion Pipeline Helper ---
def generate_slug(title: str) -> str:
    """Generate a clean URL-friendly slug from a title."""
    slug = title.lower().strip()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)
    slug = re.sub(r'[\s-]+', '-', slug)
    return slug

def process_and_ingest_material(
    title: str,
    file_path: str,
    mime_type: str
) -> Dict[str, Any]:
    """
    1. Upload study material to the Gemini Files API.
    2. Prompt Gemini to extract structured concepts based on the material.
    3. Generate a new chapter in Supabase.
    4. Save the concepts into the concepts table.
    5. Save the concepts JSON file to disk under data/chapters/.
    6. Dynamically update the ModelManager singleton to avoid server restarts.
    """
    client = _get_gemini_client()
    if client is None:
        raise ValueError("Gemini API key is missing or invalid.")

    if supabase is None:
        raise ValueError("Supabase client is not initialized or configured.")

    # Step 1: Upload the file to Gemini Files API
    logger.info("Uploading file to Gemini Files API: %s (%s)", file_path, mime_type)
    uploaded_file = None
    try:
        uploaded_file = client.files.upload(file=file_path)
        logger.info("File uploaded successfully. Remote name: %s", uploaded_file.name)
    except Exception as exc:
        logger.error("Failed to upload file to Gemini: %s", exc)
        raise ValueError(f"Failed to upload file to Gemini: {exc}")

    # Step 2: Query Gemini to parse the document using the response_schema
    logger.info("Parsing file using Gemini 3.5 Flash...")
    prompt = """
You are an expert dental radiology and maxillofacial diagnostics professor.
Analyze this uploaded study material (it could be a raw textbook chapter, lecture slides, or a recorded audio transcript) and extract all core learning concepts.
For each concept, extract:
1. "concept": The precise concept name (short, specific, e.g. "Space Charge Effect", "Cone-Beam Sensor").
2. "explanation": A detailed, high-quality, scientifically rich explanation based *only* on the provided study material (minimum of 3 full sentences).
3. "source_box": The matching block style (choose 'definition' for core terms, 'clinical_correlation' for diagnostic impact, 'misconception' for common errors, 'failure_mode' for image artifacts, or 'section' for general paragraphs).
4. "keywords": 4 to 8 technical keywords related to the concept.

Extract as many concepts as are relevant (aim for 10-15 key concepts). Be highly thorough.
"""
    try:
        from google.genai import types
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExtractedConcepts,
            temperature=0.1,
        )
        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=[uploaded_file, prompt],
            config=config,
        )

        # Parse the JSON response
        data = json.loads(response.text)
        concepts = data.get("concepts", [])
        logger.info("Extracted %d concepts from Gemini.", len(concepts))
    except Exception as exc:
        logger.error("Gemini failed to extract concepts: %s", exc)
        raise ValueError(f"Failed to parse study material: {exc}")
    finally:
        # Always delete the file from Gemini to save space and maintain privacy
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
                logger.info("Deleted remote Gemini file: %s", uploaded_file.name)
            except Exception as e:
                logger.warning("Failed to delete remote Gemini file: %s", e)

    if not concepts:
        raise ValueError("Gemini returned zero concepts. Check the file content.")

    # Step 3: Register new chapter in Supabase
    slug = generate_slug(title)
    
    # Check if a chapter with this slug already exists to prevent duplicates
    existing = supabase.table("chapters").select("id, chapter_number").eq("slug", slug).execute()
    if existing.data:
        chapter_id = existing.data[0]["id"]
        chapter_number = existing.data[0]["chapter_number"]
        logger.info("Using existing chapter: %s (id: %s)", title, chapter_id)
    else:
        # Determine next chapter number
        num_res = supabase.table("chapters").select("chapter_number").order("chapter_number", desc=True).limit(1).execute()
        next_number = 1
        if num_res.data:
            next_number = num_res.data[0]["chapter_number"] + 1

        ch_insert = supabase.table("chapters").insert({
            "title": title,
            "slug": slug,
            "chapter_number": next_number,
            "description": f"Custom uploaded study material: {title}"
        }).execute()
        
        if not ch_insert.data:
            raise ValueError("Failed to create chapter in Supabase.")
        
        chapter_id = ch_insert.data[0]["id"]
        chapter_number = next_number
        logger.info("Created new chapter: %s (number: %d)", title, chapter_number)

    # Step 4: Insert concepts into Supabase
    # Clear existing concepts first if updating an existing chapter
    if existing.data:
        supabase.table("concepts").delete().eq("chapter_id", chapter_id).execute()

    rows = []
    for c in concepts:
        rows.append({
            "chapter_id": chapter_id,
            "name": c["concept"],
            "explanation": c["explanation"],
            "keywords": c["keywords"]
        })

    if rows:
        supabase.table("concepts").insert(rows).execute()
        logger.info("Inserted %d concepts into Supabase.", len(rows))

    # Step 5: Save JSON file to disk under data/chapters/
    # This ensures that future server restarts also load this new chapter
    concepts_out = []
    for c in concepts:
        concepts_out.append({
            "concept": c["concept"],
            "explanation": c["explanation"],
            "keywords": c["keywords"],
            "chapter": slug,
            "source_box": c["source_box"]
        })

    out_payload = {
        "chapter": slug,
        "title": title,
        "concepts": concepts_out
    }
    
    Path(CHAPTERS_DIR).mkdir(parents=True, exist_ok=True)
    json_path = os.path.join(CHAPTERS_DIR, f"{slug}_concepts.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(out_payload, f, indent=2, ensure_ascii=False)
    logger.info("Saved concepts JSON to disk: %s", json_path)

    # Step 6: Dynamically inject into ModelManager runtime singleton
    mm = ModelManager()
    if mm.is_ready:
        logger.info("Dynamically updating ModelManager KB and Knowledge Graph...")
        new_kb_entries = []
        for i, c in enumerate(concepts_out):
            new_kb_entries.append({
                "id": f"{slug}_{i}",
                "chapter": slug,
                "concept": c["concept"],
                "explanation": c["explanation"],
                "keywords": c["keywords"]
            })
        
        flat_new = build_flat_kb(new_kb_entries)
        
        # Remove any older items with the same chapter slug
        mm.system["kb"] = [e for e in mm.system["kb"] if e.get("chapter", "").lower() != slug.lower()]
        
        # Append the new ones
        mm.system["kb"].extend(flat_new)
        
        # Re-build the networkx Knowledge Graph
        mm.system["kg"] = build_knowledge_graph(mm.system["kb"])
        
        # Flush the retriever cache for this slug so a new one is built next request
        if slug in mm._retrievers:
            del mm._retrievers[slug]
        logger.info("ModelManager runtime updated successfully.")

    return {
        "chapter_id": chapter_id,
        "title": title,
        "slug": slug,
        "chapter_number": chapter_number,
        "concept_count": len(concepts)
    }
