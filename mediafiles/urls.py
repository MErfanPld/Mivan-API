from django.urls import path
from .views import UploadView, DownloadView

urlpatterns = [
    path("admin/uploads/", UploadView.as_view(), name="media-upload"),
    path("media/<uuid:pk>/", DownloadView.as_view(), name="media-download"),
]
