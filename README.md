# ReadingRAG

ReadingRAG is a local-first system for retrieving, synthesising, and drafting
from reading notes stored in Obsidian.

It indexes Markdown from:

```text
READING JOURNAL/READING_NOTES
```

Generated Markdown is saved to:

```text
READING JOURNAL/READING/OUTPUTS
```

The source notes are mounted read-only and are never modified. PostgreSQL with
`pgvector` is only a derived searchable index. Embeddings and generation run
locally through Ollama.

## Architecture

ReadingRAG preserves four separate responsibilities:

1. **Ingestion** scans reading notes, removes YAML front matter from embedded
   text, extracts metadata, and chunks the body.
2. **Retrieval** embeds a query and finds semantically related chunks with
   `pgvector`.
3. **Generation** asks Gemma 4 to synthesise only the retrieved context.
4. **Publishing** writes a new Markdown draft with its prompt and Obsidian
   source links.

Incremental ingestion embeds only new or changed notes and removes index records
for deleted notes. These changes affect PostgreSQL only.

## Requirements

- Docker Desktop or another Docker Compose environment
- Ollama running on the host
- An Obsidian vault at a configured host path
- `nomic-embed-text` and `gemma4:latest` installed in Ollama

Install the models:

```bash
ollama pull nomic-embed-text
ollama pull gemma4:latest
```

ReadingRAG supports both the current Ollama `/api/embed` endpoint and the
legacy `/api/embeddings` endpoint. Updating Ollama on both computers is still
recommended.

## Obsidian paths

Configure the vault path separately on each computer. Copy the example file:

```bash
cp .env.example .env
```

Then edit `.env` and set `VAULT_PATH` to the absolute path of the vault on that
computer, for example:

```text
/Users/your-username/Library/Mobile Documents/iCloud~md~obsidian/Documents/2026 Vault
```

Alternatively, run `./reading` without creating `.env` first. The launcher will
ask for the vault path, check that `READING JOURNAL/READING_NOTES` exists, and
create the local configuration automatically.

Within that vault, create these directories if they do not already exist:

```text
READING JOURNAL/
├── READING_NOTES/       # source Markdown; read-only to ReadingRAG
└── READING/
    └── OUTPUTS/         # generated Markdown
```

The full vault is mounted read-only at `/vault`. Only the output directory gets
a separate writable mount at `/output`.

Docker Desktop must be allowed to access the vault's parent directory. In
Docker Desktop, open Settings → Resources → File Sharing and add the relevant
parent directory (usually `/Users`). If macOS asks for permission to access
the iCloud Drive folder, allow it and restart Docker Desktop if necessary.

To use another output directory without editing Compose, add this to `.env`:

```bash
READING_OUTPUT_PATH=/absolute/path/to/READING JOURNAL/READING/OUTPUTS
```

Keep the `/vault:ro` and `/output` container destinations unchanged.

## Everyday workflow

Run the interactive launcher:

```bash
./reading
```

The usual sequence is:

1. Start ReadingRAG.
2. Refresh the reading-notes index after editing notes.
3. Explore the notes with a supplied or custom prompt.
4. Review the generated file in `READING JOURNAL/READING/OUTPUTS`.
5. Stop ReadingRAG when finished.

When you choose **Synthesise a topic**, the launcher asks which topic to search
for before retrieving relevant reading-note chunks.

Direct commands are also available:

```bash
./reading start
./reading refresh
./reading write "Compare my notes about attention and memory"
./reading status
./reading stop
```

Show retrieved context alongside a draft:

```bash
./reading write --top-k 10 --show-context \
  "Synthesise the main disagreements in my notes about learning"
```

Limit retrieval to notes carrying a tag:

```bash
./reading write --tag philosophy \
  "Compare the arguments in these notes"
```

The tag can come from YAML front matter or an inline Obsidian tag such as
`#philosophy`. Without `--tag`, ReadingRAG searches the entire indexed vault.

## Docker and API usage

Start the services directly:

```bash
docker compose up --build
```

Check health and refresh the index:

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/ingest
```

Generate and save a draft:

```bash
curl -X POST http://localhost:8000/draft \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What themes connect my notes on creativity and constraints?",
    "top_k": 8,
    "title": "Creativity and Constraints"
  }'
```

The response contains the retrieved `context`, Obsidian `sources`, generated
`draft`, and saved `output_file`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `READING_NOTES_DIR` | `/vault/READING JOURNAL/READING_NOTES` | Source directory inside the app container |
| `READING_OUTPUT_DIR` | `/output` | Writable output inside the app container |
| `VAULT_PATH` | Required in `.env` | Obsidian vault path on the host |
| `READING_OUTPUT_PATH` | `${VAULT_PATH}/READING JOURNAL/READING/OUTPUTS` | Output path on the host |
| `READINGRAG_URL` | `http://localhost:8000` | URL used by the launcher |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | Ollama endpoint |
| `EMBED_MODEL` | `nomic-embed-text` | Embedding model |
| `LLM_MODEL` | `gemma4:latest` | Generation model |
| `DATABASE_URL` | Compose PostgreSQL URL | Search-index database |

If the embedding model changes to one with a different vector size, update the
`vector(768)` column definition and recreate the ReadingRAG PostgreSQL volume.

## Privacy and output behaviour

- Original Markdown is never written to by the application.
- The local PostgreSQL volume contains copies of note chunks and should be
  treated as sensitive.
- Ollama receives reading-note text locally.
- Output files are created exclusively; an existing file is never overwritten.
- Each output records the generation prompt and links to related reading notes.
