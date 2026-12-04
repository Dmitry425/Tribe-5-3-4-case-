"""Small HTTP client shared by the runnable onboarding examples."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(base_url, path, token=None, data=None, method=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")
    req = Request(base_url.rstrip("/") + "/api/v1/" + path, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    except HTTPError as exc:
        explanation = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} на {path}: {explanation}") from exc
