from django.db import models
from django.conf import settings
from content.models import Entry

class EditorialSettings(models.Model):
    id=models.PositiveSmallIntegerField(primary_key=True,default=1,editable=False)
    active=models.BooleanField(default=False)
    categories=models.JSONField(default=list)
    links=models.JSONField(default=list)
    version=models.PositiveIntegerField(default=1)
    updated_at=models.DateTimeField(auto_now=True)

class ArticleEditorial(models.Model):
    entry=models.OneToOneField(Entry,on_delete=models.CASCADE,primary_key=True,related_name="editorial")
    metadata=models.JSONField(default=dict)
    revision=models.PositiveIntegerField(default=1)
    approved_version=models.PositiveBigIntegerField(null=True,blank=True)
    approved_revision=models.PositiveIntegerField(null=True,blank=True)
    approved_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    scheduled_at=models.DateTimeField(null=True,blank=True,db_index=True)
    published_at=models.DateTimeField(null=True,blank=True)
    published_version=models.PositiveBigIntegerField(null=True,blank=True)
    published_metadata=models.JSONField(default=dict)
    machine_created=models.BooleanField(default=False)
    updated_at=models.DateTimeField(auto_now=True)

class EditorialAudit(models.Model):
    time=models.DateTimeField(auto_now_add=True)
    actor=models.CharField(max_length=100)
    action=models.CharField(max_length=50)
    target=models.CharField(max_length=64,blank=True)
    detail=models.JSONField(default=dict)
    class Meta:
        ordering=["-time"]
