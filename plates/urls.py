from rest_framework.routers import DefaultRouter

from .views import PlateViewSet


router = DefaultRouter()
router.register("", PlateViewSet, basename="plate")
urlpatterns = router.urls
