from django.urls import path

from .views import DetectionEventView, V2DetectionEventView


urlpatterns = [
    path("detections/", DetectionEventView.as_view(), name="detection-event"),
    path("v2/detections/", V2DetectionEventView.as_view(), name="detection-event-v2"),
]
