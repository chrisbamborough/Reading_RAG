# AGENTS.md

## Project Goal

ReadingRAG is a local-first reading knowledge and writing system.

Its purpose is to transform Obsidian reading notes into synthesis, study material, articles, essays, and reflections using retrieval-augmented generation (RAG).

This is not a chatbot project.

## Core Principles

- Obsidian Markdown is the source of truth.
- Never modify the original Markdown files in `READING JOURNAL/READING_NOTES`.
- Save generated Markdown only in `READING JOURNAL/READING/OUTPUTS`.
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
