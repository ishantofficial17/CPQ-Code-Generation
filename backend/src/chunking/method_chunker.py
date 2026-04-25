"""
method_chunker.py — Chunker for BML method-scoped documents.

Used by the text ingestion pipeline (ingest_text.py). Each input Document
already represents one BML method (split by ingest_text.load_text_file's
_METHOD_HEADING regex). This chunker preserves whole methods when they
fit in the embedding window, and only splits oversize methods — keeping
the method name in metadata across all sub-chunks so retrieval surfaces
syntax + behavior + examples together.
"""

import os
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


# bge-large-en-v1.5 embeds up to 512 tokens (~2000 chars). Stay safely under
# that so the tail of a chunk isn't silently truncated during embedding.
DEFAULT_MAX_CHUNK_SIZE = 1800
DEFAULT_OVERLAP        = 200


class MethodAwareChunker:
    """
    Preserves per-method Documents as single chunks when they fit, and
    only splits oversize methods (with overlap + retained method metadata).
    """

    def __init__(
        self,
        max_chunk_size: int = DEFAULT_MAX_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_OVERLAP,
    ):
        self.max_chunk_size = max_chunk_size
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=max_chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ". ", " ", ""],
        )

    def split_documents(self, docs: list) -> list:
        result = []

        for doc in docs:
            raw_source = (
                doc.metadata.get("source")
                or doc.metadata.get("file_path")
                or doc.metadata.get("file_name")
                or ""
            )
            source_doc = os.path.basename(raw_source)
            method     = doc.metadata.get("method", "Full Document")

            base_metadata = {
                **doc.metadata,
                "source_doc":   source_doc,
                "section":      method,            # surfaces in 📄 Source citations
                "doc_category": "BML Code Bot",
            }

            body = doc.page_content.strip()
            if not body:
                continue

            if len(body) <= self.max_chunk_size:
                result.append(
                    Document(page_content=body, metadata=base_metadata)
                )
                continue

            # Oversize method — split, but each sub-chunk keeps the method tag
            sub_chunks = self._splitter.split_text(body)
            total = len(sub_chunks)
            for i, chunk_text in enumerate(sub_chunks, start=1):
                if not chunk_text.strip():
                    continue

                header = f"[{method} — part {i}/{total}]\n"
                chunk_metadata = {
                    **base_metadata,
                    "method_part": f"{i}/{total}",
                }
                result.append(
                    Document(
                        page_content=header + chunk_text,
                        metadata=chunk_metadata,
                    )
                )

        return result
