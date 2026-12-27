import json
import logging
import re
from collections.abc import Callable
from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.files.uploadhandler import MemoryFileUploadHandler, StopUpload
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .models import Person

_MAX_PHOTO_BYTES = 5_000_000
_MAX_FACE_BODY_BYTES = 5_100_000
_FACE_RETRY_MAX_SIDE = 640
_logger = logging.getLogger(__name__)


def _is_face_upload_path(path: str) -> bool:
    return bool(re.fullmatch(
        r"/console/persons/(?:new|[0-9a-f]{8}-[0-9a-f]{4}-"
        r"[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/edit)/",
        path,
    ))


class _MemoryFaceUploadHandler(MemoryFileUploadHandler):
    def handle_raw_input(
        self, input_data: Any, META: Any, content_length: Any, boundary: Any,
        encoding: Any = None,
    ) -> None:
        self.activated = True

    def new_file(self, *args: Any, **kwargs: Any) -> None:
        self._size = 0
        super().new_file(*args, **kwargs)

    def receive_data_chunk(self, raw_data: bytes, start: int) -> None:
        self._size += len(raw_data)
        if self._size > _MAX_PHOTO_BYTES:
            setattr(self.request, "_face_upload_too_large", True)
            raise StopUpload(connection_reset=False)
        super().receive_data_chunk(raw_data, start)


class _FaceUploadMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if _is_face_upload_path(request.path_info) and request.method == "POST":
            try:
                content_length = int(request.META.get("CONTENT_LENGTH") or "0")
            except ValueError:
                content_length = 0
            if content_length > _MAX_FACE_BODY_BYTES:
                return HttpResponse(status=413)
            request.upload_handlers = [_MemoryFaceUploadHandler(request)]
        return self.get_response(request)


class _PersonForm(forms.Form):
    name = forms.CharField(max_length=128, label="Nombre")
    photo = forms.FileField(label="Foto")

    def clean_photo(self) -> bytes | None:
        photo = self.cleaned_data["photo"]
        if photo is None:
            return None
        if photo.size > _MAX_PHOTO_BYTES:
            raise forms.ValidationError("La foto no puede superar 5.000.000 bytes.")
        data = photo.read()
        if not (
            data.startswith(b"\xff\xd8\xff")
            or data.startswith(b"\x89PNG\r\n\x1a\n")
        ):
            raise forms.ValidationError("La foto debe ser JPEG o PNG.")
        try:
            with BytesIO(data) as stream, Image.open(stream, formats=("JPEG", "PNG")) as image:
                width, height = image.size
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError("La foto no es una imagen válida.") from exc
        if (
            width > settings.NEXO_FACE_PHOTO_MAX_SIDE
            or height > settings.NEXO_FACE_PHOTO_MAX_SIDE
            or width * height > settings.NEXO_FACE_PHOTO_MAX_PIXELS
        ):
            raise forms.ValidationError("La foto supera las dimensiones permitidas.")
        return data


@staff_member_required(login_url="/admin/login/")
def _person_list(request: HttpRequest) -> HttpResponse:
    return render(request, "console/persons.html", {
        "persons": Person.objects.only("id", "name").order_by("name", "id"),
    })


@staff_member_required(login_url="/admin/login/")
def _person_delete(request: HttpRequest, pk: Any) -> HttpResponse:
    person = get_object_or_404(Person, pk=pk)
    if request.method == "POST":
        person.delete()
        messages.success(request, "Persona eliminada.")
        return redirect("console:person-list")
    return render(request, "console/confirm_delete.html", {
        "title": "Eliminar persona",
        "object_label": person.name,
        "warning": "Los eventos históricos se conservarán sin una persona asociada.",
        "back_url": "console:person-list",
    })


@staff_member_required(login_url="/admin/login/")
def _person_form(request: HttpRequest, pk: Any = None) -> HttpResponse:
    person = get_object_or_404(Person, pk=pk) if pk is not None else None
    if request.method == "POST":
        form = _PersonForm(request.POST, request.FILES)
    else:
        form = _PersonForm(initial={"name": person.name} if person else None)
    if person:
        form.fields["photo"].required = False
        form.fields["photo"].help_text = "Deja la foto vacía para conservar el rostro actual."
    if request.method == "POST":
        if getattr(request, "_face_upload_too_large", False):
            form.is_valid()
            form.add_error("photo", "La foto no puede superar 5.000.000 bytes.")
        elif form.is_valid():
            try:
                data = form.cleaned_data["photo"]
                if data is None and person:
                    person.name = form.cleaned_data["name"]
                    person.save(update_fields=["name"])
                    messages.success(request, "Persona guardada.")
                    return redirect("console:person-list")
                image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is None:
                    form.add_error("photo", "La foto no es una imagen válida.")
                else:
                    height, width = image.shape[:2]
                    detector = cv2.FaceDetectorYN.create(
                        str(settings.NEXO_FACE_DETECTOR_PATH), "", (width, height),
                        0.9, 0.3, 5000,
                    )
                    _, faces = detector.detect(image)
                    if (
                        (faces is None or len(faces) == 0)
                        and max(width, height) > _FACE_RETRY_MAX_SIDE
                    ):
                        scale = _FACE_RETRY_MAX_SIDE / max(width, height)
                        size = (
                            max(1, round(width * scale)),
                            max(1, round(height * scale)),
                        )
                        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
                        detector.setInputSize(size)
                        _, faces = detector.detect(image)
                    if faces is None or len(faces) != 1:
                        form.add_error("photo", "La foto debe contener exactamente un rostro.")
                    else:
                        recognizer = cv2.FaceRecognizerSF.create(
                            str(settings.NEXO_FACE_RECOGNIZER_PATH), ""
                        )
                        aligned = recognizer.alignCrop(image, faces[0])
                        vector = recognizer.feature(aligned).reshape(-1)
                        if vector.size != 128 or not np.isfinite(vector).all():
                            raise ValueError("Vector facial inválido")
                        embedding = json.dumps(vector.tolist(), allow_nan=False)
                        if person:
                            person.name = form.cleaned_data["name"]
                            person.face_embedding = embedding
                            person.save(update_fields=["name", "face_embedding"])
                            messages.success(request, "Persona guardada.")
                            return redirect("console:person-list")
                        Person.objects.create(
                            name=form.cleaned_data["name"], face_embedding=embedding,
                        )
                        messages.success(request, "Persona registrada.")
                        return redirect("console:person-list")
            except (cv2.error, OSError, ValueError):
                _logger.exception("Error al procesar el registro facial")
                form.add_error("photo", "No se pudo procesar la foto.")
    return render(request, "console/person_form.html", {
        "form": form, "editing": person is not None,
    })
