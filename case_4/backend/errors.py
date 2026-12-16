from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: list | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []


def api_error_handler(request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        headers={"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None,
        content={"code": error.code, "message": error.message, "details": error.details},
    )


def validation_error_handler(request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        {"field": ".".join(map(str, issue["loc"])), "message": issue["msg"]}
        for issue in error.errors()[:100]
    ]
    return api_error_handler(request, ApiError(422, "validation_error", "Проверьте поля запроса", details))


def http_error_handler(request: Request, error: HTTPException) -> JSONResponse:
    if error.status_code in (400, 422):
        return api_error_handler(
            request, ApiError(422, "validation_error", "Проверьте тело запроса")
        )
    return JSONResponse(
        status_code=error.status_code,
        headers=error.headers,
        content={"code": "http_error", "message": "Ошибка HTTP", "details": []},
    )


def internal_error_handler(request: Request, error: Exception) -> JSONResponse:
    return api_error_handler(
        request, ApiError(500, "internal_error", "Внутренняя ошибка сервера")
    )
