# Oracle CPQ BML Code-Generation Bot

A RAG-grounded code-generation bot for Oracle CPQ's BML (Big Machines Language). It writes new BML code on demand — array rotation, binary search, dictionary merging, etc. — composing solutions from documented BML primitives in the local knowledge base. The bot is grounded: it will not invent function names or pull syntax from other languages.

## Architecture

```
User message → POST /chat
        │
        └─→ Intent router
              ├─ greeting     → friendly reply (no retrieval)
              ├─ code-gen     → retrieve → rerank → code-gen prompt → LLM
              ├─ code-followup→ same chain, leans on chat history (e.g. "explain the second line")
              └─ rag (Q&A)    → strict-grounding documentation prompt
```

Components:
- **FastAPI** server (`app.py`) — `/chat`, `/health`, `/readiness` endpoints with rate limiting and optional bearer auth.
- **Method-aware chunker** (`src/chunking/method_chunker.py`) — keeps each BML method whole when it fits in the embedding window (1800 chars), splits with overlap otherwise.
- **Hybrid retrieval** (`src/vectorstore/qdrant_store.py`) — Qdrant dense semantic search + BM25 sparse keyword search, merged via weighted Reciprocal Rank Fusion.
- **LLM reranking** (`src/reranking/llm_reranker.py`) — narrows retrieved chunks to top-N most relevant before generation.
- **Conversational chain** (`src/rag/conversational_rag.py`) — three prompts (Q&A, code-gen, greeting), router that picks based on message intent + chat state.
- **Chat memory** (`src/memory/chat_memory.py`) — Redis-backed when `REDIS_URL` is set, in-memory otherwise.

## Setup

```bash
cd backend
python -m venv venv
source venv/Scripts/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                  # fill in GROQ_API_KEY etc.
python ingest_text.py                 # build the Qdrant vector store (one-time)
uvicorn app:app --reload              # serve on :8000
```

## API

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id": "test1", "message": "write the binary search code"}'
```

```json
{ "session_id": "test1", "answer": "..." }
```

## Configuration (env vars)

| Variable | Purpose | Default |
|---|---|---|
| `GROQ_API_KEY` | Groq LLM access | (required) |
| `LLM_MODEL` | Main LLM (Q&A + reranker + greeting + contextualize) | `groq:llama-3.1-8b-instant` |
| `CODE_LLM_MODEL` | Optional stronger LLM **for the code-gen route only** | (unset → reuse `LLM_MODEL`) |
| `EMBEDDING_MODEL` | HuggingFace embedding model | `BAAI/bge-large-en-v1.5` |
| `QDRANT_PATH` | Local Qdrant directory | `qdrant_data` |
| `QDRANT_COLLECTION` | Collection name | `cpq_bml_code_bot` |
| `QDRANT_URL` / `QDRANT_API_KEY` | Set both for Qdrant Cloud instead of local | (unset) |
| `RETRIEVER_K` | Initial retrieval pool | `10` |
| `RERANK_TOP_N` | Chunks kept after reranking | `8` |
| `DENSE_WEIGHT` / `SPARSE_WEIGHT` | RRF mixing weights | `0.6` / `0.4` |
| `REDIS_URL` | Persistent multi-worker chat memory | (unset → in-memory) |
| `RAG_API_KEY` | Bearer token for `/chat` (optional) | (unset → no auth) |
| `RATE_LIMIT` | slowapi rate-limit string | `20/minute` |

## Knowledge base

`backend/data/Oracle CPQ BML Code Bot/` contains 11 plain-text BML reference files covering arrays, strings, dictionaries, JSON, math, dates, URL access, XML, DirectDB access, control flow, and other BML primitives. To add new content, drop `.txt` files in that folder and re-run `python ingest_text.py` (use `--force` to rebuild).

See [`TECHNICAL.md`](./TECHNICAL.md) for pipeline internals and tunable design choices.
