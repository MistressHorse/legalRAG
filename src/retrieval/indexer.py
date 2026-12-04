import hashlib
import json
import logging
import re
import time
from pathlib import Path

import chromadb
import requests

from src.retrieval.chuncking import chunk_text
from src.retrieval.embeddings import YandexEmbeddings

logger = logging.getLogger(__name__)

CASES_PATH = Path("data/processed/cases.jsonl")
CHROMA_PATH = "storage/chroma"
COLLECTION_NAME = "court_cases"

REQUIRED_FIELDS = ("case_number", "dispute_type", "claims", "outcome")
CHUNK_SIZE = 2000
CHUNK_OVERLAP = 200
BATCH_SIZE = 64
MAX_RETRIES = 4

_RETRYABLE_API_ERROR = re.compile(r"статусом (429|5\d\d)\b")


def load_cases(path: Path | str = CASES_PATH) -> tuple[list[dict], int]:
    cases = []
    skipped = 0
    seen_numbers = set()

    with open(path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as e:
                logger.warning("Строка %d: невалидный JSON (%s), пропуск", line_no, e)
                skipped += 1
                continue

            if not isinstance(record, dict) or any(
                not isinstance(record.get(field), str) for field in REQUIRED_FIELDS
            ):
                logger.warning("Строка %d: отсутствуют или нестроковые поля %s, пропуск", line_no, REQUIRED_FIELDS)
                skipped += 1
                continue

            record["case_number"] = record["case_number"].strip()
            record["dispute_type"] = record["dispute_type"].strip()

            if not record["case_number"] or not record["claims"].strip() or not record["outcome"].strip():
                logger.warning("Строка %d: пустой case_number/claims/outcome, пропуск", line_no)
                skipped += 1
                continue

            if record["case_number"] in seen_numbers:
                logger.warning("Строка %d: дубликат case_number %s, пропуск", line_no, record["case_number"])
                skipped += 1
                continue

            seen_numbers.add(record["case_number"])
            cases.append(record)

    return cases, skipped


def build_case_chunks(cases: list[dict]) -> list[dict]:
    chunks = []
    for case in cases:
        text = case["claims"].strip() + "\n\n" + case["outcome"].strip()
        docs = chunk_text(
            text=text,
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            metadata={
                "case_number": case["case_number"],
                "dispute_type": case["dispute_type"],
                "source": "court_case",
            },
        )
        for chunk_idx, doc in enumerate(docs):
            metadata = dict(doc.metadata)
            metadata["chunk_index"] = chunk_idx
            metadata["text_hash"] = hashlib.sha256(doc.page_content.encode("utf-8")).hexdigest()
            chunks.append(
                {
                    "id": f"{case['case_number']}:{chunk_idx}",
                    "text": doc.page_content,
                    "metadata": metadata,
                }
            )
    return chunks


def _embed_with_retry(embedder: YandexEmbeddings, texts: list[str]) -> list[list[float]]:
    delay = 2.0
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return embedder.embed_documents(texts)
        except requests.exceptions.RequestException as e:
            last_error = e
        except ValueError as e:
            if not _RETRYABLE_API_ERROR.search(str(e)):
                raise
            last_error = e
        if attempt < MAX_RETRIES:
            logger.warning("Embedding: попытка %d/%d не удалась (%s), повтор через %.0f с", attempt, MAX_RETRIES, last_error, delay)
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"Embedding не удался после {MAX_RETRIES} попыток: {last_error}")


def build_index(
    cases_path: Path | str = CASES_PATH,
    chroma_path: Path | str = CHROMA_PATH,
    rebuild: bool = False,
    embedder: YandexEmbeddings | None = None,
) -> dict:
    cases, skipped_records = load_cases(cases_path)
    chunks = build_case_chunks(cases)

    client = chromadb.PersistentClient(path=str(chroma_path))
    if rebuild:
        try:
            client.delete_collection(COLLECTION_NAME)
            logger.info("Коллекция %s удалена (--rebuild)", COLLECTION_NAME)
        except Exception:
            logger.info("Коллекция %s не существовала, создаётся заново", COLLECTION_NAME)

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=None,
        metadata={"hnsw:space": "cosine"},
    )

    stats = {
        "cases": len(cases),
        "skipped_records": skipped_records,
        "chunks_total": len(chunks),
        "created": 0,
        "updated": 0,
        "skipped_chunks": 0,
        "deleted_stale": 0,
    }
    if not chunks:
        logger.warning("Нет чанков для индексации")
        return stats

    existing = collection.get(ids=[c["id"] for c in chunks], include=["metadatas"])
    existing_hashes = {
        id_: (md or {}).get("text_hash")
        for id_, md in zip(existing["ids"], existing["metadatas"])
    }

    to_embed = [c for c in chunks if existing_hashes.get(c["id"]) != c["metadata"]["text_hash"]]
    stats["skipped_chunks"] = len(chunks) - len(to_embed)
    stats["updated"] = sum(1 for c in to_embed if c["id"] in existing_hashes)
    stats["created"] = len(to_embed) - stats["updated"]

    new_ids = {c["id"] for c in chunks}
    changed_cases = {c["metadata"]["case_number"] for c in to_embed}
    stale_ids = []
    for case_number in changed_cases:
        got = collection.get(where={"case_number": case_number})
        stale_ids.extend(id_ for id_ in got["ids"] if id_ not in new_ids)
    if stale_ids:
        collection.delete(ids=stale_ids)
        stats["deleted_stale"] = len(stale_ids)
        logger.info("Удалено устаревших чанков: %d", len(stale_ids))

    if to_embed:
        if embedder is None:
            embedder = YandexEmbeddings()
        for start in range(0, len(to_embed), BATCH_SIZE):
            batch = to_embed[start : start + BATCH_SIZE]
            vectors = _embed_with_retry(embedder, [c["text"] for c in batch])
            if any(len(v) != YandexEmbeddings.EMBEDDING_DIM for v in vectors):
                raise RuntimeError(f"Размерность эмбеддингов не равна {YandexEmbeddings.EMBEDDING_DIM}")
            collection.upsert(
                ids=[c["id"] for c in batch],
                embeddings=vectors,
                documents=[c["text"] for c in batch],
                metadatas=[c["metadata"] for c in batch],
            )
            logger.info("Проиндексировано чанков: %d/%d", min(start + BATCH_SIZE, len(to_embed)), len(to_embed))

    return stats
