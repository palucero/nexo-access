from django.urls import path
from rest_framework.routers import DefaultRouter

from . import console_views
from .views import ActuatorViewSet, TasmotaActionViewSet


actuator_api_list = ActuatorViewSet.as_view({
    "get": "list",
    "post": "create",
})
action_api_list = TasmotaActionViewSet.as_view({
    "get": "list",
    "post": "create",
})
action_detail = TasmotaActionViewSet.as_view({
    "get": "retrieve",
    "put": "update",
    "patch": "partial_update",
    "delete": "destroy",
})

router = DefaultRouter()
router.register("", ActuatorViewSet, basename="actuator")


def _requests_html(request):
    accepted_types = (
        media_type.partition(";")[0].strip().lower()
        for media_type in request.headers.get("Accept", "").split(",")
    )
    return "text/html" in accepted_types


def actuator_list(request):
    if request.method == "GET" and _requests_html(request):
        return console_views.actuator_list(request)
    return actuator_api_list(request)


def action_list(request):
    if request.method == "GET" and _requests_html(request):
        return console_views.action_list(request)
    return action_api_list(request)


urlpatterns = [
    path("actions/", action_list, name="actuator-action-list"),
    path("actions/<int:pk>/", action_detail, name="actuator-action-detail"),
    path("", actuator_list, name="actuator-browser-list"),
] + router.urls
