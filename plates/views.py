from rest_framework import viewsets

from .models import ListVehicles, Vehicle
from .serializers import ListVehiclesSerializer, VehicleSerializer


class VehicleViewSet(viewsets.ModelViewSet):
    queryset = Vehicle.objects.all()
    serializer_class = VehicleSerializer


class ListVehiclesViewSet(viewsets.ModelViewSet):
    queryset = ListVehicles.objects.prefetch_related("vehicles").all()
    serializer_class = ListVehiclesSerializer
