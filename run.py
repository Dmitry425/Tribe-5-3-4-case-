"""Единая точка входа для сайта ZUNAMI. API мониторинга работает отдельно."""

import mimetypes
import os
import re
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi import HTTPException as ApiError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
MONITOR = ROOT / "case_4" / "frontend"
DIAGRAM = ROOT / "case_3" / "case-3-diagram"
API = os.environ.get("MONITOR_API", "http://127.0.0.1:8000").rstrip("/")
READ_PATH = re.compile(
    r"/(?:healthz|readyz|api/v1/(?:"
    r"integrations/netdoc/topology"
    r"|objects(?:/[a-z0-9][a-z0-9._-]{0,95}/(?:latest|history))?"
    r"))"
)

sys.path.insert(0, str(ROOT / "case_3"))
from case_3.api import app as netdoc  # noqa: E402

mimetypes.add_type("text/javascript", ".mjs")
app = FastAPI(openapi_url=None)


def _monitor_url(request: Request) -> str:
    path = request.scope["path"]
    if READ_PATH.fullmatch(path) is None:
        raise ApiError(404, "Маршрут недоступен")

    url = API + path
    query = request.url.query
    if not query:
        return url

    return f"{url}?{query}"


@app.get("/healthz")
@app.get("/readyz")
@app.get("/api/v1/{path:path}")
def monitor_read(request: Request) -> Response:
    """Передаём только публичные запросы чтения, без cookies и токенов."""
    url = _monitor_url(request)

    try:
        with urlopen(url, timeout=7) as upstream:
            body = upstream.read()
            status_code = upstream.status
    except HTTPError as error:
        body = error.read()
        status_code = error.code
    except (OSError, HTTPException):
        return JSONResponse(
            content={"message": "Сервер мониторинга недоступен"},
            status_code=502,
        )

    return Response(
        content=body,
        status_code=status_code,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/topology")
def topology_redirect() -> RedirectResponse:
    return RedirectResponse(url="/topology/")


@app.get("/topology/")
@app.get("/topology/index.html")
def topology() -> HTMLResponse:
    index_path = DIAGRAM / "index.html"
    page = index_path.read_text(encoding="utf-8")

    link_script = '<script type="module" src="/topology-link.mjs"></script>'
    head_end = "</head>"
    linked_page = page.replace(head_end, link_script + head_end, 1)
    return HTMLResponse(content=linked_page)


app.mount("/api", netdoc)
app.mount("/topology", StaticFiles(directory=DIAGRAM))
app.mount("/", StaticFiles(directory=MONITOR, html=True))


if __name__ == "__main__":
    host = os.environ.get("WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("WEB_PORT", "5500"))
    uvicorn.run(app, host=host, port=port)
