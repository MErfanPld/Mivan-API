"""Direct API authorization regression tests for the fixed Studio roles."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from accounts.models import Role
from accounts.permissions import can_access, effective_role, ROLE_ORDER
from content.models import Entry, PUBLIC_MODULES
from content.services import create_entry
from inquiries.models import Inquiry
from .tests import PASSWORD, ENTRY, AUTH

Account = get_user_model()

class FixedStudioRolesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.roles = {role.name: role for role in Role.objects.filter(is_builtin=True)}
        cls.admin = Account.objects.create_superuser("root-fixed@example.test", PASSWORD)
        cls.manager = Account.objects.create_user("manager-fixed@example.test", PASSWORD, roles=[cls.roles["Site Manager"]])
        cls.employee = Account.objects.create_user("employee-fixed@example.test", PASSWORD, roles=[cls.roles["Employee"]])
        cls.legacy = Role.objects.create(name="Legacy custom", name_ar="قديم", permissions=["accounts.manage", "catalog.restricted"])
        cls.legacy_user = Account.objects.create_user("legacy-fixed@example.test", PASSWORD, roles=[cls.legacy])
        cls.manager_peer = Account.objects.create_user("other-manager@example.test", PASSWORD, roles=[cls.roles["Site Manager"]])
        cls.page = create_entry({"module":"Pages","en":"Private draft","ar":"خاص","asset":"","fields":{"path":"fixed-role-page"}})
        cls.category = create_entry({"module":"Categories","en":"Category","ar":"فئة","asset":"","fields":{"slug":"fixed-role-category"}})
        cls.settings = create_entry({"module":"Settings","en":"Settings","ar":"إعدادات","asset":"","fields":{}})

    def setUp(self):
        cache.clear()

    def client_for(self,user):
        client=APIClient()
        client.force_authenticate(user)
        return client

    def test_effective_roles_and_scope_matrix(self):
        for actor in (self.admin,self.manager,self.employee,self.legacy_user):
            c=self.client_for(actor)
            payload=c.get(AUTH+"session/").json()
            self.assertEqual(payload["roles"],[effective_role(actor)] if effective_role(actor) else [])
            for module in PUBLIC_MODULES:
                with self.subTest(actor=actor.email,module=module):
                    self.assertEqual(c.get(ENTRY+"?module="+module).status_code,200 if can_access(actor,module) else 403)
            self.assertEqual(c.get("/api/v1/admin/analytics/pageviews/").status_code,200 if actor==self.admin else 403)
        self.assertEqual(effective_role(self.legacy_user),None)
        self.employee.roles.add(self.roles["Site Manager"])
        self.assertEqual(effective_role(self.employee),"Site Manager")

    def test_direct_detail_and_transition_authorized_by_entry_module(self):
        for actor in (self.manager,self.employee,self.legacy_user):
            c=self.client_for(actor)
            url=ENTRY+str(self.page.pk)+"/"
            for method,suffix,body in [("get","",None),("patch","",{"en":"forbidden"}),("delete","",None),("post","publish/",{"version":1}),("post","unpublish/",{"version":1})]:
                with self.subTest(actor=actor.email,method=method,suffix=suffix):
                    response=getattr(c,method)(url+suffix,body,format="json") if body else getattr(c,method)(url+suffix)
                    self.assertEqual(response.status_code,403,response.data)
            self.assertFalse(any(row["module"]=="Pages" for row in c.get(ENTRY).json()["results"]))
        employee=self.client_for(self.employee)
        url=ENTRY+str(self.category.pk)+"/"
        self.assertEqual(employee.get(url).status_code,200)
        result=employee.patch(url,{"en":"Changed category"},format="json")
        self.assertEqual(result.status_code,200,result.data)
        result=employee.post(url+"publish/",{"version":result.data["version"]},format="json")
        self.assertEqual(result.status_code,200,result.data)
        result=employee.post(url+"unpublish/",{"version":result.data["version"]},format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(employee.delete(url).status_code,204)

    def test_manager_no_privilege_escalation_and_password_is_write_only(self):
        c=self.client_for(self.manager)
        expected={str(self.employee.pk)}
        self.assertEqual({r["id"] for r in c.get(ENTRY+"?module=Users").json()["results"]},expected)
        self.assertEqual({r["en"] for r in c.get(ENTRY+"?module=Roles").json()["results"]},{"Employee"})
        for forbidden in (self.admin,self.manager,self.manager_peer,self.legacy_user):
            url=ENTRY+str(forbidden.pk)+"/"
            self.assertEqual(c.get(url).status_code,403)
            self.assertEqual(c.patch(url,{"fields":{"password":PASSWORD}},format="json").status_code,403)
            self.assertEqual(c.delete(url).status_code,403)
        user={"module":"Users","en":"New user","ar":"مستخدم","asset":"","fields":{"email":"new-fixed@example.test","roles":[str(self.roles["Employee"].pk)],"password":PASSWORD}}
        for role in ("Super Admin","Site Manager"):
            self.assertEqual(c.post(ENTRY,{**user,"fields":{**user["fields"],"roles":[str(self.roles[role].pk)]}},format="json").status_code,403)
        self.assertEqual(c.post(ENTRY,{**user,"fields":{**user["fields"],"password":"abc"}},format="json").status_code,400)
        result=c.post(ENTRY,user,format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertNotIn("password",result.json()["fields"])
        self.assertTrue(Account.objects.get(pk=result.data["id"]).check_password(PASSWORD))
        self.assertEqual(c.patch(ENTRY+result.data["id"]+"/",{"fields":{"roles":[str(self.roles["Super Admin"].pk)]}},format="json").status_code,403)
        self.assertEqual(c.delete(ENTRY+result.data["id"]+"/").status_code,204)

    def test_employee_inquiries_crud_notifications_and_other_denials(self):
        c=self.client_for(self.employee)
        endpoint="/api/v1/admin/inquiries/"
        payload={"name":"QA inquiry","email":"qa@example.test","topic":"contact","language":"en","message":"Testing only"}
        r=c.post(endpoint,payload,format="json")
        self.assertEqual(r.status_code,201,r.data)
        url=endpoint+r.data["id"]+"/"
        self.assertEqual(c.get(endpoint+"?status=new").json()["count"],1)
        self.assertEqual(c.get(url).status_code,200)
        self.assertEqual(c.patch(url,{"status":"closed"},format="json").status_code,200)
        self.assertEqual(c.get(endpoint+"?status=new").json()["count"],0)
        self.assertEqual(c.delete(url).status_code,204)
        self.assertEqual(c.get(ENTRY+"?module=Users").status_code,403)
        self.assertEqual(c.get(ENTRY+"?module=Media").status_code,403)
        self.assertEqual(c.get(ENTRY+"?module=Settings").status_code,403)
        self.assertEqual(c.post("/api/v1/admin/uploads/",{},format="multipart").status_code,403)
        self.assertEqual(c.get("/api/v1/catalog/restricted-documents/").status_code,403)

class FixedRoleMigrationTest(TestCase):
    def test_existing_ids_passwords_membership_and_custom_collisions_preserved(self):
        # Exercise the migration itself against isolated rows using its historical
        # field definitions; no external database is involved.
        import importlib
        from django.apps import apps
        from django.db import connection
        migration=importlib.import_module("accounts.migrations.0005_fixed_studio_roles")
        employee=Role.objects.get(name="Employee")
        employee.name="Viewer";employee.save()
        collision=Role.objects.create(name="Employee",name_ar="قديم",permissions=["content.read"])
        account=Account.objects.create_user("legacy-migration@example.test",PASSWORD,roles=[employee,collision])
        old_hash=account.password
        old_version=account.version
        class Editor:
            pass
        editor=Editor();editor.connection=connection
        migration.forwards(apps,editor)
        account.refresh_from_db();employee.refresh_from_db();collision.refresh_from_db()
        self.assertEqual(employee.name,"Employee")
        self.assertEqual(account.password,old_hash)
        self.assertEqual(account.version,old_version+1)
        self.assertEqual(set(account.roles.values_list("pk",flat=True)),{employee.pk,collision.pk})
        self.assertTrue(collision.name.startswith("Legacy Employee "))
        self.assertEqual(effective_role(account),"Employee")
