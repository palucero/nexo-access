from secrets import compare_digest

from django.conf import settings
from rest_framework import permissions


class BearerIntegrationPermission(permissions.BasePermission):
    message = "invalid integration credentials"

    def has_permission(self, request, view):
        configured_token = settings.NEXO_INTEGRATION_BEARER_TOKEN
        if not configured_token:
            return False

        authorization = request.headers.get("Authorization", "")
        prefix = "Bearer "
        if not authorization.startswith(prefix):
            return False

        supplied_token = authorization[len(prefix):]
        if not supplied_token:
            return False

        return compare_digest(configured_token, supplied_token)


class ApiKeyPermission(permissions.BasePermission):
    message = "invalid integration credentials"

    def has_permission(self, request, view):
        configured_key = settings.API_KEY
        supplied_key = request.headers.get("apiKey", "")
        if not configured_key or not supplied_key:
            return False
        return compare_digest(configured_key.encode("utf-8"), supplied_key.encode("utf-8"))
