import argparse
import logging
import sys
from pathlib import Path

import chromadb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.retrieval.indexer import CASES_PATH, CHROMA_PATH, COLLECTION_NAME, build_index


def get_chunk_text(chunk_id: str, chroma_path: Path | str = CHROMA_PATH) -> str | None:
    """Возвращает текст чанка по его ID или None, если чанк не найден.

    Пример:
        text = get_chunk_text("А41-40655/2025:0")
    """
    client = chromadb.PersistentClient(path=str(chroma_path))
    try:
        collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    except Exception:
        return None
    result = collection.get(ids=[chunk_id], include=["documents"])
    return result["documents"][0] if result["documents"] else None


def list_chunk_ids(chroma_path: Path | str = CHROMA_PATH) -> list[str]:
    """Возвращает список ID всех проиндексированных чанков.

    Пример:
        ids = list_chunk_ids()
    """
    client = chromadb.PersistentClient(path=str(chroma_path))
    try:
        collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    except Exception:
        return []
    return collection.get(include=[])["ids"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Индексация судебной базы в ChromaDB")
    parser.add_argument("--data", default=str(CASES_PATH), help="Путь к cases.jsonl")
    parser.add_argument("--storage", default=str(CHROMA_PATH), help="Директория ChromaDB")
    parser.add_argument("--rebuild", action="store_true", help="Полностью пересоздать коллекцию")
    parser.add_argument("--get-chunk", metavar="ID", help='Получить текст чанка по ID, например "А41-40655/2025:0"')
    parser.add_argument("--list-chunks", action="store_true", help="Вывести список ID всех проиндексированных чанков")
    args = parser.parse_args()

    if args.list_chunks:
        ids = list_chunk_ids(chroma_path=args.storage)
        for chunk_id in ids:
            print(chunk_id)
        print(f"Всего чанков: {len(ids)}")
        return

    if args.get_chunk:
        text = get_chunk_text(args.get_chunk, chroma_path=args.storage)
        print(text if text is not None else f"Чанк {args.get_chunk} не найден")
        return

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    stats = build_index(cases_path=args.data, chroma_path=args.storage, rebuild=args.rebuild)

    print("\n=== Итоги индексации ===")
    print(f"Обработано дел:            {stats['cases']}")
    print(f"Пропущено записей JSONL:   {stats['skipped_records']}")
    print(f"Всего чанков в датасете:   {stats['chunks_total']}")
    print(f"Создано чанков:            {stats['created']}")
    print(f"Обновлено чанков:          {stats['updated']}")
    print(f"Пропущено (без изменений): {stats['skipped_chunks']}")
    print(f"Удалено устаревших чанков: {stats['deleted_stale']}")


if __name__ == "__main__":
    main()
