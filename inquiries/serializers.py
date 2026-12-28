import unicodedata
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


class PublicTradeDetails(StrictSerializerMixin, serializers.Serializer):
    companyName = serializers.CharField(min_length=1, max_length=160)
    position = serializers.CharField(min_length=1, max_length=100)
    countryMarket = serializers.CharField(min_length=1, max_length=100)
    businessType = serializers.CharField(min_length=1, max_length=120)
    phoneNumber = serializers.CharField(min_length=3, max_length=40)
    estimatedOrderQuantity = serializers.CharField(min_length=1, max_length=100)
    productId = serializers.UUIDField()
    skuId = serializers.UUIDField()

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Expected an object.")
        if any(not isinstance(value, str) for value in data.values()):
            raise serializers.ValidationError("All fields must be strings.")
        return super().to_internal_value(data)

    def validate(self, attrs):
        from content.catalog import visible_catalog_ids
        from content.models import PublishedEntry

        for key in ("companyName", "position", "countryMarket", "businessType", "phoneNumber", "estimatedOrderQuantity"):
            attrs[key] = safe_text(attrs[key])
        phone = attrs["phoneNumber"]
        if sum(ch.isdecimal() for ch in phone) < 3 or any(
            not ch.isdecimal() and ch not in "+-(). /" for ch in phone
        ):
            raise serializers.ValidationError({"phoneNumber": ["Enter a valid telephone number."]})
        product_id, sku_id = (str(attrs[k]) for k in ("productId", "skuId"))
        records = {
            str(row.entry_id): row for row in PublishedEntry.objects.filter(
                is_live=True, entry_id__in=[product_id, sku_id],
                module__in=["CatalogProducts", "CatalogSKUs"],
            )
        }
        product, sku = records.get(product_id), records.get(sku_id)
        visible = visible_catalog_ids()
        if (not product or product.module != "CatalogProducts" or not sku or
            sku.module != "CatalogSKUs" or sku.fields.get("product") != product_id or
            not {product_id, sku_id} <= visible or
            product.fields.get("modules", {}).get("enquiry") == "hide" or
            sku.fields.get("modules", {}).get("enquiry") == "hide"):
            raise serializers.ValidationError({"skuId": ["Choose a currently available product and packaging."]})
        # The inquiry is a historical receipt, not a mutable or client supplied product reference.
        # Keep names in all four locales and the approved packaging / volume at time of collection.
        attrs.update(productId=product_id, skuId=sku_id,
            productName={lang: getattr(product, lang) for lang in Inquiry.Language.values},
            skuName={lang: getattr(sku, lang) for lang in Inquiry.Language.values},
            skuCode=sku.slug, packaging=sku.fields.get("packaging", {}),
            volume=sku.fields.get("volume"),
        )
        return attrs


class PublicInquirySerializer(StrictSerializerMixin, serializers.ModelSerializer):
    name = serializers.CharField(min_length=1, max_length=90)
    email = serializers.EmailField(max_length=254)
    topic = serializers.ChoiceField(choices=Inquiry.Topic.choices)
    language = serializers.ChoiceField(choices=Inquiry.Language.choices)
    message = serializers.CharField(min_length=5, max_length=2000)
    tradeDetails = PublicTradeDetails(source="trade_details", required=False)

    class Meta:
        model = Inquiry
        fields = ["name", "email", "topic", "language", "message", "tradeDetails"]

    def to_internal_value(self, data):
        if hasattr(data, "items"):
            for key, value in data.items():
                if key in {"name", "email", "topic", "language", "message", "notes", "status"} and not isinstance(value, str):
                    raise serializers.ValidationError({key: ["Expected a string."]})
        return super().to_internal_value(data)

    def validate(self, attrs):
        if "trade_details" in attrs and attrs.get("topic") != Inquiry.Topic.TRADE:
            raise serializers.ValidationError({"tradeDetails": ["Available for trade enquiries only."]})
        return attrs

    def validate_name(self, value):
        return safe_text(value)

    def validate_email(self, value):
        return safe_text(value)

    def validate_message(self, value):
        return safe_text(value, multiline=True)


class AdminInquirySerializer(PublicInquirySerializer):
    tradeDetails = serializers.JSONField(source="trade_details", read_only=True)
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
        return safe_text(value, multiline=True)

    def validate_assignee(self, value):
        if value is not None and not has_grant(value, "inquiries.manage"):
            raise serializers.ValidationError("Select an active inquiry manager.")
        return value

    def validate(self, attrs):
        if self.instance is not None and self.instance.trade_details and attrs.get("topic", self.instance.topic) != Inquiry.Topic.TRADE:
            raise serializers.ValidationError({"topic": ["Structured trade enquiries cannot change topic."]})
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
