from django.contrib import admin
from .models import Entry, PublishedEntry

class ReadOnlyContent(admin.ModelAdmin):
    def has_module_permission(self,request): return request.user.is_superuser
    def has_view_permission(self,request,obj=None): return request.user.is_superuser
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False
    def get_readonly_fields(self,request,obj=None): return tuple(f.name for f in self.model._meta.fields)

@admin.register(Entry)
class EntryAdmin(ReadOnlyContent):
    list_display=("module","en","status","version","updated_at")
    list_filter=("module","status")
    search_fields=("en","ar","fr","ru","slug","path")

@admin.register(PublishedEntry)
class PublishedEntryAdmin(ReadOnlyContent):
    list_display=("module","en","version","is_live","updated_at")
    list_filter=("module","is_live")
    search_fields=("en","ar","fr","ru","slug","path")
