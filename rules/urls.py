from rest_framework.routers import DefaultRouter

from .views import ActivationRuleViewSet


router = DefaultRouter()
router.register("", ActivationRuleViewSet, basename="activation-rule")
urlpatterns = router.urls
