import os
import glob
import hashlib
import re
from pathlib import Path
from typing import List
import time
from datetime import datetime

import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from pgvector.psycopg import register_vector

LLM_MODEL = os.getenv("LLM_MODEL", "gemma4:latest")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://journal:journal@postgres:5432/journal")
JOURNAL_DIR = os.getenv("JOURNAL_DIR", "/journal")
VAULT_DIR = os.getenv("VAULT_DIR", "/vault")
JOURNAL_OUTPUT_DIR = os.getenv("JOURNAL_OUTPUT_DIR", "/output")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")

app = FastAPI(title="Journal RAG")

class IngestResponse(BaseModel):
    files_seen: int
    chunks_indexed: int

class DraftRequest(BaseModel):
    query: str
    top_k: int = 5
    title: str | None = None

class DraftResponse(BaseModel):
    context: List[str]
    sources: List[str]
    draft: str
    output_file: str

def get_conn():
    conn = psycopg.connect(DATABASE_URL)
    register_vector(conn)
    return conn

def init_db():
    last_error = None

    for attempt in range(20):
        try:
            with get_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS journal_chunks (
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

async def embed_texts(texts: List[str]) -> List[List[float]]:
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={"model": EMBED_MODEL, "input": texts},
        )
        resp.raise_for_status()
        data = resp.json()
        return data["embeddings"]

def upsert_chunk(source_file: str, chunk_text_value: str, embedding: List[float]):
    chunk_hash = hashlib.sha256((source_file + "\n" + chunk_text_value).encode("utf-8")).hexdigest()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO journal_chunks (source_file, chunk_hash, chunk_text, embedding)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (chunk_hash) DO UPDATE
                SET chunk_text = EXCLUDED.chunk_text,
                    embedding = EXCLUDED.embedding,
                    created_at = now();
                """,
                (source_file, chunk_hash, chunk_text_value, embedding),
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
    return cleaned[:80] or "JournalRAG Draft"

def publish_draft(title: str, query: str, draft: str, sources: List[str]) -> str:
    output_dir = Path(JOURNAL_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    generated_at = datetime.now().astimezone()
    base_name = f"{generated_at:%Y-%m-%d} - {safe_title(title)}"
    prompt_block = "\n".join(f"  {line}" for line in query.splitlines())
    related_entries = "\n".join(f"- {source}" for source in sources)
    content = (
        "---\n"
        "status: draft\n"
        f"generated: {generated_at.isoformat(timespec='seconds')}\n"
        "generator: JournalRAG\n"
        "prompt: |-\n"
        f"{prompt_block}\n"
        "---\n\n"
        f"# {title}\n\n"
        f"{draft.strip()}\n\n"
        "## Related journal entries\n\n"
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
    journal_path = Path(JOURNAL_DIR)
    if not journal_path.exists():
        raise HTTPException(status_code=400, detail=f"Journal dir not found: {JOURNAL_DIR}")

    files = sorted(glob.glob(str(journal_path / "**" / "*.md"), recursive=True))
    chunks_to_store = []

    for file_path in files:
        text = Path(file_path).read_text(encoding="utf-8")
        for chunk in chunk_text(text):
            chunks_to_store.append((file_path, chunk))

    if not chunks_to_store:
        return IngestResponse(files_seen=len(files), chunks_indexed=0)

    embeddings = await embed_texts([chunk for _, chunk in chunks_to_store])

    for (file_path, chunk), embedding in zip(chunks_to_store, embeddings):
        upsert_chunk(file_path, chunk, embedding)

    return IngestResponse(files_seen=len(files), chunks_indexed=len(chunks_to_store))

@app.post("/draft", response_model=DraftResponse)
async def draft(req: DraftRequest):
    query_values = (await embed_texts([req.query]))[0]
    query_embedding = "[" + ",".join(str(value) for value in query_values) + "]"

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT source_file, chunk_text
                FROM journal_chunks
                ORDER BY embedding <=> %s::vector
                LIMIT %s;
                """,
                (query_embedding, req.top_k),
            )
            rows = cur.fetchall()

    context = [row[1] for row in rows]
    sources = list(dict.fromkeys(obsidian_link(row[0]) for row in rows))

    prompt = (
        "You are helping draft a website post from private journal material.\n"
        "Use only the provided context.\n\n"
        f"Query: {req.query}\n\n"
        "Context:\n"
        + "\n\n---\n\n".join(context)
        + "\n\nFollow the requested format and length. Do not invent information that is "
        "not supported by the context."
    )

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
