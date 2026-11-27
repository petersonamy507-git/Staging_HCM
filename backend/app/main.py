import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

import jwt
from app.api.deps import cookie_token
from app.api.v1.api import api_router
from app.api.v1.endpoints import gateway
from app.core.permissions import SYSTEM_DEVELOPER
from app.core.security import decode_access_token
from app.core.config import get_settings
from app.db.session import get_engine
from app.services import request_meter, system_log

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("inoviohcm")


MAX_BODY_BYTES = 12 * 1024 * 1024  # the largest upload is 8 MB; anything bigger than this is refused from its Content-Length
# Routes a direct call may reach with GATEWAY_ONLY: the gateway itself and the biometric devices' own push (they are not browsers and sign with their device key).
DIRECT_OK = {"/api/v1/g", "/api/v1/g/key", "/api/v1/attendance/device-punches"}
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-site"}
API_HEADERS = {"Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'", "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()"}  # an API answer is data, never a page
HSTS = "max-age=31536000; includeSubDomains"  # production only: the browser then refuses plain http for a year


class ConcurrencyLimit:
    """At most `limit` requests are being worked on at once; the next one is told at once that the server is busy (503 and Retry-After) instead of joining a queue that only grows.

    Without it a burst piles up requests the server answers minutes later, to clients that gave up long ago, and nothing else gets through meanwhile. /health (so a monitor can
    tell busy from dead) and the biometric devices' own push are never refused. 0 turns it off."""

    def __init__(self, app, limit: int, exempt: tuple[str, ...]) -> None:
        self.app, self.limit, self.exempt, self.active = app, limit, exempt, 0

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or self.limit <= 0 or scope["path"] in self.exempt:
            await self.app(scope, receive, send)
            return
        if self.active >= self.limit:
            await JSONResponse(status_code=503, content={"detail": "The server is busy. Try again in a moment."}, headers={"Retry-After": "2"})(scope, receive, send)
            return
        self.active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1


class BodyLimit:
    """Refuses a request whose body is bigger than `limit` bytes, counted as it streams in: a client that sends no Content-Length (chunked) or lies about it is cut off too.

    The 413 is sent the moment the limit is passed and the application is told the client went away, so it stops reading (FastAPI would turn an exception into a 400)."""

    def __init__(self, app, limit: int) -> None:
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        seen, refused = 0, False

        async def counted():
            nonlocal seen, refused
            message = await receive()
            if message["type"] == "http.request" and not refused:
                seen += len(message.get("body", b""))
                if seen > self.limit:
                    refused = True
                    await JSONResponse(status_code=413, content={"detail": "The request is too large."})(scope, receive, send)
            return {"type": "http.disconnect"} if refused else message

        async def watched(message):
            if not refused:  # after the 413 whatever the application still tries to say is dropped
                await send(message)

        await self.app(scope, counted, watched)


def _developer_call(request: Request) -> bool:
    """A direct call that carries the developer's token (the developer's browser works in plain, readable calls)."""
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else cookie_token(request)  # the developer's browser carries its sign-in as the session cookie
    if not token:
        return False
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        return False
    return payload.get("role") == SYSTEM_DEVELOPER and not payload.get("purpose")


def create_app() -> FastAPI:
    settings = get_settings()
    production = settings.app_env.strip().lower() == "production"  # the interactive docs list every route: not offered to the public
    app = FastAPI(title=settings.app_name, version="0.1.0", docs_url=None if production else "/docs", openapi_url=None if production else "/openapi.json", redoc_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(BodyLimit, limit=MAX_BODY_BYTES)
    app.add_middleware(ConcurrencyLimit, limit=settings.max_concurrent_requests, exempt=("/health", "/api/v1/attendance/device-punches"))

    @app.middleware("http")
    async def system_logs(request: Request, call_next):
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:  # refused before the body is read and spooled to disk
            return JSONResponse(status_code=413, content={"detail": "The request is too large."})
        gateway_only = settings.gateway_only if settings.gateway_only is not None else production  # a production server takes the browser's calls only through the encrypted gateway
        if gateway_only and request.url.path.startswith("/api/v1/") and request.url.path not in DIRECT_OK and not gateway.is_internal(request) and not _developer_call(request):
            return JSONResponse(status_code=403, content={"detail": "Use the InovioHCM application."})  # the browser's own calls go through POST /api/v1/g
        tick = request_meter.begin()
        try:
            response = await call_next(request)
        except Exception:
            request_meter.finish(tick, request.method, request.url.path, 500)
            raise
        request_meter.finish(tick, request.method, request.url.path, response.status_code)
        if system_log.wants_line(request, response.status_code):
            await run_in_threadpool(system_log.after_request, request, response.status_code)  # the line for Organization > System Logs; never fails the request
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")  # personal data is never kept by a browser or proxy cache
            for name, value in API_HEADERS.items():
                response.headers.setdefault(name, value)
        if production:
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Only plain fields: `ctx` can hold exception objects that are not JSON serializable.
        errors = [
            {"field": ".".join(str(part) for part in err.get("loc", ()) if part != "body"), "message": err.get("msg", ""), "type": err.get("type", "")}
            for err in exc.errors()[:20]
        ]
        return JSONResponse(status_code=422, content={"detail": "Validation failed", "errors": errors})

    @app.exception_handler(SQLAlchemyError)
    async def db_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        log.exception("database error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "A database error occurred."})

    @app.get("/health", tags=["system"])
    def health() -> JSONResponse:
        """For a monitor: 200 when the application can work, 503 when it cannot. It says nothing else to a caller without a sign-in (no product name, no version, no reason)."""
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - whatever the reason, the public answer is the same; the log has the detail
            log.exception("health check failed")
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return JSONResponse({"status": "ok"})

    app.include_router(api_router, prefix="/api/v1")
    if settings.device_sync_minutes > 0 and not settings.database_url:  # tests run on their own database and never start it
        from app.services import device_sync

        device_sync.start(settings.device_sync_minutes)
    return app


app = create_app()
