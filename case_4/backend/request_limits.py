from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


MAX_BODY_BYTES = 1024 * 1024


class RequestLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("PUT", "POST"):
            await self.app(scope, receive, send)
            return

        remaining = MAX_BODY_BYTES

        async def limited_receive() -> Message:
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(status_code=422)
            return message

        await self.app(scope, limited_receive, send)
