from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView
from accounts.permissions import can_access
from accounts.authentication import ExplicitCSRFAuthentication, SessionAuthentication401
from .models import Inquiry, InquiryNotice
from .serializers import PublicInquirySerializer, AdminInquirySerializer


from .throttle import InquiryThrottle


class InquiryManager(BasePermission):
    def has_permission(self, request, view):
        return can_access(request.user, "Inquiries", {"POST":"create","PATCH":"update","DELETE":"delete"}.get(request.method,"read"))


class NoStoreView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["Pragma"] = "no-cache"
        return response


class SubmitInquiry(NoStoreView):
    permission_classes = [AllowAny]
    authentication_classes = [ExplicitCSRFAuthentication]
    throttle_classes = [InquiryThrottle, AnonRateThrottle, UserRateThrottle]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request):
        serializer = PublicInquirySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inquiry = serializer.save()
        # A committed receipt is never rolled back just because mail is unavailable.
        # The outbox contains only the receipt FK, not a second copy of personal data.
        recipient_setting = "MIVAN_TRADE_INQUIRY_RECIPIENTS" if inquiry.trade_details else "MIVAN_INQUIRY_RECIPIENTS"
        if getattr(settings, recipient_setting, None):
            InquiryNotice.objects.create(inquiry=inquiry)
        return Response({"id": str(inquiry.pk)}, status=status.HTTP_201_CREATED)


def positive_int(params, name, default, maximum=None):
    value = params.get(name, str(default))
    try:
        # Reject signs, decimals, and arbitrarily long digit strings.
        if not value.isascii() or not value.isdigit() or len(value) > 10:
            raise ValueError
        number = int(value)
        if number < 1 or (maximum and number > maximum):
            raise ValueError
    except (ValueError, TypeError):
        raise ValidationError({name: ["Invalid pagination value."]})
    return number


class AdminInquiryList(NoStoreView):
    permission_classes = [InquiryManager]
    authentication_classes = [SessionAuthentication401]
    http_method_names = ["get", "post", "head", "options"]

    def get(self, request):
        params = request.query_params
        page = positive_int(params, "page", 1, 1000000000)
        size = positive_int(params, "page_size", 8, 100)
        ordering = params.get("ordering", "-createdAt")
        allowed_order = {"name": "name", "-createdAt": "-created_at"}
        if ordering not in allowed_order:
            raise ValidationError({"ordering": ["Unsupported ordering."]})
        query = Inquiry.objects.all()
        for field, choices in [("status", Inquiry.Status.values), ("topic", Inquiry.Topic.values), ("language", Inquiry.Language.values)]:
            if field in params:
                value = params[field]
                if value not in choices:
                    raise ValidationError({field: ["Unsupported filter."]})
                query = query.filter(**{field: value})
        if "search" in params:
            term = params["search"].strip()
            if not term or len(term) > 200 or "\x00" in term:
                raise ValidationError({"search": ["Enter a valid search term."]})
            query = query.filter(Q(name__icontains=term) | Q(email__icontains=term) | Q(message__icontains=term)
                                 | Q(trade_details__companyName__icontains=term)
                                 | Q(trade_details__skuCode__icontains=term))
        total = query.count()
        offset = (page - 1) * size
        records = query.order_by(allowed_order[ordering], "id")[offset:offset+size]
        return Response({"count": total, "results": AdminInquirySerializer(records, many=True).data})

    @transaction.atomic
    def post(self, request):
        serializer = AdminInquirySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(AdminInquirySerializer(serializer.save()).data, status=status.HTTP_201_CREATED)


class AdminInquiryDetail(NoStoreView):
    permission_classes = [InquiryManager]
    authentication_classes = [SessionAuthentication401]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get(self, request, pk):
        return Response(AdminInquirySerializer(get_object_or_404(Inquiry, pk=pk)).data)

    @transaction.atomic
    def patch(self, request, pk):
        row = get_object_or_404(Inquiry.objects.select_for_update(), pk=pk)
        serializer = AdminInquirySerializer(row, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(AdminInquirySerializer(serializer.save()).data)

    @transaction.atomic
    def delete(self, request, pk):
        get_object_or_404(Inquiry.objects.select_for_update(), pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
