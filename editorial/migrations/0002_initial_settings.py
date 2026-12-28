from django.db import migrations

def seed(apps,schema_editor):
    S=apps.get_model("editorial","EditorialSettings")
    categories=[
      ("company-news","Company News","أخبار الشركة","Actualités de l’entreprise","Новости компании"),
      ("product-innovations","Product Innovations","ابتكارات المنتجات","Innovations produits","Продуктовые инновации"),
      ("health-nutrition","Health & Nutrition","الصحة والتغذية","Santé et nutrition","Здоровье и питание"),
      ("beverage-trends","Beverage Trends","اتجاهات صناعة المشروبات","Tendances des boissons","Тренды напитков"),
      ("events-exhibitions","Events & Exhibitions","الفعاليات والمعارض","Événements et salons","Мероприятия и выставки"),
    ]
    S.objects.get_or_create(pk=1,defaults={"categories":[{"slug":s,"labels":dict(zip(("en","ar","fr","ru"),l)),"position":i+1,"active":True} for i,(s,*l) in enumerate(categories)], "links":[{"platform":p,"url":"","position":i+1,"active":False} for i,p in enumerate(("instagram","tiktok","snapchat","facebook","x"))]})

class Migration(migrations.Migration):
    dependencies=[("editorial","0001_initial")]
    operations=[migrations.RunPython(seed,migrations.RunPython.noop)]
