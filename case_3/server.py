"""Serve the diagram editor and the case 3 API on one origin."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from api import app as netdoc

frontend = Path(__file__).resolve().parent / "case-3-diagram"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/api", netdoc)
app.mount("/", StaticFiles(directory=frontend, html=True))
