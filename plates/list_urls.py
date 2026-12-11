from rest_framework.routers import DefaultRouter

from .views import ListVehiclesViewSet


router = DefaultRouter()
router.register("", ListVehiclesViewSet, basename="list-vehicles")
urlpatterns = router.urls
