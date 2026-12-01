from rest_framework.routers import DefaultRouter

from .views import ActuatorViewSet


router = DefaultRouter()
router.register("", ActuatorViewSet, basename="actuator")
urlpatterns = router.urls
