import logging
from pathlib import Path

from src.generation.llm_client import chat
from src.generation.prompts import build_legal_analysis_prompt
from src.retrieval.chuncking import chunk_text
from src.retrieval.search import search_cases

logger = logging.getLogger(__name__)

DEFAULT_TEXT_PATH = Path("data/uploads/upload_documents.txt")
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 150
TOP_K = 5


def format_similar_cases(search_results: list[dict]) -> str:
    """Готовит читаемую строку найденных судебных фрагментов (без дублей по ID)."""
    seen = set()
    blocks = []
    for result in search_results:
        for match in result["matches"]:
            if match["id"] in seen:
                continue
            seen.add(match["id"])
            md = match["metadata"]
            blocks.append(
                f"Дело {md.get('case_number', 'не указан')} — {md.get('dispute_type', 'категория не указана')}\n"
                f"[id: {match['id']}, расстояние: {match['distance']:.3f}]\n"
                f"{match['text']}"
            )
    return "\n\n---\n\n".join(blocks)


def run_pipeline(text_path: Path | str = DEFAULT_TEXT_PATH) -> str:
    """Полный цикл: текст документов -> чанки -> поиск дел -> промпт -> GigaChat -> анализ."""
    path = Path(text_path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Файл {path} не найден. Сначала загрузите PDF через веб-интерфейс (/upload)."
        )
    user_text = path.read_text(encoding="utf-8").strip()
    if not user_text:
        raise ValueError(f"Файл {path} пуст: текст документов не извлечён.")

    chunks = chunk_text(
        text=user_text,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        metadata={"source": "user_document"},
    )
    if not chunks:
        raise RuntimeError("Не удалось разбить текст документов на чанки.")

    # search_cases сам вызывает embed_queries() (query-модель) и ищет в court_cases.
    # При отсутствующей коллекции бросает RuntimeError с понятным сообщением.
    search_results = search_cases(chunks, top_k=TOP_K)
    similar_cases = format_similar_cases(search_results)
    if not similar_cases:
        logger.warning("Поиск не вернул судебных дел; промпт будет с обозначением отсутствия практики")

    prompt = build_legal_analysis_prompt(user_text, similar_cases)
    return chat([{"role": "user", "content": prompt}], max_tokens=4096)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        print(run_pipeline())
    except Exception as e:
        print(f"Ошибка pipeline: {e}")
        raise SystemExit(1)
