from django.urls import path

from . import views

app_name = "power"

urlpatterns = [
    path("snapshot/", views.snapshot, name="snapshot"),
    path("today/", views.today, name="today"),
    path("history/", views.history, name="history"),
    path("summary/", views.summary, name="summary"),
]