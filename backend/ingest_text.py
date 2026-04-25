"""
ingest_text.py — Offline ingestion pipeline for the BML code-gen RAG bot.

Reads .txt files from data/Oracle CPQ BML Code Bot, chunks them with
MethodAwareChunker (one chunk per BML method when it fits), and stores
the embeddings in the `cpq_bml_code_bot` Qdrant collection.

Usage
-----
  # Ingest all .txt files (default: data/Oracle CPQ BML Code Bot)
  python ingest_text.py

  # Ingest specific files only
  python ingest_text.py --files "Control Flow Statements In BML.txt"

  # Force re-ingest (drops and recreates the collection)
  python ingest_text.py --force

  # Custom source directory
  python ingest_text.py --data-dir "data/my_text_files"

After ingestion, start the server: uvicorn app:app --reload
"""

import os
import re
import sys
import time
import argparse
import logging

from langchain_core.documents import Document

from src.config import QDRANT_PATH, QDRANT_URL, QDRANT_API_KEY
from src.chunking.method_chunker import MethodAwareChunker
from src.embeddings.embedding_model import load_embeddings
from src.vectorstore.qdrant_store import QdrantStore

# ── Defaults ──────────────────────────────────────────────────────────────────
DEFAULT_TEXT_DATA_PATH = os.path.join("data", "Oracle CPQ BML Code Bot")
TEXT_COLLECTION_NAME   = "cpq_bml_code_bot"
TEXT_METADATA_PATH     = os.path.join("metadata", "processed_text_docs.json")

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ingest_text")


# ── Text file loader ─────────────────────────────────────────────────────────

# Detects numbered method entries like "1.json() in json" or "2.getconfigattrvalue"
# Real method headings have heavy indentation (10+ whitespace chars) in these files,
# which distinguishes them from "1. Example:" lines inside method descriptions.
_METHOD_HEADING = re.compile(
    r"^[\t ]{10,}(\d+\.\s*\S.+)$", re.MULTILINE
)

# Long dash separator lines (code example boundaries)
_DASH_SEP = re.compile(r"^-{20,}\s*$", re.MULTILINE)


def _clean_dash_separators(text: str) -> str:
    """Replace long dash separator lines with a clean double newline."""
    return _DASH_SEP.sub("\n", text)


def load_text_file(filepath: str) -> list[Document]:
    """
    Read a single .txt file and return one LangChain Document per
    method/section found in the file.

    Each BML reference file follows this structure:
        TITLE IN ALL CAPS
            1.methodName
        Description...
        Syntax: ...
        Behaviour/Example: ...
        code examples separated by ---- lines
            2.nextMethod
        ...

    We split on numbered method entries so each Document represents
    one BML method with all its examples.
    """
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read()

    filename = os.path.basename(filepath)

    # Clean up dash separators — they don't carry semantic content
    text = _clean_dash_separators(raw_text)

    # Find all numbered method headings
    matches = list(_METHOD_HEADING.finditer(text))

    documents = []

    if matches:
        # Text before the first method entry (file title / intro)
        preamble = text[: matches[0].start()].strip()

        for idx, match in enumerate(matches):
            method_title = match.group(1).strip()
            start = match.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            body = text[start:end].strip()

            if not body:
                continue

            # Prepend file-level context if this is the first method
            if idx == 0 and preamble:
                body = preamble + "\n\n" + body

            documents.append(
                Document(
                    page_content=body,
                    metadata={
                        "source": filepath,
                        "file_name": filename,
                        "method": method_title,
                    },
                )
            )
    else:
        # No numbered methods found — treat the whole file as one document
        documents.append(
            Document(
                page_content=text.strip(),
                metadata={
                    "source": filepath,
                    "file_name": filename,
                    "method": "Full Document",
                },
            )
        )

    return documents


def discover_text_files(data_dir: str) -> list[str]:
    """Recursively find all .txt files under data_dir."""
    txt_files = []
    for root, _dirs, files in os.walk(data_dir):
        for f in files:
            if f.lower().endswith(".txt"):
                txt_files.append(os.path.join(root, f))
    return sorted(txt_files)


# ── CLI ───────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="CPQ RAG text-file ingestion pipeline (separate collection)"
    )
    parser.add_argument(
        "--data-dir",
        default=DEFAULT_TEXT_DATA_PATH,
        help=f"Directory containing .txt files (default: {DEFAULT_TEXT_DATA_PATH})",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        metavar="FILE",
        help="Specific .txt filenames to ingest (default: all new)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest all files (drops and recreates the collection)",
    )
    parser.add_argument(
        "--collection",
        default=TEXT_COLLECTION_NAME,
        help=f"Qdrant collection name (default: {TEXT_COLLECTION_NAME})",
    )
    return parser.parse_args()


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    args = parse_args()
    total_start = time.time()

    log.info("=" * 60)
    log.info("CPQ RAG — Text File Ingestion Pipeline")
    log.info("  Collection : %s", args.collection)
    log.info("  Data dir   : %s", args.data_dir)
    log.info("=" * 60)

    # ── Step 1: Embeddings & vector store (separate collection) ───────────────
    log.info("Loading embedding model...")
    embeddings = load_embeddings()

    vector_db = QdrantStore(
        embeddings,
        db_path=QDRANT_PATH,
        metadata_path=TEXT_METADATA_PATH,
        collection_name=args.collection,
    )

    # ── Step 2: Discover text files ───────────────────────────────────────────
    all_txt_files = discover_text_files(args.data_dir)

    if not all_txt_files:
        log.error("No .txt files found in '%s'. Exiting.", args.data_dir)
        sys.exit(1)

    log.info("Detected %d .txt file(s):", len(all_txt_files))
    for f in all_txt_files:
        log.info("  - %s", os.path.basename(f))

    # Filter to specific files if requested
    if args.files:
        target_basenames = set(args.files)
        all_txt_files = [
            f for f in all_txt_files
            if os.path.basename(f) in target_basenames
        ]
        missing = target_basenames - {os.path.basename(f) for f in all_txt_files}
        if missing:
            log.error("Files not found: %s", missing)
            sys.exit(1)

    # Skip already-indexed files (unless --force)
    if not args.force:
        metadata = vector_db.load_metadata()
        already_indexed = set(metadata.get("processed_files", []))
        files_to_ingest = [
            f for f in all_txt_files
            if os.path.basename(f) not in already_indexed
        ]
        skipped = len(all_txt_files) - len(files_to_ingest)
        if skipped:
            log.info("Skipping %d already-indexed file(s). Use --force to re-ingest.", skipped)
    else:
        files_to_ingest = all_txt_files

    if not files_to_ingest:
        log.info("Nothing to ingest — all files are already indexed.")
        log.info("Set QDRANT_COLLECTION=%s in .env and start the server.", args.collection)
        return

    log.info("Files to ingest: %d", len(files_to_ingest))

    # ── Step 3: Load text files ───────────────────────────────────────────────
    log.info("-" * 60)
    log.info("Step 1/3  Loading text files...")
    load_start = time.time()

    all_docs = []
    for filepath in files_to_ingest:
        docs = load_text_file(filepath)
        log.info("  Loaded '%s' -> %d document(s)", os.path.basename(filepath), len(docs))
        all_docs.extend(docs)

    log.info("Loaded %d document(s) in %.1fs", len(all_docs), time.time() - load_start)

    if not all_docs:
        log.error("No documents returned from text files.")
        sys.exit(1)

    # ── Step 4: Chunk ─────────────────────────────────────────────────────────
    log.info("-" * 60)
    log.info("Step 2/3  Method-aware chunking...")
    chunk_start = time.time()

    chunker = MethodAwareChunker()
    chunks = chunker.split_documents(all_docs)

    log.info("Produced %d chunks in %.1fs", len(chunks), time.time() - chunk_start)

    # ── Step 5: Embed & save to separate collection ───────────────────────────
    log.info("-" * 60)
    log.info("Step 3/3  Embedding and saving to Qdrant (collection: %s)...", args.collection)

    if args.force:
        log.info("--force mode: resetting collection and metadata...")
        vector_db.reset_collection()
        vector_db.save_metadata({"processed_files": []})

    vector_db.create_or_update_store(chunks)

    # ── Summary ───────────────────────────────────────────────────────────────
    total_elapsed = time.time() - total_start
    log.info("=" * 60)
    log.info("Ingestion complete!")
    log.info("   Files ingested : %d", len(files_to_ingest))
    log.info("   Documents      : %d", len(all_docs))
    log.info("   Chunks stored  : %d", len(chunks))
    log.info("   Collection     : %s", args.collection)
    log.info("   Total time     : %.1fs", total_elapsed)
    log.info("=" * 60)
    log.info("")
    log.info("To test with this data, set in your .env:")
    log.info("   QDRANT_COLLECTION=%s", args.collection)
    log.info("Then start the server:  uvicorn app:app --reload")


if __name__ == "__main__":
    main()
