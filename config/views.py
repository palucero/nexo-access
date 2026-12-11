from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from actuators.models import Actuator
from audit.models import OutboxItem
from ingestion.models import DetectionEvent
from plates.models import ListVehicles, Vehicle
from rules.models import ActivationRule

from .forms import ActivationRuleForm, ListVehiclesForm, VehicleForm


@staff_member_required(login_url="/admin/login/")
def dashboard(request):
    recent_events = list(DetectionEvent.objects.order_by("-received_at")[:8])
    vehicles_by_plate = Vehicle.objects.in_bulk(
        [event.plate for event in recent_events],
        field_name="plate",
    )
    recent_events = [
        {
            "received_at": event.received_at,
            "camera_id": event.camera_id,
            "plate": event.plate,
            "valid": event.valid,
            "confidence": event.confidence,
            "make": getattr(vehicles_by_plate.get(event.plate), "make", ""),
            "model": getattr(vehicles_by_plate.get(event.plate), "model", ""),
            "color": getattr(vehicles_by_plate.get(event.plate), "color", ""),
        }
        for event in recent_events
    ]
    context = {
        "vehicle_count": Vehicle.objects.count(),
        "list_count": ListVehicles.objects.count(),
        "rule_count": ActivationRule.objects.count(),
        "active_rule_count": ActivationRule.objects.filter(active=True).count(),
        "actuator_count": Actuator.objects.filter(active=True).count(),
        "recent_events": recent_events,
        "pending_count": OutboxItem.objects.filter(
            status=OutboxItem.Status.PENDING
        ).count(),
        "failed_count": OutboxItem.objects.filter(
            status=OutboxItem.Status.FAILED
        ).count(),
    }
    return render(request, "console/dashboard.html", context)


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
            "lists": ListVehicles.objects.prefetch_related("vehicles").order_by(
                "name"
            )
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
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar lista" if instance else "Nueva lista de vehículos",
            "back_url": "console:list-list",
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
def rule_list(request):
    rules = ActivationRule.objects.select_related(
        "vehicle_list",
        "actuator",
        "action",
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
