import os
import glob
import hashlib
from pathlib import Path
from typing import List
import time

import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from pgvector.psycopg import register_vector
from pgvector import Vector

LLM_MODEL = os.getenv("LLM_MODEL", "gemma4:latest")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://journal:journal@postgres:5432/journal")
JOURNAL_DIR = os.getenv("JOURNAL_DIR", "/journal")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")

app = FastAPI(title="Journal RAG")

class IngestResponse(BaseModel):
    files_seen: int
    chunks_indexed: int

class DraftRequest(BaseModel):
    query: str
    top_k: int = 5

class DraftResponse(BaseModel):
    context: List[str]
    draft: str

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
    
    query_embedding = Vector((await embed_texts([req.query]))[0])

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT chunk_text
                FROM journal_chunks
                ORDER BY embedding <=> %s
                LIMIT %s;
                """,
                (query_embedding, req.top_k),
            )
            rows = cur.fetchall()

    context = [r[0] for r in rows]

    prompt = (
        "You are helping draft a website post from private journal material.\n"
        "Use only the provided context.\n\n"
        f"Query: {req.query}\n\n"
        "Context:\n"
        + "\n\n---\n\n".join(context)
        + "\n\nWrite a concise draft."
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

    return DraftResponse(context=context, draft=data["response"])