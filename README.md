# Legal RAG

An MVP Retrieval-Augmented Generation (RAG) application for small businesses disputing marketplace decisions. Users upload PDF documents; the app retrieves relevant fragments from a pre-indexed corpus of court cases and generates a preliminary defense strategy via LLM API.

## How it works

1. **Upload** — PDFs are uploaded through the web interface (`POST /upload`, up to 5 files, 20 MB each). Text is extracted with PyMuPDF; the PDF files themselves are deleted after extraction, and only the extracted text is kept, merged into `data/uploads/upload_documents.txt`.
2. **Chunking** — the merged text is split into chunks (size 1500, overlap 150) using LangChain text splitters.
3. **Retrieval** — user chunks are embedded with the Yandex Text Embeddings v2 **query** model and searched against the `court_cases` collection in ChromaDB (`storage/chroma/`) using precomputed vectors (`query_embeddings`, top 5 matches per chunk). The court corpus is indexed with the **doc** model; user documents are never added to it.
4. **Generation** — the user text and retrieved case fragments are inserted into a fixed legal-analysis prompt template (`src/generation/prompts.py`) and sent to russian LLM (`GigaChat-2-Max`). The response is returned as Markdown and rendered in the web interface.

The analysis is preliminary: the prompt template requires distinguishing documented facts from assumptions, identifying missing evidence, and not inventing court cases, legal provisions, or facts.

## Tech stack

- Python, FastAPI + Uvicorn (backend and minimal web UI: plain HTML/CSS/vanilla JS, no frontend frameworks)
- PyMuPDF — PDF text extraction
- LangChain text splitters — chunking
- Yandex Text Embeddings v2 API — embeddings (no local models)
- ChromaDB — persistent vector storage
- GigaChat API — LLM (OAuth token flow; requires the Russian Trusted Root CA certificate at `certs/russian_trusted_root_ca.cer`)

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file in the project root (loaded via `python-dotenv`; never commit it):

```
YANDEX_API_KEY=...
YANDEX_FOLDER_ID=...
GIGACHAT_AUTHOR_KEY=...        # Authorization Key from the GigaChat dashboard
GIGACHAT_SCOPE=...             # optional, defaults to GIGACHAT_API_PERS
```

Place the Russian Trusted Root CA certificate at `certs/russian_trusted_root_ca.cer` (required for GigaChat OAuth).

### Build the court-case index

The dataset is `data/processed/cases.jsonl`. Indexing is incremental (unchanged chunks are skipped):

```bash
python scripts/build_index.py            # build / update the index
python scripts/build_index.py --rebuild  # recreate the collection from scratch
python scripts/build_index.py --list-chunks          # list indexed chunk IDs
python scripts/build_index.py --get-chunk "ID"       # print a chunk's text
```

### Run

```bash
uvicorn src.api.main:app
```

Open `http://127.0.0.1:8000/` — upload PDFs, then request the analysis.

## API endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/` | Web interface |
| POST | `/upload` | Upload PDFs (multipart); extracts text, deletes the PDFs |
| POST | `/files/remove` | Remove one uploaded file's text from the merged document |
| POST | `/analyze` | Run the full RAG pipeline; one analysis at a time (409 if busy) |

## Project structure

```
config.py                  # (currently empty)
scripts/build_index.py     # court-case indexing CLI
src/
  api/                     # FastAPI app, routes, web template
  ingestion/               # PDF validation and text extraction
  retrieval/               # chunking, Yandex embeddings, Chroma indexer, search
  generation/              # GigaChat client, prompt template
  pipeline.py              # end-to-end orchestration
data/ (obviously isn't on GitHub)
  processed/cases.jsonl    # court-case dataset
  uploads/                 # extracted text of uploaded documents
storage/chroma/            # persistent ChromaDB storage
certs/                     # Russian Trusted Root CA certificate (isn't on GitHub)
tests/
```

## Notes

- No local LLMs or embedding models are used; all AI calls go to the Yandex and GigaChat APIs.
- Uploaded PDFs are not stored — only their extracted text.
- If the `court_cases` collection is missing, `/analyze` fails with a clear error; build the index first.
