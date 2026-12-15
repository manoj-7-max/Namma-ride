import asyncio
from collections import deque
from time import monotonic

from starlette.responses import JSONResponse

MAX_BODY = 12 * 1024
WINDOW_SECONDS = 60
PER_SOURCE = 24
GLOBAL_REQUESTS = 120
MAX_IN_FLIGHT = 8
GOOGLE_PATHS = {
    "/api/v1/auth/google/link",
    "/api/v1/auth/google/login",
    "/api/v1/auth/google/unlink",
}


class GoogleRequestLimits:
    """Bound Google exchange work per worker; ingress limits still apply across workers."""

    def __init__(self, app):
        self.app = app
        self.recent = deque()
        self.counts = {}
        self.in_flight = 0

    def admit(self, source: str, now: float) -> bool:
        cutoff = now - WINDOW_SECONDS
        while self.recent and self.recent[0][0] <= cutoff:
            _, address = self.recent.popleft()
            self.counts[address] -= 1
            if not self.counts[address]:
                del self.counts[address]
        if (
            len(self.recent) >= GLOBAL_REQUESTS
            or self.counts.get(source, 0) >= PER_SOURCE
            or self.in_flight >= MAX_IN_FLIGHT
        ):
            return False
        self.recent.append((now, source))
        self.counts[source] = self.counts.get(source, 0) + 1
        return True

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") not in GOOGLE_PATHS
        ):
            await self.app(scope, receive, send)
            return
        source = (scope.get("client") or ("unknown", 0))[0]
        if not self.admit(source, monotonic()):
            await JSONResponse(
                {"detail": "Too many Google sign-in requests; use email OTP or retry"},
                status_code=429,
                headers={"Retry-After": "60"},
            )(scope, receive, send)
            return
        self.in_flight += 1
        try:
            body = bytearray()
            try:
                async with asyncio.timeout(5):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > MAX_BODY:
                            await JSONResponse(
                                {"detail": "Google sign-in request is too large"},
                                status_code=413,
                            )(scope, receive, send)
                            return
                        body.extend(chunk)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                await JSONResponse(
                    {"detail": "Google sign-in request body timed out"},
                    status_code=408,
                )(scope, receive, send)
                return

            sent_body = False

            async def replay():
                nonlocal sent_body
                if sent_body:
                    return await receive()
                sent_body = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, replay, send)
        finally:
            self.in_flight -= 1
