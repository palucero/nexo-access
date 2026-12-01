from django.urls import path

from .views import DetectionEventView


urlpatterns = [
    path("detections/", DetectionEventView.as_view(), name="detection-event"),
]
