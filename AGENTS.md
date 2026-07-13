# AGENTS.md

## Project Goal

JournalRAG is a local-first personal knowledge and writing system.

Its purpose is to transform journals, research notes, and long-term thinking into articles, essays, and reflections using retrieval-augmented generation (RAG).

This is not a chatbot project.

## Core Principles

- Obsidian Markdown is the source of truth.
- Never modify the original Markdown files.
- Use PostgreSQL + pgvector only as a searchable index.
- Use Ollama locally for embeddings and generation.
- Use Gemma 4 for text generation.
- Prefer modular, readable Python.
- Keep configuration in environment variables.
- Avoid unnecessary dependencies.
- Explain significant architectural trade-offs before making major changes.

## Architecture

The system has four layers:

1. Ingestion
2. Retrieval
3. Generation
4. Publishing

Changes should preserve this