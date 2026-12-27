"""
ASGI config for config project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os
from contextvars import ContextVar
from io import BytesIO
from typing import Any

import django
from django.core.exceptions import RequestAborted
from django.core.handlers.asgi import ASGIHandler, get_script_prefix

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

django.setup(set_prefix=False)
_face_request: ContextVar[bool] = ContextVar("_face_request", default=False)


class _FaceBodyTooLarge(Exception):
    pass


class _ASGIHandler(ASGIHandler):
    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        from users.views import _is_face_upload_path

        token = _face_request.set(
            scope.get("type") == "http"
            and scope.get("method") == "POST"
            and _is_face_upload_path(scope["path"].removeprefix(get_script_prefix(scope)))
        )
        try:
            try:
                await super().__call__(scope, receive, send)
            except _FaceBodyTooLarge:
                await send({"type": "http.response.start", "status": 413, "headers": []})
                await send({"type": "http.response.body", "body": b""})
        finally:
            _face_request.reset(token)

    def create_request(self, scope: Any, body_file: Any) -> Any:
        if _face_request.get() and not any(
            name.lower() == b"content-length" for name, _ in scope.get("headers", [])
        ):
            body_file.seek(0, 2)
            length = body_file.tell()
            body_file.seek(0)
            scope = {
                **scope,
                "headers": [
                    *scope.get("headers", []),
                    (b"content-length", str(length).encode("ascii")),
                ],
            }
        return super().create_request(scope, body_file)

    async def read_body(self, receive: Any) -> Any:
        if not _face_request.get():
            return await super().read_body(receive)
        from users.views import _MAX_FACE_BODY_BYTES

        body = BytesIO()
        try:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    raise RequestAborted()
                chunk = message.get("body", b"")
                if body.tell() + len(chunk) > _MAX_FACE_BODY_BYTES:
                    raise _FaceBodyTooLarge()
                body.write(chunk)
                if not message.get("more_body", False):
                    body.seek(0)
                    return body
        except BaseException:
            body.close()
            raise


application = _ASGIHandler()
