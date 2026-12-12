from django.urls import path

from routing.views import HealthView, RoutePlanView

urlpatterns = [
    path("route/", RoutePlanView.as_view(), name="route-plan"),
    path("health/", HealthView.as_view(), name="health"),
]
