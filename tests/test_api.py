"""Проверки веб-API без платных вызовов: запуск venv/bin/python tests/test_api.py из корня проекта."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf
from fastapi.testclient import TestClient

import src.api.routes as routes
from src.api.main import app

client = TestClient(app)


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def check_index():
    r = client.get("/")
    assert r.status_code == 200, r.status_code
    assert "<h1>" in r.text
    print("OK: главная страница открывается")


def check_uploads(tmp: Path):
    with patch.object(routes, "UPLOAD_DIR", tmp), patch.object(routes, "MERGED_TEXT_PATH", tmp / "upload_documents.txt"):
        r = client.post("/upload", files=[("files", ("one.pdf", make_pdf("Claim text one"), "application/pdf"))])
        assert r.status_code == 200, r.text
        assert r.json()["files"] == ["one.pdf"]
        merged = tmp / "upload_documents.txt"
        assert merged.is_file() and "Claim text one" in merged.read_text(encoding="utf-8")
        assert not (tmp / "one.pdf").exists()
        print("OK: загрузка одного PDF, создание upload_documents.txt, PDF удалён после извлечения")

        r = client.post("/upload", files=[
            ("files", ("a.pdf", make_pdf("Claim A"), "application/pdf")),
            ("files", ("b.pdf", make_pdf("Claim B"), "application/pdf")),
        ])
        assert r.status_code == 200, r.text
        assert r.json()["files"] == ["a.pdf", "b.pdf"]
        text = merged.read_text(encoding="utf-8")
        assert "Claim A" in text and "Claim B" in text and "one.pdf" not in text
        print("OK: загрузка нескольких PDF, объединение текста")

        r = client.post("/upload", files=[
            ("files", ("bad.txt", b"not pdf", "text/plain")),
            ("files", ("empty.pdf", b"", "application/pdf")),
            ("files", ("broken.pdf", b"%PDF-1.4 broken", "application/pdf")),
        ])
        assert r.status_code == 400, r.text
        assert len(r.json()["errors"]) == 3
        print("OK: отклонены не-PDF, пустой и повреждённый файлы")

        r = client.post("/upload", files=[("files", ("big.pdf", b"x" * (20 * 1024 * 1024 + 1), "application/pdf"))])
        assert r.status_code == 400 and "больше 20 МБ" in r.json()["errors"][0]
        assert not (tmp / "big.pdf").exists()
        print("OK: файл больше 20 МБ отклонён с сообщением")

        r = client.post("/upload", files=[
            ("files", (f"f{i}.pdf", make_pdf("x"), "application/pdf")) for i in range(6)
        ])
        assert r.status_code == 400 and "не более 5" in r.json()["error"]
        print("OK: лимит 5 файлов")

        r = client.post("/upload", files=[
            ("files", ("ok.pdf", make_pdf("Good claim"), "application/pdf")),
            ("files", ("bad.txt", b"x", "text/plain")),
        ])
        assert r.status_code == 200 and r.json()["files"] == ["ok.pdf"] and r.json()["errors"]
        print("OK: частичный успех — валидный PDF принят, ошибка показана")


def check_remove(tmp: Path):
    merged = tmp / "upload_documents.txt"
    with patch.object(routes, "UPLOAD_DIR", tmp), patch.object(routes, "MERGED_TEXT_PATH", merged):
        client.post("/upload", files=[
            ("files", ("a.pdf", make_pdf("Claim A"), "application/pdf")),
            ("files", ("b.pdf", make_pdf("Claim B"), "application/pdf")),
        ])
        r = client.post("/files/remove", json={"filename": "a.pdf"})
        assert r.status_code == 200 and r.json()["files"] == ["b.pdf"], r.text
        text = merged.read_text(encoding="utf-8")
        assert "Claim B" in text and "Claim A" not in text
        print("OK: удаление одного файла, текст остальных сохранён")

        r = client.post("/files/remove", json={"filename": "нет.pdf"})
        assert r.status_code == 404
        r = client.post("/files/remove", json={"filename": "b.pdf"})
        assert r.status_code == 200 and r.json()["files"] == []
        assert not merged.exists()
        print("OK: удаление последнего файла убирает upload_documents.txt; неизвестный файл -> 404")


def check_analyze(tmp: Path):
    merged = tmp / "upload_documents.txt"
    merged.write_text("Файл: ok.pdf\nClaim text\n", encoding="utf-8")
    with patch.object(routes, "MERGED_TEXT_PATH", merged):
        with patch.object(routes, "run_pipeline", return_value="АНАЛИЗ\nстрока 2") as m:
            r = client.post("/analyze")
            assert r.status_code == 200, r.text
            assert r.json()["analysis"] == "АНАЛИЗ\nстрока 2"
            m.assert_called_once_with(merged)
        print("OK: /analyze возвращает результат pipeline (mock, без API)")

        with patch.object(routes, "run_pipeline", side_effect=RuntimeError("нет коллекции")):
            r = client.post("/analyze")
            assert r.status_code == 502 and "error" in r.json()
        print("OK: ошибка pipeline -> понятное сообщение (502)")

        with patch.object(routes, "run_pipeline", side_effect=ValueError("Файл пуст")):
            r = client.post("/analyze")
            assert r.status_code == 400 and r.json()["error"] == "Файл пуст"
        print("OK: ValueError pipeline -> 400 с сообщением")

    with patch.object(routes, "MERGED_TEXT_PATH", tmp / "missing.txt"):
        r = client.post("/analyze")
        assert r.status_code == 400 and "Сначала загрузите" in r.json()["error"]
    print("OK: /analyze без загруженных документов -> 400")


def main():
    check_index()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        check_uploads(tmp)
        check_remove(tmp)
        check_analyze(tmp)
    print("\nВсе проверки пройдены.")


if __name__ == "__main__":
    main()
