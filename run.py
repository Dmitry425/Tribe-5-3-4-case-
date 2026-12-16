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
from fastapi import FastAPI, HTTPException as ApiError, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
MONITOR = ROOT / "case_4" / "frontend"
DIAGRAM = ROOT / "case_3" / "case-3-diagram"
API = os.environ.get("MONITOR_API", "http://127.0.0.1:8000").rstrip("/")
READ_PATH = re.compile(
    r"/(?:healthz|readyz|api/v1/(?:integrations/netdoc/topology"
    r"|objects(?:/[a-z0-9][a-z0-9._-]{0,95}/(?:latest|history))?))"
)

# Кейс 3 использует абсолютные импорты netdoc при самостоятельном запуске.
sys.path.insert(0, str(ROOT / "case_3"))
from case_3.api import app as netdoc  # noqa: E402

mimetypes.add_type("text/javascript", ".mjs")
app = FastAPI(openapi_url=None)


@app.get("/healthz")
@app.get("/readyz")
@app.get("/api/v1/{path:path}")
def monitor_read(request: Request) -> Response:
    """Передаём только публичные запросы чтения, без cookies и токенов."""
    path = request.scope["path"]
    if not READ_PATH.fullmatch(path):
        raise ApiError(404, "Маршрут недоступен")
    url = API + path
    if request.url.query:
        url += "?" + request.url.query

    try:
        with urlopen(url, timeout=7) as upstream:
            body = upstream.read()
            status = upstream.status
    except HTTPError as error:
        body = error.read()
        status = error.code
    except (OSError, HTTPException):
        return JSONResponse({"message": "Сервер мониторинга недоступен"}, 502)

    return Response(
        content=body,
        status_code=status,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/topology")
def topology_redirect() -> RedirectResponse:
    return RedirectResponse("/topology/")


@app.get("/topology/")
@app.get("/topology/index.html")
def topology() -> HTMLResponse:
    # Дополняем навигацию только в общем приложении. Исходники №3 автономны.
    html = (DIAGRAM / "index.html").read_text(encoding="utf-8")
    script = '<script type="module" src="/topology-link.mjs"></script>'
    return HTMLResponse(html.replace("</head>", script + "</head>", 1))


# Конкретные маршруты чтения №4 должны стоять выше общего префикса API №3.
app.mount("/api", netdoc)
app.mount("/topology", StaticFiles(directory=DIAGRAM))
app.mount("/", StaticFiles(directory=MONITOR, html=True))


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("WEB_HOST", "127.0.0.1"),
        port=int(os.environ.get("WEB_PORT", "5500")),
    )
