# ReadingRAG Roadmap

## Vision

ReadingRAG is a local-first system for turning accumulated reading notes into
useful synthesis and writing without changing the original Obsidian Markdown.

## Phase 1 – Reading-note foundation

- [x] Docker development environment
- [x] FastAPI application
- [x] PostgreSQL and `pgvector`
- [x] Local Ollama embeddings and Gemma 4 generation
- [x] Recursive Obsidian reading-note ingestion
- [x] Incremental indexing
- [x] Front matter, tags, dates, links, and folder metadata
- [x] Semantic retrieval
- [x] Reading-focused drafting
- [x] Markdown publishing to `READING JOURNAL/READING/OUTPUTS`

## Phase 2 – Better retrieval

- [ ] Filter retrieval by author, book, source type, tag, or date
- [ ] Combine semantic and keyword retrieval
- [ ] Add neighbouring chunks for stronger context
- [ ] Make chunk size and overlap configurable
- [ ] Add retrieval evaluation fixtures

## Phase 3 – Reading synthesis

- [ ] Book-level summaries
- [ ] Cross-source comparison
- [ ] Concept and theme detection
- [ ] Contradiction and knowledge-gap reports
- [ ] Reading timelines and changes in understanding

## Phase 4 – Writing

- [ ] Article outlines
- [ ] Evidence and source maps
- [ ] Suggested titles, tags, and front matter
- [ ] Configurable output templates
- [ ] Export into a reviewed publishing workflow

## Design principles

- Local-first
- Obsidian Markdown remains the source of truth
- Source notes are always read-only
- Generated work is clearly marked and saved separately
- Human review before publishing
- Explainability over automation
- Simple, modular architecture
