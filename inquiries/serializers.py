import unicodedata
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework import serializers
from accounts.permissions import has_grant
from .models import Inquiry


class StrictSerializerMixin:
    def to_internal_value(self, data):
        if hasattr(data, "keys"):
            extras = sorted(set(data.keys()) - set(self.fields.keys()))
            read_only = sorted(k for k in data.keys() if k in self.fields and self.fields[k].read_only)
            if extras or read_only:
                raise serializers.ValidationError(
                    {key: ["This field is not writable."] for key in extras + read_only}
                )
        return super().to_internal_value(data)


def safe_text(value, *, multiline=False):
    for char in value:
        if unicodedata.category(char) == "Cc" and not (multiline and char in "\r\n\t"):
            raise serializers.ValidationError("Invalid control character.")
        if not multiline and char in "\u2028\u2029":
            raise serializers.ValidationError("Use a single line.")
    return value


class PublicInquirySerializer(StrictSerializerMixin, serializers.ModelSerializer):
    name = serializers.CharField(min_length=1, max_length=90)
    email = serializers.EmailField(max_length=254)
    topic = serializers.ChoiceField(choices=Inquiry.Topic.choices)
    language = serializers.ChoiceField(choices=Inquiry.Language.choices)
    message = serializers.CharField(min_length=5, max_length=2000)

    class Meta:
        model = Inquiry
        fields = ["name", "email", "topic", "language", "message"]

    def to_internal_value(self, data):
        if hasattr(data, "items"):
            for key, value in data.items():
                if key in {"name", "email", "topic", "language", "message", "notes", "status"} and not isinstance(value, str):
                    raise serializers.ValidationError({key: ["Expected a string."]})
        return super().to_internal_value(data)

    def validate_name(self, value):
        if getattr(settings,"QA_MODE",False) and value not in {"MIVAN QA","اختبار ميوان"}:
            raise serializers.ValidationError("Synthetic QA only: use MIVAN QA or اختبار ميوان.")
        return safe_text(value)

    def validate_email(self, value):
        if getattr(settings,"QA_MODE",False):
            if value.casefold()!="qa@example.test":
                raise serializers.ValidationError("Synthetic QA only: use qa@example.test.")
            value="qa@example.test"
        return safe_text(value)

    def validate_message(self, value):
        if getattr(settings,"QA_MODE",False) and value not in {"QA test inquiry","استفسار تجريبي"}:
            raise serializers.ValidationError("Synthetic QA only: use QA test inquiry or استفسار تجريبي.")
        return safe_text(value, multiline=True)


class AdminInquirySerializer(PublicInquirySerializer):
    id = serializers.UUIDField(read_only=True)
    status = serializers.ChoiceField(choices=Inquiry.Status.choices, required=False)
    notes = serializers.CharField(max_length=5000, allow_blank=True, required=False)
    assignee = serializers.PrimaryKeyRelatedField(
        queryset=get_user_model().objects.filter(is_active=True), allow_null=True,
        pk_field=serializers.UUIDField(), required=False,
    )
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta(PublicInquirySerializer.Meta):
        fields = PublicInquirySerializer.Meta.fields + [
            "id", "status", "notes", "assignee", "createdAt", "updatedAt",
        ]

    def validate_notes(self, value):
        if getattr(settings,"QA_MODE",False) and value not in {"","QA note","ملاحظة تجريبية"}:
            raise serializers.ValidationError("Synthetic QA only: use QA note or ملاحظة تجريبية.")
        return safe_text(value, multiline=True)

    def validate_assignee(self, value):
        if value is not None and not has_grant(value, "inquiries.manage"):
            raise serializers.ValidationError("Select an active inquiry manager.")
        return value

    def validate(self, attrs):
        if self.instance is not None and not attrs:
            raise serializers.ValidationError("Supply at least one editable field.")
        if "assignee" in attrs and "status" not in attrs:
            current_status = getattr(self.instance, "status", Inquiry.Status.NEW)
            if current_status != Inquiry.Status.CLOSED:
                attrs["status"] = Inquiry.Status.ASSIGNED if attrs["assignee"] else Inquiry.Status.NEW
        status = attrs.get("status", getattr(self.instance, "status", Inquiry.Status.NEW))
        assignee = attrs.get("assignee", getattr(self.instance, "assignee", None))
        if status == Inquiry.Status.ASSIGNED and (
            assignee is None or not has_grant(assignee, "inquiries.manage")
        ):
            raise serializers.ValidationError({"assignee": ["Select an active inquiry manager before assigning."]})
        if status == Inquiry.Status.NEW and assignee is not None:
            raise serializers.ValidationError({"status": ["Clear the assignee or choose assigned status."]})
        return attrs
