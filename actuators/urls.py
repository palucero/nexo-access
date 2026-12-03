from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import ActuatorViewSet, TasmotaActionViewSet


action_list = TasmotaActionViewSet.as_view({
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

urlpatterns = [
    path("actions/", action_list, name="actuator-action-list"),
    path("actions/<int:pk>/", action_detail, name="actuator-action-detail"),
] + router.urls
