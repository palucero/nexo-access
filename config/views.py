from collections import defaultdict
from pathlib import Path, PureWindowsPath
import re
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import CharField, Count, F, Q, Value
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Cast
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from actuators.models import Actuator
from audit.models import ActivationAudit, OutboxItem
from audit.worker import process_item
from ingestion.models import Camera, DetectionEvent, PersonDetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule

from .forms import (
    ActivationRuleForm, CameraForm, ListVehiclesForm, RecentEventsFilterForm,
    SystemParametersForm, VehicleForm,
)
from .models import SystemParameters

OUTBOX_STATUS_TITLES = {
    OutboxItem.Status.PENDING: "Pendiente de envío",
    OutboxItem.Status.PROCESSING: "Procesando",
    OutboxItem.Status.SENT: "Ejecutada",
    OutboxItem.Status.FAILED: "Falló el envío",
}


@staff_member_required(login_url="/admin/login/")
def dashboard(request):
    context = {
        "vehicle_count": Vehicle.objects.count(),
        "list_count": ListVehicles.objects.count(),
        "rule_count": ActivationRule.objects.count(),
        "active_rule_count": ActivationRule.objects.filter(active=True).count(),
        "actuator_count": Actuator.objects.filter(active=True).count(),
        "pending_count": OutboxItem.objects.filter(
            status=OutboxItem.Status.PENDING
        ).count(),
        "failed_count": OutboxItem.objects.filter(
            status=OutboxItem.Status.FAILED
        ).count(),
        **_recent_events_context(request),
    }
    return render(request, "console/dashboard.html", context)


def _recent_events_context(request):
    form = RecentEventsFilterForm(request.GET)
    plates = DetectionEvent.objects.all()
    persons = PersonDetectionEvent.objects.all()
    if form.is_valid():
        filters = form.cleaned_data
        if filters["date"]:
            plates = plates.filter(timestamp__date=filters["date"])
            persons = persons.filter(timestamp__date=filters["date"])
        if filters["camera"]:
            plates = plates.filter(camera_id=filters["camera"])
            persons = persons.filter(camera_id=filters["camera"])
        if filters["type"] == "plate":
            persons = persons.none()
        elif filters["type"] == "person":
            plates = plates.filter(type=DetectionEvent.Type.PERSON)
        if filters["type"] == "plate":
            plates = plates.filter(type=DetectionEvent.Type.VEHICLE)
    else:
        plates = plates.none()
        persons = persons.none()

    def event_keys(queryset, kind):
        return (
            queryset.order_by()
            .annotate(kind=Value(kind, output_field=CharField()), sort_id=Cast("pk", CharField()))
            .values_list("timestamp", "kind", "sort_id")
        )

    combined = event_keys(plates, "plate").union(
        event_keys(persons, "person"), all=True
    ).order_by("-timestamp", "-kind", "-sort_id")
    page = Paginator(combined, SystemParameters.current().recent_events_page_size).get_page(
        request.GET.get("page")
    )
    keys = list(page.object_list)
    plate_ids = [identifier for _, kind, identifier in keys if kind == "plate"]
    person_ids = [UUID(identifier) for _, kind, identifier in keys if kind == "person"]
    plates_by_id = {str(event.pk): event for event in DetectionEvent.objects.filter(pk__in=plate_ids).defer("image")}
    persons_by_id = {
        str(event.pk): event
        for event in PersonDetectionEvent.objects.filter(pk__in=person_ids)
        .select_related("person").defer("person__face_embedding")
    }
    selected = [
        (timestamp, kind, identifier, event)
        for timestamp, kind, identifier in keys
        if (event := (plates_by_id if kind == "plate" else persons_by_id).get(
            identifier if kind == "plate" else str(UUID(identifier))
        ))
    ]
    events = [event for _, kind, _, event in selected if kind == "plate"]
    vehicles_by_plate = {
        vehicle.plate: vehicle
        for vehicle in Vehicle.objects.filter(
            plate__in={
                event.data for event in events
                if event.type == DetectionEvent.Type.VEHICLE and event.data
            }
        ).prefetch_related("vehicle_lists")
    }

    outbox_by_event = defaultdict(list)
    outbox_items = (
        OutboxItem.objects.filter(detection__in=events)
        .select_related("rule", "actuator", "action")
        .order_by("rule_id")
    )
    for item in outbox_items:
        outbox_by_event[item.detection_id].append(item)

    rules_by_camera = defaultdict(list)
    camera_rules = (
        ActivationRule.objects.filter(
            active=True,
            actuator__active=True,
            action__actuator_id=F("actuator_id"),
            camera__name__in={event.camera_id for event in events},
        )
        .select_related("actuator", "action", "camera")
        .order_by("id")
    )
    for rule in camera_rules:
        rules_by_camera[rule.camera.name].append(rule)

    rows = []
    for _, kind, _, event in selected:
        if kind == "person":
            rows.append({
                "id": event.event_id,
                "type": "Persona",
                "is_person": True,
                "is_legacy_person": True,
                "received_at": event.timestamp,
                "camera_id": event.camera_id,
                "identification": event.person.name if event.person else "Desconocido",
                "confidence": None,
                "valid": None,
                "lists": [],
                "actions": [],
            })
            continue
        vehicle = vehicles_by_plate.get(event.data) if event.type == DetectionEvent.Type.VEHICLE else None
        details = []
        if vehicle is not None:
            details = [
                (label, value)
                for label, value in (
                    ("Marca", vehicle.make),
                    ("Modelo", vehicle.model),
                    ("Color", vehicle.color),
                )
                if value
            ]
        rows.append(
            {
                "id": event.id,
                "type": "Persona" if event.type == DetectionEvent.Type.PERSON else "Vehículo",
                "is_person": event.type == DetectionEvent.Type.PERSON,
                "is_legacy_person": False,
                "received_at": event.timestamp,
                "camera_id": event.camera_id,
                "identification": event.data if event.type == DetectionEvent.Type.VEHICLE and event.data else "Desconocido",
                "valid": event.valid,
                "confidence": event.confidence,
                "details": details,
                "lists": sorted(
                    vehicle_list.name for vehicle_list in vehicle.vehicle_lists.all()
                )
                if vehicle is not None
                else [],
                "actions": _event_actions(
                    outbox_by_event[event.id],
                    rules_by_camera[event.camera_id],
                ) if event.type == DetectionEvent.Type.VEHICLE else [],
            }
        )
    query = request.GET.copy()
    query.pop("page", None)
    encoded_query = query.urlencode()
    return {
        "recent_events": rows,
        "recent_events_filter": form,
        "recent_events_cameras": Camera.objects.order_by("name"),
        "recent_events_page": page,
        "recent_events_query": f"{encoded_query}&" if encoded_query else "",
    }


def _event_actions(outbox_items, camera_rules):
    actions = []
    has_automatic_rule = False
    represented_rules = set()
    for item in outbox_items:
        represented_rules.add(item.rule_id)
        automatic = item.rule.run_immediately
        has_automatic_rule = has_automatic_rule or automatic
        executable = not automatic and item.status == OutboxItem.Status.PENDING
        actions.append(
            {
                "label": f"{item.actuator.name} - {item.action.name}",
                "rule_id": item.rule_id,
                "executable": executable,
                "title": OUTBOX_STATUS_TITLES.get(item.status, item.status),
            }
        )

    if not has_automatic_rule:
        for rule in camera_rules:
            if rule.id in represented_rules:
                continue
            actions.append(
                {
                    "label": f"{rule.actuator.name} - {rule.action.name}",
                    "rule_id": rule.id,
                    "executable": True,
                    "title": "Ejecutar acción",
                }
            )
    return actions


@staff_member_required(login_url="/admin/login/")
@require_POST
def execute_event_action(request, event_id, rule_id):
    event = get_object_or_404(DetectionEvent, pk=event_id)
    if event.type != DetectionEvent.Type.VEHICLE:
        raise Http404
    rule = get_object_or_404(
        ActivationRule.objects.select_related("actuator", "action", "camera"),
        pk=rule_id,
    )

    try:
        with transaction.atomic():
            item = (
                OutboxItem.objects.select_for_update()
                .select_related("detection", "rule", "actuator", "action")
                .filter(detection=event, rule=rule)
                .first()
            )
            if item is None:
                eligible = (
                    rule.active
                    and rule.actuator.active
                    and rule.action.actuator_id == rule.actuator_id
                    and rule.camera is not None
                    and rule.camera.name == event.camera_id
                )
                if not eligible:
                    messages.error(request, "La acción no está disponible para este evento.")
                    return redirect("console:dashboard")
                item = OutboxItem.objects.create(
                    detection=event,
                    rule=rule,
                    actuator=rule.actuator,
                    action=rule.action,
                    status=OutboxItem.Status.PROCESSING,
                )
                ActivationAudit.objects.create(
                    read_id=event.read_id,
                    rule_id=rule.id,
                    decision="action_scheduled",
                    action_name=rule.action.name,
                    result="pending",
                )
            elif item.status == OutboxItem.Status.PENDING:
                item.status = OutboxItem.Status.PROCESSING
                item.save(update_fields=["status"])
            else:
                messages.error(request, "La acción ya fue ejecutada o está en proceso.")
                return redirect("console:dashboard")
    except IntegrityError:
        messages.error(request, "La acción ya fue ejecutada o está en proceso.")
        return redirect("console:dashboard")

    process_item(item)
    label = f"{item.actuator.name} - {item.action.name}"
    if item.status == OutboxItem.Status.SENT:
        messages.success(request, f"Acción ejecutada: {label}.")
    else:
        messages.error(request, f"No se pudo ejecutar la acción: {label}.")
    return redirect("console:dashboard")


@staff_member_required(login_url="/admin/login/")
def dashboard_recent_events(request):
    return render(
        request,
        "console/_recent_events.html",
        _recent_events_context(request),
    )


@staff_member_required(login_url="/admin/login/")
@require_http_methods(["GET", "POST"])
def system_parameters(request):
    form = SystemParametersForm(
        request.POST if request.method == "POST" else None,
        instance=SystemParameters.current(),
    )
    if request.method == "POST" and form.is_valid():
        SystemParameters.objects.update_or_create(pk=1, defaults=form.cleaned_data)
        messages.success(request, "Parametrización guardada.")
        return redirect("console:system-parameters")
    return render(
        request, "console/form.html",
        {
            "form": form,
            "title": "Parametrización",
            "back_url": "console:dashboard",
        },
    )


@staff_member_required(login_url="/admin/login/")
def detection_image(request, event_id, kind):
    suffixes = {"vehicle": ("_vehicle.jpg", "image/jpeg")}
    if kind not in suffixes:
        raise Http404
    event = get_object_or_404(DetectionEvent, pk=event_id)
    if event.image:
        response = HttpResponse(bytes(event.image), content_type="image/jpeg")
        if request.GET.get("download") == "1":
            response["Content-Disposition"] = f'attachment; filename="detection-{event.id}.jpg"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response
    if event.type != DetectionEvent.Type.VEHICLE:
        raise Http404
    suffix, content_type = suffixes[kind]
    return _detection_image_response(
        request, getattr(event, f"{kind}_image_uri"), event.read_id, suffix, content_type,
        legacy_lookup=True,
    )


@staff_member_required(login_url="/admin/login/")
def person_detection_image(request, event_id, kind):
    suffixes = {"person": ("_person.jpg", "image/jpeg")}
    if kind not in suffixes:
        raise Http404
    event = get_object_or_404(PersonDetectionEvent, pk=event_id)
    suffix, content_type = suffixes[kind]
    return _detection_image_response(
        request, getattr(event, f"{kind}_image_uri"), str(event.event_id), suffix, content_type,
    )


def _detection_image_response(request, uri, identifier, suffix, content_type, legacy_lookup=False):
    root = Path(settings.DETECTION_IMAGES_ROOT).resolve()
    filename = f"{identifier}{suffix}"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
        raise Http404

    if uri:
        normalized = uri.replace("\\", "/")
        path = Path(normalized)
        if not path.is_absolute() and not PureWindowsPath(uri).is_absolute():
            if normalized.startswith("data/images/"):
                normalized = normalized[len("data/images/"):]
            path = root / normalized
        path = path.resolve()
        if not path.is_relative_to(root) or path.name != filename:
            raise Http404
    elif legacy_lookup:
        # Older events did not persist URIs; locate their unique read ID on demand.
        matches = [p for p in root.rglob(filename) if p.resolve().is_relative_to(root) and p.is_file()]
        if len(matches) != 1:
            raise Http404
        path = matches[0]
    else:
        raise Http404

    try:
        response = FileResponse(
            path.open("rb"),
            content_type=content_type,
            as_attachment=request.GET.get("download") == "1",
        )
    except (FileNotFoundError, IsADirectoryError):
        raise Http404 from None
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@staff_member_required(login_url="/admin/login/")
def vehicle_list(request):
    return render(
        request,
        "console/vehicles.html",
        {"vehicles": Vehicle.objects.order_by("plate")},
    )


@staff_member_required(login_url="/admin/login/")
def vehicle_form(request, pk=None):
    instance = get_object_or_404(Vehicle, pk=pk) if pk is not None else None
    form = VehicleForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Vehículo guardado.")
        return redirect("console:vehicle-list")
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar vehículo" if instance else "Nuevo vehículo",
            "back_url": "console:vehicle-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def vehicle_delete(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    if request.method == "POST":
        vehicle.delete()
        messages.success(request, "Vehículo eliminado de las listas.")
        return redirect("console:vehicle-list")
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar vehículo",
            "object_label": vehicle.plate,
            "back_url": "console:vehicle-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def vehicle_list_collection(request):
    return render(
        request,
        "console/lists.html",
        {
            "lists": ListVehicles.objects.annotate(
                active_vehicle_count=Count(
                    "vehicles",
                    filter=Q(vehicles__active=True),
                )
            ).order_by("name")
        },
    )


@staff_member_required(login_url="/admin/login/")
def vehicle_list_form(request, pk=None):
    instance = (
        get_object_or_404(ListVehicles, pk=pk)
        if pk is not None
        else None
    )
    form = ListVehiclesForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Lista de vehículos guardada.")
        return redirect("console:list-list")
    selected_ids = {
        str(getattr(value, "pk", value)) for value in form["vehicles"].value() or []
    }
    vehicle_rows = [
        (vehicle, str(vehicle.pk) in selected_ids)
        for vehicle in Vehicle.objects.order_by("plate")
    ]
    return render(
        request,
        "console/list_form.html",
        {
            "form": form,
            "title": "Editar lista" if instance else "Nueva lista de vehículos",
            "back_url": "console:list-list",
            "vehicle_rows": vehicle_rows,
            "has_selected": any(selected for _, selected in vehicle_rows),
        },
    )


@staff_member_required(login_url="/admin/login/")
def vehicle_list_delete(request, pk):
    vehicle_list = get_object_or_404(ListVehicles, pk=pk)
    if request.method == "POST":
        if vehicle_list.activation_rules.exists():
            messages.error(
                request,
                "No se puede eliminar una lista asociada a reglas activas o históricas.",
            )
            return redirect("console:list-list")
        vehicle_list.delete()
        messages.success(request, "Lista eliminada.")
        return redirect("console:list-list")
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar lista",
            "object_label": vehicle_list.name,
            "back_url": "console:list-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def camera_list(request):
    return render(
        request,
        "console/cameras.html",
        {"cameras": Camera.objects.order_by("name")},
    )


@staff_member_required(login_url="/admin/login/")
def camera_form(request, pk=None):
    instance = get_object_or_404(Camera, pk=pk) if pk is not None else None
    form = CameraForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Cámara guardada.")
        return redirect("console:camera-list")
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar cámara" if instance else "Nueva cámara",
            "back_url": "console:camera-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def camera_delete(request, pk):
    camera = get_object_or_404(Camera, pk=pk)
    if request.method == "POST":
        try:
            camera.delete()
        except ProtectedError:
            messages.error(
                request,
                "No se puede eliminar una cámara asociada a reglas.",
            )
        else:
            messages.success(request, "Cámara eliminada.")
        return redirect("console:camera-list")
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar cámara",
            "object_label": camera.name,
            "warning": "Si la cámara vuelve a enviar eventos, se registrará de nuevo.",
            "back_url": "console:camera-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def rule_list(request):
    rules = ActivationRule.objects.select_related(
        "vehicle_list",
        "actuator",
        "action",
        "camera",
    ).order_by("id")
    return render(request, "console/rules.html", {"rules": rules})


@staff_member_required(login_url="/admin/login/")
def rule_form(request, pk=None):
    instance = get_object_or_404(ActivationRule, pk=pk) if pk is not None else None
    form = ActivationRuleForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Regla guardada.")
        return redirect("console:rule-list")
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar regla" if instance else "Nueva regla",
            "back_url": "console:rule-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def rule_delete(request, pk):
    rule = get_object_or_404(ActivationRule, pk=pk)
    if request.method == "POST":
        try:
            rule.delete()
        except ProtectedError:
            messages.error(
                request,
                "La regla tiene registros asociados y no puede eliminarse.",
            )
        else:
            messages.success(request, "Regla eliminada.")
        return redirect("console:rule-list")
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar regla",
            "object_label": f"Regla {rule.id}",
            "back_url": "console:rule-list",
        },
    )
