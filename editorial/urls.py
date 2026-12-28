from django.urls import path
from .views import News,Social,SocialAdmin,SettingsAdmin,ArticleAdmin,Approve,Schedule,Audit,Machine,MachineDetail
urlpatterns=[
path("editorial/news/",News.as_view()),path("editorial/social/",Social.as_view()),
path("admin/editorial/social/",SocialAdmin.as_view()),
path("admin/editorial/settings/",SettingsAdmin.as_view()),
path("admin/editorial/articles/<uuid:pk>/",ArticleAdmin.as_view()),
path("admin/editorial/articles/<uuid:pk>/approve/",Approve.as_view()),
path("admin/editorial/articles/<uuid:pk>/schedule/",Schedule.as_view()),
path("admin/editorial/audit/",Audit.as_view()),
path("editorial/machine/drafts/",Machine.as_view()),
path("editorial/machine/drafts/<uuid:pk>/",MachineDetail.as_view()),
]
