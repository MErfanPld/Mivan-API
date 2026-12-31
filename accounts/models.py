import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.crypto import salted_hmac

GRANTS = (
    "content.read",
    "content.write",
    "content.publish",
    "accounts.manage",
    "inquiries.manage",
    "media.upload",
    "catalog.restricted",
)
BUILTIN_ROLES = {
    "Super Admin": ("المدير العام", list(GRANTS)),
    "Site Manager": ("مدير الموقع", ["content.read", "content.write", "content.publish", "accounts.manage", "inquiries.manage", "media.upload"]),
    "Employee": ("موظف", ["content.read", "content.write", "content.publish", "inquiries.manage"]),
}


def normalize_email(email):
    return str(email or "").strip().casefold()


def validate_grants(value):
    if not isinstance(value, list) or any(
        not isinstance(grant, str) or grant not in GRANTS for grant in value
    ):
        raise ValidationError("Enter a list of supported permission codenames.")
    if len(set(value)) != len(value):
        raise ValidationError("Permission codenames must be unique.")


class Role(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    name_ar = models.CharField(max_length=100)
    name_fr = models.CharField(max_length=100, blank=True, default="")
    name_ru = models.CharField(max_length=100, blank=True, default="")
    permissions = models.JSONField(default=list, blank=True, validators=[validate_grants])
    is_builtin = models.BooleanField(default=False, editable=False)
    version = models.PositiveIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="accounts_role_name_ci_unique"),
        ]

    def clean(self):
        super().clean()
        self.name = (self.name or "").strip()
        self.name_ar = (self.name_ar or "").strip()
        self.name_fr = (self.name_fr or "").strip()
        self.name_ru = (self.name_ru or "").strip()
        if not self.name or not self.name_ar:
            raise ValidationError("English and Arabic role names are required.")
        validate_grants(self.permissions)

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.name_ar = (self.name_ar or "").strip()
        self.name_fr = (self.name_fr or "").strip()
        self.name_ru = (self.name_ru or "").strip()
        validate_grants(self.permissions)
        self.permissions = [grant for grant in GRANTS if grant in self.permissions]
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class AccountManager(BaseUserManager):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        return normalize_email(email)

    def get_by_natural_key(self, email):
        return self.get(email=normalize_email(email))

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        roles = extra_fields.pop("roles", None)
        with transaction.atomic(using=self._db):
            user = self.model(email=normalize_email(email), **extra_fields)
            if password is None:
                user.set_unusable_password()
            else:
                validate_password(password, user)
                user.set_password(password)
            user.full_clean(exclude=["roles", "groups", "user_permissions"])
            user.save(using=self._db)
            if roles is None:
                role_name = "Super Admin" if user.is_superuser else "Employee"
                role = Role.objects.using(self._db).filter(name=role_name).first()
                if role:
                    user.roles.add(role)
            else:
                user.roles.set(roles)
            return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        if not extra_fields["is_staff"] or not extra_fields["is_superuser"] or not extra_fields["is_active"]:
            raise ValueError("A superuser must be active staff with is_superuser=True.")
        if not password:
            raise ValueError("A superuser requires a usable password.")
        return self._create_user(email, password, **extra_fields)


class Account(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254, unique=True)
    name_en = models.CharField(max_length=160, blank=True)
    name_ar = models.CharField(max_length=160, blank=True)
    name_fr = models.CharField(max_length=160, blank=True, default="")
    name_ru = models.CharField(max_length=160, blank=True, default="")
    roles = models.ManyToManyField(Role, related_name="accounts", blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = AccountManager()

    class Meta:
        ordering = ["email"]
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_email_ci_unique"),
        ]

    def clean(self):
        super().clean()
        self.email = normalize_email(self.email)
        self.name_en = (self.name_en or "").strip()
        self.name_ar = (self.name_ar or "").strip()
        self.name_fr = (self.name_fr or "").strip()
        self.name_ru = (self.name_ru or "").strip()

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        self.name_en = (self.name_en or "").strip()
        self.name_ar = (self.name_ar or "").strip()
        self.name_fr = (self.name_fr or "").strip()
        self.name_ru = (self.name_ru or "").strip()
        return super().save(*args, **kwargs)

    def _get_session_auth_hash(self, secret=None):
        # Account revisions make old sessions unusable after an account
        # identity, status or grant mutation. Password changes also revoke
        # sessions through the encoded password component.
        return salted_hmac(
            "accounts.Account.session-auth",
            f"{self.password}:{self.version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    def get_full_name(self):
        return self.name_en or self.name_ar or self.email

    def get_short_name(self):
        return self.name_en or self.email

    def __str__(self):
        return self.email


class SecurityState(models.Model):
    # Every supported role or account administration mutation acquires the
    # same row lock before computing the final active-admin invariant.
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)

    class Meta:
        verbose_name = "account security state"
