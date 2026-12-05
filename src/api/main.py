from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from src.api.routes import router

app = FastAPI(title="Legal RAG")
app.include_router(router)

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"


@app.get("/")
def index():
    return FileResponse(TEMPLATE_PATH, media_type="text/html")
