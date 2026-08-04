import os
import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Sequence
import time

import httpx
import psycopg
import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

LLM_MODEL = os.getenv("LLM_MODEL", "gemma4:latest")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://readingrag:readingrag@postgres:5432/readingrag"
)
READING_NOTES_DIR = os.getenv(
    "READING_NOTES_DIR", "/vault/READING JOURNAL/READING_NOTES"
)
VAULT_DIR = os.getenv("VAULT_DIR", "/vault")
READING_OUTPUT_DIR = os.getenv("READING_OUTPUT_DIR", "/output")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")

app = FastAPI(title="ReadingRAG")

class IngestResponse(BaseModel):
    files_seen: int
    files_indexed: int
    files_unchanged: int
    files_deleted: int
    chunks_indexed: int

class DraftRequest(BaseModel):
    query: str
    top_k: int = 5
    title: str | None = None
    tag: str | None = None

class DraftResponse(BaseModel):
    context: List[str]
    sources: List[str]
    draft: str
    output_file: str

@dataclass(frozen=True)
class ScannedFile:
    source_file: str
    content_hash: str
    chunks: List[str]
    metadata: Dict[str, Any]
    tags: List[str]
    note_date: date | None
    obsidian_links: List[str]
    relative_folder: str

def get_conn():
    conn = psycopg.connect(DATABASE_URL)
    register_vector(conn)
    return conn

def init_db():
    last_error = None

    for attempt in range(20):
        try:
            with psycopg.connect(DATABASE_URL) as conn:
                with conn.cursor() as cur:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                conn.commit()
                register_vector(conn)
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS reading_files (
                            source_file TEXT PRIMARY KEY,
                            content_hash TEXT NOT NULL,
                            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                            tags TEXT[] NOT NULL DEFAULT '{}',
                            note_date DATE,
                            obsidian_links TEXT[] NOT NULL DEFAULT '{}',
                            relative_folder TEXT NOT NULL DEFAULT '',
                            indexed_at TIMESTAMPTZ NOT NULL DEFAULT now()
                        );
                    """)
                    cur.execute("""
                        ALTER TABLE reading_files
                            ADD COLUMN IF NOT EXISTS metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                            ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}',
                            ADD COLUMN IF NOT EXISTS note_date DATE,
                            ADD COLUMN IF NOT EXISTS obsidian_links TEXT[] NOT NULL DEFAULT '{}',
                            ADD COLUMN IF NOT EXISTS relative_folder TEXT NOT NULL DEFAULT '';
                    """)
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS reading_chunks (
                            id BIGSERIAL PRIMARY KEY,
                            source_file TEXT NOT NULL,
                            chunk_hash TEXT NOT NULL UNIQUE,
                            chunk_text TEXT NOT NULL,
                            embedding vector(768),
                            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                        );
                    """)
                conn.commit()
            return
        except psycopg.OperationalError as e:
            last_error = e
            time.sleep(1)

    raise last_error

def chunk_text(text: str, max_chars: int = 1200) -> List[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""
    for para in paragraphs:
        candidate = current + "\n\n" + para if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            if len(para) <= max_chars:
                current = para
            else:
                for i in range(0, len(para), max_chars):
                    chunks.append(para[i:i + max_chars])
                current = ""
    if current:
        chunks.append(current)
    return chunks

def json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value

def split_frontmatter(text: str) -> tuple[Dict[str, Any], str]:
    match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.DOTALL)
    if not match:
        return {}, text
    try:
        loaded = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    if not isinstance(loaded, dict):
        return {}, text
    return loaded, text[match.end():]

def extract_tags(metadata: Dict[str, Any], body: str) -> List[str]:
    frontmatter_tags = metadata.get("tags", [])
    if isinstance(frontmatter_tags, str):
        frontmatter_tags = frontmatter_tags.split(",")
    if not isinstance(frontmatter_tags, list):
        frontmatter_tags = []
    tags = [str(tag).strip().lstrip("#") for tag in frontmatter_tags]
    tags.extend(re.findall(r"(?<![\w/])#([\w/-]+)", body))
    return sorted({tag for tag in tags if tag})

def extract_note_date(metadata: Dict[str, Any], file_path: Path) -> date | None:
    for key in ("date", "created", "created_at"):
        value = metadata.get(key)
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                pass
    filename_date = re.search(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", file_path.stem)
    if filename_date:
        try:
            return date.fromisoformat(filename_date.group(1))
        except ValueError:
            pass
    return None

def extract_obsidian_links(body: str) -> List[str]:
    links = []
    for target in re.findall(r"\[\[([^\]]+)\]\]", body):
        target = target.split("|", 1)[0].split("#", 1)[0].strip()
        if target:
            links.append(target)
    return list(dict.fromkeys(links))

def scan_markdown_files(notes_path: Path) -> List[ScannedFile]:
    scanned_files = []
    for file_path in sorted(notes_path.rglob("*.md")):
        text = file_path.read_text(encoding="utf-8")
        metadata, body = split_frontmatter(text)
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        relative_parent = file_path.relative_to(notes_path).parent
        scanned_files.append(
            ScannedFile(
                source_file=str(file_path),
                content_hash=content_hash,
                chunks=chunk_text(body),
                metadata=json_safe(metadata),
                tags=extract_tags(metadata, body),
                note_date=extract_note_date(metadata, file_path),
                obsidian_links=extract_obsidian_links(body),
                relative_folder="" if relative_parent == Path(".") else str(relative_parent),
            )
        )
    return scanned_files

async def embed_texts(texts: List[str]) -> List[List[float]]:
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": texts},
        )
        if resp.status_code == 404:
            # Older Ollama versions expose /api/embeddings and accept one
            # prompt at a time. Keep this fallback for machines not yet updated.
            embeddings = []
            for text in texts:
                legacy_resp = await client.post(
                    f"{OLLAMA_BASE_URL}/api/embeddings",
                    json={"model": EMBED_MODEL, "prompt": text},
                )
                legacy_resp.raise_for_status()
                embeddings.append(legacy_resp.json()["embedding"])
            return embeddings
        resp.raise_for_status()
        return resp.json()["embeddings"]

def get_indexed_file_hashes() -> Dict[str, str]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT source_file, content_hash FROM reading_files;")
            return dict(cur.fetchall())

def apply_index_updates(
    changed_files: Sequence[ScannedFile],
    embeddings_by_file: Sequence[List[List[float]]],
    deleted_files: Sequence[str],
) -> None:
    if len(changed_files) != len(embeddings_by_file):
        raise ValueError("Changed-file and embedding result counts do not match")

    with get_conn() as conn:
        with conn.cursor() as cur:
            for source_file in deleted_files:
                cur.execute("DELETE FROM reading_chunks WHERE source_file = %s;", (source_file,))
                cur.execute("DELETE FROM reading_files WHERE source_file = %s;", (source_file,))

            for scanned_file, embeddings in zip(changed_files, embeddings_by_file):
                if len(scanned_file.chunks) != len(embeddings):
                    raise ValueError(f"Embedding count mismatch for {scanned_file.source_file}")

                cur.execute(
                    "DELETE FROM reading_chunks WHERE source_file = %s;",
                    (scanned_file.source_file,),
                )
                for chunk, embedding in zip(scanned_file.chunks, embeddings):
                    chunk_hash = hashlib.sha256(
                        (scanned_file.source_file + "\n" + chunk).encode("utf-8")
                    ).hexdigest()
                    cur.execute(
                        """
                        INSERT INTO reading_chunks
                            (source_file, chunk_hash, chunk_text, embedding)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (chunk_hash) DO UPDATE
                        SET chunk_text = EXCLUDED.chunk_text,
                            embedding = EXCLUDED.embedding,
                            created_at = now();
                        """,
                        (scanned_file.source_file, chunk_hash, chunk, embedding),
                    )
                cur.execute(
                    """
                    INSERT INTO reading_files
                        (source_file, content_hash, metadata, tags, note_date,
                         obsidian_links, relative_folder)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_file) DO UPDATE
                    SET content_hash = EXCLUDED.content_hash,
                        metadata = EXCLUDED.metadata,
                        tags = EXCLUDED.tags,
                        note_date = EXCLUDED.note_date,
                        obsidian_links = EXCLUDED.obsidian_links,
                        relative_folder = EXCLUDED.relative_folder,
                        indexed_at = now();
                    """,
                    (
                        scanned_file.source_file,
                        scanned_file.content_hash,
                        Jsonb(scanned_file.metadata),
                        scanned_file.tags,
                        scanned_file.note_date,
                        scanned_file.obsidian_links,
                        scanned_file.relative_folder,
                    ),
                )
        conn.commit()

def obsidian_link(source_file: str) -> str:
    source_path = Path(source_file)
    try:
        relative_path = source_path.relative_to(VAULT_DIR)
    except ValueError:
        relative_path = source_path.name
    link_target = str(Path(relative_path).with_suffix(""))
    return f"[[{link_target}]]"

def safe_title(title: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "-", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-")
    return cleaned[:80] or "ReadingRAG Draft"

def build_generation_prompt(query: str, context: Sequence[str]) -> str:
    return (
        "You are a reading and research assistant drafting from the user's private "
        "Obsidian reading notes.\n"
        "Write in Australian English, using Australian spelling, vocabulary, punctuation, "
        "and conventions. Preserve the original wording of direct quotations and titles.\n"
        "Use every source represented in the provided context. Compare and synthesise "
        "the sources rather than relying mainly on the first or most prominent one. "
        "Distinguish an author's claims from the user's "
        "own observations, and retain book, article, and author attribution when present.\n\n"
        "For citations, use the source label attached to each context item. Cite the "
        "Obsidian note reference and page number together when a page number is available, "
        "for example: ([[READING JOURNAL/READING_NOTES/Books/Example]], p. 42). "
        "Do not cite a page number without also naming its source note. If no page number "
        "is available, cite the Obsidian note reference alone.\n\n"
        f"Query: {query}\n\n"
        "Context:\n"
        + "\n\n---\n\n".join(context)
        + "\n\nFollow the requested format and length. Do not invent information that is "
        "not supported by the context."
    )

def publish_draft(title: str, query: str, draft: str, sources: List[str]) -> str:
    output_dir = Path(READING_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    generated_at = datetime.now().astimezone()
    base_name = f"{generated_at:%Y-%m-%d} - {safe_title(title)}"
    prompt_block = "\n".join(f"  {line}" for line in query.splitlines())
    related_entries = "\n".join(f"- {source}" for source in sources)
    content = (
        "---\n"
        "status: draft\n"
        f"generated: {generated_at.isoformat(timespec='seconds')}\n"
        "generator: ReadingRAG\n"
        "prompt: |-\n"
        f"{prompt_block}\n"
        "---\n\n"
        f"# {title}\n\n"
        f"{draft.strip()}\n\n"
        "## Related reading notes\n\n"
        f"{related_entries or '- No source entries were retrieved.'}\n"
    )

    counter = 1
    while True:
        suffix = "" if counter == 1 else f" ({counter})"
        output_path = output_dir / f"{base_name}{suffix}.md"
        try:
            with output_path.open("x", encoding="utf-8") as output_file:
                output_file.write(content)
            return str(output_path)
        except FileExistsError:
            counter += 1

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/ingest", response_model=IngestResponse)
async def ingest():
    notes_path = Path(READING_NOTES_DIR)
    if not notes_path.exists():
        raise HTTPException(
            status_code=400,
            detail=f"Reading notes directory not found: {READING_NOTES_DIR}",
        )

    scanned_files = scan_markdown_files(notes_path)
    indexed_hashes = get_indexed_file_hashes()
    changed_files = [
        scanned_file
        for scanned_file in scanned_files
        if indexed_hashes.get(scanned_file.source_file) != scanned_file.content_hash
    ]
    current_paths = {scanned_file.source_file for scanned_file in scanned_files}
    deleted_files = sorted(set(indexed_hashes) - current_paths)

    embeddings_by_file = []
    for scanned_file in changed_files:
        embeddings = await embed_texts(scanned_file.chunks) if scanned_file.chunks else []
        embeddings_by_file.append(embeddings)

    apply_index_updates(changed_files, embeddings_by_file, deleted_files)

    chunks_indexed = sum(len(scanned_file.chunks) for scanned_file in changed_files)
    return IngestResponse(
        files_seen=len(scanned_files),
        files_indexed=len(changed_files),
        files_unchanged=len(scanned_files) - len(changed_files),
        files_deleted=len(deleted_files),
        chunks_indexed=chunks_indexed,
    )

@app.post("/draft", response_model=DraftResponse)
async def draft(req: DraftRequest):
    query_values = (await embed_texts([req.query]))[0]
    query_embedding = "[" + ",".join(str(value) for value in query_values) + "]"

    with get_conn() as conn:
        with conn.cursor() as cur:
            if req.tag:
                tag = req.tag.strip().lstrip("#")
                cur.execute(
                    """
                    SELECT c.source_file, c.chunk_text
                    FROM reading_chunks AS c
                    JOIN reading_files AS f ON f.source_file = c.source_file
                    WHERE %s = ANY(f.tags)
                    ORDER BY c.embedding <=> %s::vector
                    """,
                    (tag, query_embedding),
                )
            else:
                cur.execute(
                    """
                    SELECT source_file, chunk_text
                    FROM reading_chunks
                    ORDER BY embedding <=> %s::vector
                    """,
                    (query_embedding,),
                )
            rows = cur.fetchall()

    # First include the strongest passage from every source, then add the
    # globally strongest remaining passages up to the requested top_k total.
    selected_rows = []
    selected_sources = set()
    for row in rows:
        if row[0] not in selected_sources:
            selected_rows.append(row)
            selected_sources.add(row[0])
    for row in rows:
        if len(selected_rows) >= max(req.top_k, len(selected_sources)):
            break
        if row not in selected_rows:
            selected_rows.append(row)

    rows = selected_rows
    sources = list(dict.fromkeys(obsidian_link(row[0]) for row in rows))
    context = [
        f"Source note: {obsidian_link(source_file)}\n"
        f"Passage:\n{chunk_text}"
        for source_file, chunk_text in rows
    ]

    prompt = build_generation_prompt(req.query, context)

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={
                "model": LLM_MODEL,
                "prompt": prompt,
                "stream": False,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    draft_text = data["response"]
    title = safe_title(req.title or req.query.splitlines()[0])
    output_file = publish_draft(title, req.query, draft_text, sources)

    return DraftResponse(
        context=context,
        sources=sources,
        draft=draft_text,
        output_file=output_file,
    )
