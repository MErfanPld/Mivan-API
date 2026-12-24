from django.urls import path
from .views import SubmitInquiry, AdminInquiryList, AdminInquiryDetail

urlpatterns = [
    path("inquiries/", SubmitInquiry.as_view(), name="inquiry-submit"),
    path("admin/inquiries/", AdminInquiryList.as_view(), name="admin-inquiry-list"),
    path("admin/inquiries/<uuid:pk>/", AdminInquiryDetail.as_view(), name="admin-inquiry-detail"),
]
