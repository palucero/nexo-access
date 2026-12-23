from django.urls import path

from actuators.console_views import (
    action_delete,
    action_form,
    action_list,
    actuator_delete,
    actuator_form,
    actuator_list,
)
from users.views import _person_delete, _person_form, _person_list

from . import views


app_name = "console"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("console/parameters/", views.system_parameters, name="system-parameters"),
    path("console/persons/", _person_list, name="person-list"),
    path("console/persons/new/", _person_form, name="person-create"),
    path("console/persons/<uuid:pk>/edit/", _person_form, name="person-edit"),
    path("console/persons/<uuid:pk>/delete/", _person_delete, name="person-delete"),
    path(
        "console/recent-events/",
        views.dashboard_recent_events,
        name="recent-events",
    ),
    path(
        "console/recent-events/<int:event_id>/images/<str:kind>/",
        views.detection_image,
        name="detection-image",
    ),
    path(
        "console/recent-person-events/<uuid:event_id>/images/<str:kind>/",
        views.person_detection_image,
        name="person-detection-image",
    ),
    path("console/vehicles/", views.vehicle_list, name="vehicle-list"),
    path(
        "console/recent-events/<int:event_id>/rules/<int:rule_id>/execute/",
        views.execute_event_action,
        name="execute-event-action",
    ),
    path("console/cameras/", views.camera_list, name="camera-list"),
    path("console/cameras/new/", views.camera_form, name="camera-create"),
    path("console/cameras/<uuid:pk>/edit/", views.camera_form, name="camera-edit"),
    path("console/cameras/<uuid:pk>/delete/", views.camera_delete, name="camera-delete"),
    path("console/vehicles/new/", views.vehicle_form, name="vehicle-create"),
    path("console/vehicles/<int:pk>/edit/", views.vehicle_form, name="vehicle-edit"),
    path("console/vehicles/<int:pk>/delete/", views.vehicle_delete, name="vehicle-delete"),
    path("console/lists/", views.vehicle_list_collection, name="list-list"),
    path("console/lists/new/", views.vehicle_list_form, name="list-create"),
    path("console/lists/<int:pk>/edit/", views.vehicle_list_form, name="list-edit"),
    path("console/lists/<int:pk>/delete/", views.vehicle_list_delete, name="list-delete"),
    path("console/rules/", views.rule_list, name="rule-list"),
    path("console/rules/new/", views.rule_form, name="rule-create"),
    path("console/rules/<int:pk>/edit/", views.rule_form, name="rule-edit"),
    path("console/rules/<int:pk>/delete/", views.rule_delete, name="rule-delete"),
    path("console/actuators/", actuator_list, name="actuator-list"),
    path("console/actuators/new/", actuator_form, name="actuator-create"),
    path("console/actuators/<int:pk>/edit/", actuator_form, name="actuator-edit"),
    path("console/actuators/<int:pk>/delete/", actuator_delete, name="actuator-delete"),
    path("console/actions/", action_list, name="action-list"),
    path("console/actions/new/", action_form, name="action-create"),
    path("console/actions/<int:pk>/edit/", action_form, name="action-edit"),
    path("console/actions/<int:pk>/delete/", action_delete, name="action-delete"),
]
