from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from .models import GRANTS, Role
from .permissions import has_grant
from .services import SecurityConflict, security_transaction

Account = get_user_model()
PASSWORD = "Mivan!Pilot-Long-2026"
ENTRY = "/api/v1/admin/entries/"
AUTH = "/api/v1/auth/"


@override_settings(
    ROOT_URLCONF="config.urls",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class AccountSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Account.objects.create_superuser("root@example.test", PASSWORD)
        cls.editor_role = Role.objects.get(name="Site Manager")
        cls.viewer_role = Role.objects.get(name="Employee")
        cls.admin_role = Role.objects.get(name="Super Admin")
        cls.editor = Account.objects.create_user("editor@example.test", PASSWORD, roles=[cls.editor_role])
        cls.viewer = Account.objects.create_user("viewer@example.test", PASSWORD, roles=[cls.viewer_role])

    def setUp(self):
        cache.clear()
        self.client = APIClient(enforce_csrf_checks=True)

    def csrf(self):
        response = self.client.get(AUTH + "csrf/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", self.client.cookies)
        return response.json()["token"]

    def login(self, email=None, password=PASSWORD):
        token = self.csrf()
        response = self.client.post(
            AUTH + "login/",
            {"email": email or self.admin.email, "password": password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotEqual(token, self.client.cookies["csrftoken"].value)
        return response

    def unsafe(self, method, path, body=None, client=None):
        client = client or self.client
        token = client.cookies["csrftoken"].value
        return getattr(client, method)(
            path, body or {}, format="json", HTTP_X_CSRFTOKEN=token
        )

    def user_input(self, **fields):
        return {
            "module": "Users",
            "en": "Example user",
            "ar": "مستخدم",
            "asset": "",
            "fields": fields,
        }

    def role_input(self, name="Custom", permissions=None):
        return {
            "module": "Roles",
            "en": name,
            "ar": "دور",
            "asset": "",
            "fields": {"name": name, "permissions": permissions or []},
        }

    def test_seed_roles_explicit_grants(self):
        self.assertEqual(set(self.admin_role.permissions), set(GRANTS))
        self.assertTrue(has_grant(self.editor, "content.write"))
        self.assertTrue(has_grant(self.editor, "content.publish"))
        self.assertTrue(has_grant(self.editor, "media.upload"))
        self.assertTrue(has_grant(self.viewer, "content.read"))
        self.assertTrue(has_grant(self.viewer, "content.write"))
        self.assertFalse(has_grant(None, "accounts.manage"))

    def test_email_and_password_creation(self):
        account = Account.objects.create_user("  UPPER@EXAMPLE.TEST ", PASSWORD)
        self.assertEqual(account.email, "upper@example.test")
        self.assertNotEqual(account.password, PASSWORD)
        self.assertTrue(account.check_password(PASSWORD))
        with self.assertRaises(DjangoValidationError):
            Account.objects.create_user("UPPER@example.test", PASSWORD)
        with self.assertRaises(DjangoValidationError):
            Account.objects.create_user("weak@example.test", "abc")

    def test_anonymous_login_csrf_required(self):
        response = self.client.post(
            AUTH + "login/", {"email": self.admin.email, "password": PASSWORD}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("sessionid", self.client.cookies)

    def test_session_requires_authentication(self):
        self.assertEqual(self.client.get(AUTH + "session/").status_code, 401)

    def test_anonymous_logout_csrf_also_required(self):
        self.assertEqual(self.client.post(AUTH + "logout/").status_code, 403)
        self.csrf()
        self.assertEqual(self.unsafe("post", AUTH + "logout/").status_code, 401)

    def test_login_csrf_rotation_session_logout(self):
        old_token = self.csrf()
        response = self.client.post(
            AUTH + "login/",
            {"email": self.admin.email.upper(), "password": PASSWORD},
            format="json", HTTP_X_CSRFTOKEN=old_token,
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(set(response.data), {"id", "email", "roles", "permissions", "access"})
        self.assertEqual(set(response.data["permissions"]), set(GRANTS))
        self.assertIn("Super Admin", response.data["roles"])
        self.assertEqual(self.client.get(AUTH + "session/").json(), response.json())
        self.assertEqual(
            self.client.post(AUTH + "logout/", HTTP_X_CSRFTOKEN=old_token).status_code, 403,
        )
        self.assertEqual(self.unsafe("post", AUTH + "logout/").status_code, 204)
        self.assertEqual(self.client.get(AUTH + "session/").status_code, 401)

    def test_generic_bad_login_and_throttle(self):
        token = self.csrf()
        for i in range(10):
            response = self.client.post(
                AUTH + "login/", {"email": "absent@example.test", "password": "no"},
                format="json", HTTP_X_CSRFTOKEN=token,
            )
            self.assertEqual(response.status_code, 403, response.data)
            self.assertEqual(str(response.data["detail"]), "Invalid email or password.")
        response = self.client.post(
            AUTH + "login/", {"email": self.admin.email, "password": PASSWORD},
            format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 429)

    def test_account_modules_not_accessible_to_editor(self):
        self.login(self.editor.email)
        self.assertEqual(self.client.get(ENTRY + "?module=Users").status_code, 200)
        self.assertEqual(self.client.get(ENTRY + "?module=Users").json()["count"], 1)
        self.assertEqual(self.client.get(ENTRY + str(self.admin_role.pk) + "/").status_code, 403)

    def test_user_roundtrip_no_password_and_draft_filter(self):
        self.login()
        response = self.unsafe("post", ENTRY, self.user_input(email="new@example.test", roles=[str(self.viewer_role.pk)]))
        self.assertEqual(response.status_code, 201, response.data)
        data = response.json()
        self.assertEqual(set(data["fields"]), {"email", "roles", "active"})
        self.assertFalse(Account.objects.get(pk=data["id"]).has_usable_password())
        url = ENTRY + data["id"] + "/"
        response = self.unsafe("patch", url, {"en": "Renamed", "version": data["version"]})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json()["en"], "Renamed")
        self.assertEqual(self.unsafe("patch", url, {"en": "Stale", "version": data["version"]}).status_code, 409)
        self.assertEqual(self.client.get(ENTRY + "?module=Users&search=Renamed").json()["count"], 1)
        self.assertEqual(self.client.get(ENTRY + "?module=Roles&status=draft").json()["count"], 0)
        self.assertEqual(self.client.get(ENTRY + "?module=Roles&ordering=wrong").status_code, 400)
        self.assertEqual(self.client.get(ENTRY + "?module=Roles&page_size=101").status_code, 400)
        self.assertEqual(self.unsafe("delete", url).status_code, 204)

    def test_reject_password_status_and_unknown_grants(self):
        self.login()
        response = self.unsafe(
            "post", ENTRY, self.user_input(email="new@example.test", roles=[str(self.viewer_role.pk)], password=PASSWORD),
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Account.objects.get(email="new@example.test").check_password(PASSWORD))
        self.assertNotIn(PASSWORD, str(response.data))
        self.assertEqual(self.unsafe("post", ENTRY, self.role_input(permissions=["made.up"])).status_code, 403)
        self.assertEqual(
            self.unsafe("patch", ENTRY + str(self.viewer.pk) + "/", {"status": "published"}).status_code, 400
        )

    def test_self_removal_self_change_and_builtin_role_prohibited(self):
        self.login()
        own = ENTRY + str(self.admin.pk) + "/"
        self.assertEqual(self.unsafe("delete", own).status_code, 403)
        self.assertEqual(self.unsafe("patch", own, {"fields": {"active": False}}).status_code, 403)
        self.assertEqual(self.unsafe("patch", own, {"fields": {"roles": [str(self.viewer_role.pk)]}}).status_code, 403)
        role = ENTRY + str(self.admin_role.pk) + "/"
        self.assertEqual(self.unsafe("delete", role).status_code, 403)
        self.assertEqual(self.unsafe("patch", role, {"fields": {"permissions": []}}).status_code, 403)

    def test_grant_manager_cannot_assign_unheld_or_modify_own_role(self):
        delegated = Role.objects.create(name="Delegated", name_ar="مفوض", permissions=["content.read", "accounts.manage"])
        actor = Account.objects.create_user("delegated@example.test", PASSWORD, roles=[delegated])
        self.login(actor.email)
        self.assertEqual(
            self.unsafe("post", ENTRY, self.user_input(email="new@example.test", roles=[str(self.admin_role.pk)])).status_code,
            403,
        )
        self.assertEqual(self.unsafe("post", ENTRY, self.role_input(permissions=["content.publish"])).status_code, 403)
        self.assertEqual(
            self.unsafe("patch", ENTRY + str(delegated.pk) + "/", {"fields": {"permissions": ["accounts.manage"]}}).status_code, 403,
        )
        self.assertEqual(
            self.unsafe("patch", ENTRY + str(self.admin.pk) + "/", {"en": "Name changed"}).status_code, 403,
        )

    def test_final_admin_guard_rolls_back_even_when_unusable_admin_profile_exists(self):
        dormant = Account.objects.create_user("dormant@example.test", None, roles=[self.admin_role])
        self.assertFalse(dormant.has_usable_password())
        with self.assertRaises(SecurityConflict):
            with security_transaction():
                Account.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_custom_role_referenced_cannot_delete_and_new_grants_revoke_session(self):
        role = Role.objects.create(name="Custom", name_ar="دور", permissions=["content.read"])
        viewer = Account.objects.create_user("custom@example.test", PASSWORD, roles=[role])
        self.login(viewer.email)
        other = APIClient(enforce_csrf_checks=True)
        other_token = other.get(AUTH + "csrf/").json()["token"]
        self.assertEqual(other.post(AUTH + "login/", {"email": self.admin.email, "password": PASSWORD}, format="json", HTTP_X_CSRFTOKEN=other_token).status_code, 200)
        url = ENTRY + str(role.pk) + "/"
        self.assertEqual(self.unsafe("delete", url, client=other).status_code, 403)
        response = self.unsafe("patch", url, {"fields": {"permissions": ["content.read", "content.write"]}}, client=other)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(AUTH + "session/").status_code, 200)
        viewer.refresh_from_db()
        self.assertFalse(has_grant(viewer, "content.write"))

    def test_native_admin_password_setup_and_permissions(self):
        # Ordinary Studio Admin is not a native Django superuser/staff member.
        account = Account.objects.create_user("studio@example.test", PASSWORD, roles=[self.admin_role])
        self.client.force_login(account)
        self.assertEqual(self.client.get("/admin/accounts/account/").status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/accounts/account/").status_code, 200)
        form = self.client.get("/admin/accounts/account/add/")
        self.assertEqual(form.status_code, 200)
        self.assertNotContains(form, 'name="is_superuser"')
        self.assertNotContains(form, 'name="is_staff"')
        # Native superuser provisions a password in the Django admin flow.
        new = Account.objects.create_user("bootstrap@example.test", None)
        response = self.client.get(f"/admin/accounts/account/{new.pk}/password/")
        self.assertEqual(response.status_code, 200)
        token = self.client.cookies["csrftoken"].value
        response = self.client.post(
            f"/admin/accounts/account/{new.pk}/password/",
            {"password1": PASSWORD, "password2": PASSWORD, "csrfmiddlewaretoken": token},
        )
        self.assertEqual(response.status_code, 302, response.content[:500])
        new.refresh_from_db()
        self.assertTrue(new.check_password(PASSWORD))
