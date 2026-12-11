from rest_framework import viewsets

from .models import Actuator, TasmotaAction
from .serializers import (
    ActuatorSerializer,
    TasmotaActionCrudSerializer,
)


class ActuatorViewSet(viewsets.ModelViewSet):
    queryset = Actuator.objects.prefetch_related("actions").all()
    serializer_class = ActuatorSerializer

    def get_view_name(self):
        return "Actuadores"


class TasmotaActionViewSet(viewsets.ModelViewSet):
    queryset = TasmotaAction.objects.select_related("actuator").all()
    serializer_class = TasmotaActionCrudSerializer

    def get_view_name(self):
        return "Acciones"
