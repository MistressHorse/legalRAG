import logging
from pathlib import Path

import chromadb
from langchain_core.documents import Document

from src.retrieval.embeddings import YandexEmbeddings
from src.retrieval.indexer import CHROMA_PATH, COLLECTION_NAME

logger = logging.getLogger(__name__)

DEFAULT_TOP_K = 5


def search_cases(
    user_chunks: list[Document] | list[str],
    top_k: int = DEFAULT_TOP_K,
    chroma_path: Path | str = CHROMA_PATH,
    embedder: YandexEmbeddings | None = None,
) -> list[dict]:
    """Ищет релевантные фрагменты судебных дел по готовым пользовательским чанкам.

    Args:
        user_chunks: готовые чанки пользовательских документов
            (Document из chunk_text() или просто строки).
        top_k: число результатов на один пользовательский чанк.
        chroma_path: путь к Persistent-хранилищу Chroma.
        embedder: клиент эмбеддингов (по умолчанию YandexEmbeddings()).

    Returns:
        Список по одному элементу на непустой пользовательский чанк:
        {
            "query_chunk_index": int,
            "query_text": str,
            "matches": [
                {"id": str, "text": str, "metadata": dict, "distance": float},
                ...  # до top_k, отсортированы по возрастанию distance
            ],
        }

    Raises:
        ValueError: если top_k не положительный.
        RuntimeError: если коллекция court_cases не найдена.
    """
    if not isinstance(top_k, int) or top_k <= 0:
        raise ValueError(f"top_k должен быть положительным целым, получено: {top_k}")

    texts = [
        (c.page_content if isinstance(c, Document) else c)
        for c in user_chunks
    ]
    non_empty = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
    if not non_empty:
        logger.info("Пустой список пользовательских чанков, поиск не выполняется")
        return []

    client = chromadb.PersistentClient(path=str(chroma_path))
    try:
        collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    except Exception as e:
        raise RuntimeError(
            f"Коллекция {COLLECTION_NAME} не найдена в {chroma_path}. "
            "Сначала выполните индексацию: venv/bin/python scripts/build_index.py"
        ) from e

    if embedder is None:
        embedder = YandexEmbeddings()
    vectors = embedder.embed_queries([t for _, t in non_empty])

    result = collection.query(
        query_embeddings=vectors,
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )

    search_results = []
    for row, (chunk_index, query_text) in enumerate(non_empty):
        matches = [
            {
                "id": result["ids"][row][j],
                "text": result["documents"][row][j],
                "metadata": result["metadatas"][row][j],
                "distance": result["distances"][row][j],
            }
            for j in range(len(result["ids"][row]))
        ]
        search_results.append(
            {
                "query_chunk_index": chunk_index,
                "query_text": query_text,
                "matches": matches,
            }
        )

    return search_results
