# JournalRAG Roadmap

## Vision

JournalRAG is a local-first personal knowledge and writing system.

The long-term goal is to support reflective thinking by connecting journals, research notes, and ideas over time. The system should help identify patterns, surface forgotten insights, and assist in drafting articles while keeping the user in control.

---

# Phase 1 – Foundation (Current)

Status: In Progress

## Objectives

- [x] Docker development environment
- [x] FastAPI application
- [x] PostgreSQL + pgvector
- [x] Ollama integration
- [x] Obsidian journal ingestion
- [x] Embedding generation
- [x] Semantic retrieval
- [x] Basic article drafting

---

# Phase 2 – Better Knowledge Management

## Objectives

- [x] Incremental indexing
- [x] Detect changed Markdown files
- [x] Metadata extraction
- [x] Tags
- [x] Dates
- [x] Links between notes
- [x] Folder awareness

---

# Phase 3 – Reflection

## Objectives

- [ ] Weekly summaries
- [ ] Monthly synthesis
- [ ] Theme detection
- [ ] Timeline visualisation
- [ ] "What changed in my thinking?"

---

# Phase 4 – Writing Assistant

## Objectives

- [ ] Article planning
- [ ] Generate article outlines
- [ ] Draft blog posts
- [ ] Suggest titles
- [ ] Suggest tags
- [ ] Generate front matter
- [ ] Export to static website

---

# Phase 5 – Research Assistant

Expand beyond the journal.

## Sources

- Literature notes
- Permanent notes
- Project notes
- PDFs
- Zotero exports

Goals

- Connect research with journal reflections.
- Support literature reviews.
- Identify recurring concepts.
- Generate research summaries.

---

# Phase 6 – Knowledge Graph

Investigate relationships between:

- people
- projects
- places
- concepts
- books
- papers

Potential technologies:

- NetworkX
- Neo4j
- GraphRAG

---

# Design Principles

Every new feature should satisfy:

- Local-first
- Markdown remains the source of truth
- Human review before publishing
- Explainability over automation
- Simple architecture preferred
