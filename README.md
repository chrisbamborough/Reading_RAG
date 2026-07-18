# JournalRAG

JournalRAG is a local-first writing system for turning your Obsidian journal into searchable context for reflection and drafting.

It is meant to help you notice patterns in your own notes and turn long-term thinking into articles, essays, and reflections. It is not designed as a general chatbot. Your Markdown journal remains the source of truth, and the database is only a searchable index.

## How It Fits Your Journaling

Your daily practice stays in Obsidian:

1. Write journal entries, research notes, reflections, and rough ideas in Markdown.
2. Run JournalRAG to index those notes into PostgreSQL with vector embeddings.
3. Ask a writing-focused question, such as a theme, essay idea, or reflection prompt.
4. JournalRAG retrieves relevant journal chunks and asks a local Ollama model to draft from that context.
5. You review, edit, and publish only what you choose.

The original Markdown files are never modified by the application.

## Current Capabilities

The current version supports:

- Scanning an Obsidian journal folder for `.md` files.
- Splitting journal entries into readable chunks.
- Extracting YAML front matter, tags, dates, Obsidian links, and folder paths.
- Re-indexing only new or changed Markdown files.
- Generating embeddings with Ollama.
- Storing chunks in PostgreSQL using `pgvector`.
- Retrieving semantically relevant journal passages.
- Drafting concise writing from retrieved context using Gemma through Ollama.

Generated drafts use Australian English spelling and conventions while preserving direct quotations and source titles.

Planned future work includes weekly and monthly synthesis, theme detection, article planning, generated front matter, publishing exports, and additional research-note sources.

## Architecture

JournalRAG is organised around four intended layers:

- **Ingestion**: reads Obsidian Markdown and chunks it for indexing.
- **Retrieval**: searches indexed chunks using embeddings and `pgvector`.
- **Generation**: drafts from retrieved context using Ollama.
- **Publishing**: planned layer for reviewed, exportable writing.

At the moment, ingestion, retrieval, and generation are implemented in `JournalRAG/app/main.py`.

## Requirements

You need:

- Docker Desktop or a compatible Docker environment.
- Ollama running locally.
- The configured embedding model available in Ollama.
- The configured generation model available in Ollama.
- An Obsidian vault or journal folder containing Markdown files.

The default models are:

- Embeddings: `nomic-embed-text`
- Generation: `gemma4:latest`

Pull them with Ollama if needed:

```bash
ollama pull nomic-embed-text
ollama pull gemma4:latest
```

## Configure Your Journal Folder

The Docker Compose file mounts an Obsidian vault into the app container:

```yaml
volumes:
  - "/Users/Library/Mobile Documents/iCloud~md~obsidian/Documents/2026 Vault:/vault"
```

Inside the container, the app is configured to read:

```yaml
JOURNAL_DIR: /vault/JOURNAL
```

That means the app expects your journal Markdown files to live at:

```text
2026 Vault/JOURNAL
```

If your Obsidian folder has a different path or folder name, update `JournalRAG/docker-compose.yml` before running the system.

## Quick Workflow (Recommended)

You only need to remember one command:

```bash
cd JournalRAG
./journal
```

This opens a menu for the normal workflow:

1. **Start JournalRAG** once at the beginning of a session. On macOS, the
   launcher also opens Docker Desktop when it is not already running and waits
   for it to become ready.
2. **Refresh journal index** after adding or changing notes in Obsidian.
3. **Write from my journal** and enter a focused reflection or drafting prompt.
4. **Stop JournalRAG** when you are finished.

The menu stays open after each action, so you can start, refresh, and write in
one session. Choose `q` only when you want to leave the launcher; JournalRAG
continues running unless you select **Stop JournalRAG** first.

The writing menu includes ready-made prompts for a weekly summary, ideas and
opportunities, a 500-word website overview, recurring patterns, unfinished
thoughts, article ideas, and planning the coming week. You can also enter your
own prompt at any time.

## Journal Output in Obsidian

Every generated draft is saved as a new Markdown file in:

```text
2026 Vault/JOURNAL OUTPUT
```

Create this folder in Obsidian before writing your first draft. JournalRAG has
write access only to this output location; the rest of the vault remains mounted
read-only. Generated notes are never included in journal ingestion and existing
files are never overwritten.

Each draft contains YAML front matter and a **Related journal entries** section
with Obsidian `[[wikilinks]]` to the notes used as context. To use another output
folder, set `JOURNAL_OUTPUT_PATH` before starting JournalRAG. For example:

```bash
export JOURNAL_OUTPUT_PATH="/absolute/path/to/JOURNAL OUTPUT"
./journal start
```

The launcher checks for common errors and prints readable results, so you do not
need to remember Docker or `curl` syntax. It never modifies journal entries; the
vault is mounted read-only, with a separate writable mount limited to the
configured `JOURNAL OUTPUT` folder.

If you later prefer short direct commands, the same launcher supports:

```bash
./journal start
./journal refresh
./journal write
./journal stop
```

Use `./journal --help` to see the optional commands. The original Docker and API
commands below remain useful for troubleshooting and automation.

## Run The System

From the repository root:

```bash
cd JournalRAG
docker compose up --build
```

This starts:

- PostgreSQL with `pgvector` on port `5432`.
- The FastAPI app on port `8000`.

You can check that the app is running:

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{"ok":true}
```

## Index Your Journal

After the app is running, ingest your Markdown files:

```bash
curl -X POST http://localhost:8000/ingest
```

The response shows how many Markdown files were seen and how many chunks were indexed:

```json
{
  "files_seen": 42,
  "files_indexed": 3,
  "files_unchanged": 39,
  "files_deleted": 1,
  "chunks_indexed": 180
}
```

The ingestion process reads each Markdown file and compares a content hash with the searchable index. Only new or changed files are sent to Ollama for embedding. Unchanged files are skipped, changed files replace their previous chunks, and chunks for deleted Markdown files are removed from PostgreSQL. These operations only update the database; source Markdown is never changed.

For every indexed file, PostgreSQL also records its YAML front matter, normalized front-matter and inline tags, a date from `date`, `created`, `created_at`, or the filename, outgoing `[[wikilinks]]`, and its folder relative to `JOURNAL_DIR`. YAML front matter is excluded from embedded text. This metadata remains a derived searchable index; Obsidian Markdown is still the source of truth.

## Draft From Your Journal

Use `/draft` when you want to turn your own notes into a piece of writing.

Example:

```bash
curl -X POST http://localhost:8000/draft \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What have I been learning about creative discipline this year?",
    "top_k": 5
  }'
```

The response includes:

- `context`: the retrieved journal chunks.
- `draft`: a concise generated draft based on that context.

Good prompts are writing-oriented rather than chat-oriented:

- "Draft a reflection on my recurring thoughts about burnout."
- "What themes appear in my journal around creative confidence?"
- "Turn my notes about attention and distraction into a short essay."
- "Find patterns in how I write about work, rest, and ambition."
- "Draft a blog post from my journal entries about rebuilding routines."

## Suggested Journaling Workflow

Use Obsidian normally throughout the day or week.

When you want to reflect:

1. Run `/ingest` to refresh the searchable index.
2. Ask one focused `/draft` question.
3. Read the returned context before trusting the generated draft.
4. Copy useful phrasing or structure into your own writing workflow.
5. Edit manually before publishing.

JournalRAG is most useful when you treat it as a reflective assistant over your own archive, not as an authority.

## Privacy Model

The system is designed to stay local:

- Your Markdown files stay in your Obsidian vault.
- The app reads Markdown but does not edit it.
- Embeddings and drafts are generated through local Ollama.
- PostgreSQL stores a searchable index of chunks and embeddings.

Because the database contains chunks of private journal text, treat the PostgreSQL volume as sensitive data.

## Project Status

This is Phase 1 foundation work. The current app is intentionally simple and combines several responsibilities in one file. As the project grows, the code should move toward clearer modules for ingestion, retrieval, generation, and publishing while preserving the local-first Markdown workflow.
