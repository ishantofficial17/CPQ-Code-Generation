# Technical Notes

Design choices and tunables behind the code-generation pipeline.

## 1. Intent routing

`src/rag/conversational_rag.py` picks one of four routes per message:

| Route | Trigger | Prompt | Uses retrieval? |
|---|---|---|---|
| `greeting` | Anchored regex on hi/hello/thanks/etc. | Warm greeting | No |
| `code_gen` | Action verb (`write`/`generate`/`create`/`implement`/`build`) within ≤8 words of a code noun (`code`/`function`/`algorithm`/...) | Synthesizes new BML code from documented primitives | Yes |
| `code_followup` | Explain/modify keyword **AND** prior assistant turn contained a fenced code block | Same code-gen chain; the prompt leans on chat history as primary subject | Yes |
| `rag` | Default | Strict-grounding Q&A | Yes |

The two-condition guard on `code_followup` prevents false positives — a generic "what is BMQL?" after a code-gen turn still goes to RAG.

## 2. Chunking

`src/chunking/method_chunker.py` operates on Documents that already represent one BML method (split upstream by `ingest_text.load_text_file` using a 10+-leading-whitespace regex on numbered method headings).

- If a method body ≤ 1800 chars → **emit as one chunk**. Syntax + behavior + examples stay together.
- If larger → split with `RecursiveCharacterTextSplitter` (overlap 200), prepend `[methodName — part i/total]` to each sub-chunk, share `method` metadata.

Why 1800: `BAAI/bge-large-en-v1.5` embeds at most ~512 tokens (~2000 chars). Anything larger gets silently truncated by the embedder.

Each chunk carries:
- `source_doc` — file name (e.g. `Important Array Methods.txt`)
- `section` — BML method name, used in `📄 Source: <doc> — <method>` citations
- `doc_category`, `method`, `file_name`, optional `method_part`

## 3. Retrieval

Hybrid via `EnsembleRetriever`:
- **Dense**: `QdrantVectorStore.as_retriever(k=RETRIEVER_K)` — semantic similarity over embeddings.
- **Sparse**: `BM25Retriever` indexed over the full collection scrolled from Qdrant — exact keyword match.
- Merged via weighted Reciprocal Rank Fusion (`DENSE_WEIGHT=0.6`, `SPARSE_WEIGHT=0.4`).

Result reranked by an LLM (`src/reranking/llm_reranker.py`) and trimmed to `RERANK_TOP_N=8` chunks before being formatted into the prompt context.

## 4. Prompts (system messages)

All three live in `ConversationalRAG.__init__`:

1. **`self.prompt`** (Q&A) — strict grounding: "ONLY use the provided context", "NEVER use training data", "QUOTE directly when in doubt". Designed to refuse when the docs don't cover the question.

2. **`self.code_gen_prompt`** — relaxed grounding tailored for code synthesis:
   - Use retrieved snippets as the BML API reference (function names, signatures, behavior).
   - Compose new logic from those primitives — task may not exist verbatim in docs.
   - Hard rule: only documented BML functions/syntax. No JS/Python/Java syntax leakage.
   - Branches output format for new code vs. follow-up explanations vs. modifications.

3. **`self.greeting_prompt`** — short warm reply, no citations.

## 5. Per-route LLM split

`CODE_LLM_MODEL` (when set and different from `LLM_MODEL`) loads a second model used **only** in the final code-gen completion. Everything else — contextualize, retrieve, rerank, greeting, Q&A — stays on the cheaper/faster `LLM_MODEL`. Recommended: a 70B+ model for code-gen, an 8B model for the rest.

## 6. Conversation contextualization

When `chat_history` has ≥2 messages, the user's latest input is rewritten into a standalone query (`contextualize_chain`) before retrieval. Skipped on the first turn to save tokens and avoid corrupting clean queries.

## 7. Output limits

- LLM output cap is provider-defined (~8K tokens for Groq Llama models). Long generations may truncate mid-block.
- Method chunks are bounded by the embedder's 512-token window.
- User input is capped at 2000 chars (`ChatRequest.message` validator).

## 8. Vector store layout

```
backend/qdrant_data/
└── collection/
    └── cpq_bml_code_bot/      ← only collection (PDF collection removed)
```

Cloud mode: set `QDRANT_URL` + `QDRANT_API_KEY` to swap embedded SQLite for a remote cluster; `app.py` and `ingest_text.py` both honor this.

## 9. Adding new BML reference content

1. Drop `.txt` files in `backend/data/Oracle CPQ BML Code Bot/`.
2. Run `python ingest_text.py` — only new files are processed (tracked in `metadata/processed_text_docs.json`).
3. Use `--force` to drop and rebuild from scratch when the chunker config changes.

The `_METHOD_HEADING` regex in `ingest_text.py` expects numbered method entries with ≥10 leading whitespace chars (the convention in the existing files). Files without that pattern fall back to single-document mode.
