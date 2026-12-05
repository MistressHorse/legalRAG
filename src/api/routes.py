import logging
import threading
from pathlib import Path

from fastapi import APIRouter, Body, File, UploadFile
from fastapi.responses import JSONResponse

from src.ingestion.cleaning import extract_text_from_pdf
from src.ingestion.loaders import check_empty, read_pdf, validate_format
from src.pipeline import run_pipeline

logger = logging.getLogger(__name__)

router = APIRouter()

ROOT_DIR = Path(__file__).resolve().parents[2]
UPLOAD_DIR = ROOT_DIR / "data" / "uploads"
MERGED_TEXT_PATH = UPLOAD_DIR / "upload_documents.txt"
MAX_FILES = 5
MAX_FILE_SIZE = 20 * 1024 * 1024

_analyze_lock = threading.Lock()


@router.post("/upload")
async def upload(files: list[UploadFile] = File(...)):
    if len(files) > MAX_FILES:
        return JSONResponse(
            status_code=400,
            content={"error": f"Можно загрузить не более {MAX_FILES} файлов."},
        )

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    errors: list[str] = []
    texts: list[str] = []

    for file in files:
        filename = Path(file.filename or "").name
        content = await file.read()

        if not validate_format(filename):
            errors.append(f"{filename or 'без имени'}: допустимы только файлы .pdf.")
            continue
        if check_empty(content):
            errors.append(f"{filename}: файл пуст.")
            continue
        if len(content) > MAX_FILE_SIZE:
            errors.append(f"{filename}: размер больше 20 МБ, файл не принят.")
            continue
        doc = read_pdf(content)
        if doc is None:
            errors.append(f"{filename}: не удалось прочитать PDF (файл повреждён?).")
            continue
        doc.close()

        file_path = UPLOAD_DIR / filename
        file_path.write_bytes(content)
        text = extract_text_from_pdf(str(file_path))
        if not text.strip():
            file_path.unlink(missing_ok=True)
            errors.append(f"{filename}: в PDF нет извлекаемого текста (возможно, это скан).")
            continue

        file_path.unlink(missing_ok=True)
        saved.append(filename)
        texts.append(f"Файл: {filename}\n{'=' * 60}\n{text}\n")

    if not saved:
        return JSONResponse(
            status_code=400,
            content={"error": "Не удалось обработать ни один файл.", "files": [], "errors": errors},
        )

    MERGED_TEXT_PATH.write_text("".join(texts), encoding="utf-8")
    return {"files": saved, "errors": errors}


@router.post("/files/remove")
def remove_file(filename: str = Body(..., embed=True)):
    if not MERGED_TEXT_PATH.is_file():
        return JSONResponse(status_code=400, content={"error": "Нет загруженных файлов."})

    blocks: list[str] = []
    current: list[str] = []
    for line in MERGED_TEXT_PATH.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.startswith("Файл: "):
            if current:
                blocks.append("".join(current))
            current = [line]
        elif current:
            current.append(line)
    if current:
        blocks.append("".join(current))

    kept = [b for b in blocks if b.split("\n", 1)[0] != f"Файл: {filename}"]
    if len(kept) == len(blocks):
        return JSONResponse(status_code=404, content={"error": "Файл не найден среди загруженных."})

    if kept:
        MERGED_TEXT_PATH.write_text("".join(kept), encoding="utf-8")
    else:
        MERGED_TEXT_PATH.unlink(missing_ok=True)
    return {"files": [b.split("\n", 1)[0][len("Файл: "):] for b in kept]}


@router.post("/analyze")
def analyze():
    if not MERGED_TEXT_PATH.is_file():
        return JSONResponse(
            status_code=400,
            content={"error": "Сначала загрузите PDF-документы."},
        )
    if not _analyze_lock.acquire(blocking=False):
        return JSONResponse(
            status_code=409,
            content={"error": "Анализ уже выполняется, дождитесь завершения."},
        )
    try:
        analysis = run_pipeline(MERGED_TEXT_PATH)
    except (FileNotFoundError, ValueError) as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception:
        logger.exception("Ошибка выполнения pipeline")
        return JSONResponse(
            status_code=502,
            content={
                "error": "Не удалось получить анализ. Проверьте, что индекс судебной базы построен "
                "и GigaChat доступен, затем повторите запрос."
            },
        )
    finally:
        _analyze_lock.release()
    return {"analysis": analysis}
