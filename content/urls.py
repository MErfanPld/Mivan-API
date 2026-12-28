from django.urls import path
from .views import PublicContent,AdminEntries,AdminEntryDetail,AdminPublish,AdminUnpublish,RestrictedCatalogDocuments

urlpatterns=[
    path("catalog/restricted-documents/",RestrictedCatalogDocuments.as_view(),name="restricted-catalog-documents"),
    path("content/",PublicContent.as_view(),name="public-content"),
    path("admin/entries/",AdminEntries.as_view(),name="admin-entries"),
    path("admin/entries/<uuid:pk>/",AdminEntryDetail.as_view(),name="admin-entry-detail"),
    path("admin/entries/<uuid:pk>/publish/",AdminPublish.as_view(),name="admin-publish"),
    path("admin/entries/<uuid:pk>/unpublish/",AdminUnpublish.as_view(),name="admin-unpublish"),
]
