from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from .forms import ActuatorForm, TasmotaActionForm
from .models import Actuator, TasmotaAction


@staff_member_required(login_url="/admin/login/")
def actuator_list(request):
    actuators = Actuator.objects.prefetch_related("actions").order_by("name")
    return render(request, "console/actuators.html", {"actuators": actuators})


@staff_member_required(login_url="/admin/login/")
def actuator_form(request, pk=None):
    instance = get_object_or_404(Actuator, pk=pk) if pk is not None else None
    form = ActuatorForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Actuador guardado.")
        return redirect("console:actuator-list")
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar actuador" if instance else "Nuevo actuador",
            "back_url": "console:actuator-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def actuator_delete(request, pk):
    actuator = get_object_or_404(Actuator, pk=pk)
    if request.method == "POST":
        try:
            actuator.delete()
        except ProtectedError:
            messages.error(
                request,
                "No se puede eliminar este actuador porque está asociado a una regla.",
            )
        else:
            messages.success(request, "Actuador eliminado.")
        return redirect("console:actuator-list")

    action_count = actuator.actions.count()
    warning = ""
    if action_count:
        warning = (
            f"También se eliminarán sus {action_count} acciones. "
            "No se podrá completar si alguna está asociada a una regla."
        )
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar actuador",
            "object_label": actuator.name,
            "back_url": "console:actuator-list",
            "warning": warning,
        },
    )


@staff_member_required(login_url="/admin/login/")
def action_list(request):
    actions = TasmotaAction.objects.select_related("actuator").order_by(
        "name",
        "id",
    )
    return render(request, "console/actions.html", {"actions": actions})


@staff_member_required(login_url="/admin/login/")
def action_form(request, pk=None):
    instance = get_object_or_404(TasmotaAction, pk=pk) if pk is not None else None
    form = TasmotaActionForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Acción guardada.")
        return redirect("console:action-list")
    return render(
        request,
        "console/form.html",
        {
            "form": form,
            "title": "Editar acción" if instance else "Nueva acción",
            "back_url": "console:action-list",
        },
    )


@staff_member_required(login_url="/admin/login/")
def action_delete(request, pk):
    action = get_object_or_404(TasmotaAction, pk=pk)
    if request.method == "POST":
        try:
            action.delete()
        except ProtectedError:
            messages.error(
                request,
                "No se puede eliminar esta acción porque está asociada a una regla.",
            )
        else:
            messages.success(request, "Acción eliminada.")
        return redirect("console:action-list")
    return render(
        request,
        "console/confirm_delete.html",
        {
            "title": "Eliminar acción",
            "object_label": action.name,
            "back_url": "console:action-list",
        },
    )
