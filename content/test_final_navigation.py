from io import StringIO
from django.test import TestCase
from django.core.management import call_command
from django.core.management.base import CommandError
from content.models import Entry,PublishedEntry
from content.services import create_entry,publish_entry,update_entry
from content.management.commands.apply_mivan_final_navigation import OLD_BODY,OLD_CTA,NEW_BODY,NEW_CTA,MENUS

class FinalNavImportTests(TestCase):
    def create(self,module,fields,en='Name',ar='اسم'):
        return create_entry({'module':module,'en':en,'ar':ar,'fr':'Nom','ru':'Название','fields':fields,'asset':''})
    def pub(self,row): return publish_entry(row.pk,row.version)
    def fixture(self):
        for path in ('story','company-profile','business-partnerships','careers','contact'):
            self.pub(self.create('Pages',{'path':path,'sections':[]}))
        home=self.create('Pages',{'path':'','sections':[]})
        s1=self.pub(self.create('Sections',{'path':'','page':str(home.pk),'position':1,'blockType':'editorial','body':{'en':'Unchanged scene','ar':'نص ثابت'}}))
        s2=self.pub(self.create('Sections',{'path':'','page':str(home.pk),'position':2,'blockType':'editorial','body':OLD_BODY,'heading':{'en':'A World of Flavours','ar':'عالم من النكهات','fr':'Un monde de saveurs','ru':'Мир вкусов'},'cta':OLD_CTA}))
        home=self.pub(update_entry(home.pk,{'fields':{**home.fields,'sections':[str(s1.pk),str(s2.pk)]},'version':home.version}))
        return home,s1,s2
    def test_dry_run_apply_and_preserve_edit(self):
        home,s1,s2=self.fixture(); before=Entry.objects.count(); output=StringIO()
        call_command('apply_mivan_final_navigation',stdout=output); self.assertEqual(Entry.objects.count(),before); s2.refresh_from_db();self.assertEqual(s2.fields['body'],OLD_BODY)
        call_command('apply_mivan_final_navigation',apply=True,stdout=output);s2.refresh_from_db();self.assertEqual(s2.fields['body'],NEW_BODY);self.assertEqual(s2.fields['cta'],NEW_CTA);self.assertEqual(s2.fields['heading']['en'],'A World of Flavours');self.assertEqual(s1.version,Entry.objects.get(pk=s1.pk).version)
        self.assertEqual(Entry.objects.count(),before+4);self.assertEqual(PublishedEntry.objects.filter(module='Menus',is_live=True).count(),4)
        menu=Entry.objects.get(en=MENUS[0][0]); fields=menu.fields.copy();links=fields['links'];links[0]['enabled']=False;fields['links']=links;menu=self.pub(update_entry(menu.pk,{'version':menu.version,'fields':fields}));version=menu.version
        call_command('apply_mivan_final_navigation',apply=True,stdout=output);menu.refresh_from_db();self.assertEqual(menu.version,version);self.assertFalse(menu.fields['links'][0]['enabled']);self.assertIn('0 menus created; 0 scene updated; 0 published',output.getvalue())
    def test_guard_draft(self):
        _,_,s2=self.fixture();update_entry(s2.pk,{'en':'pending unsaved editor work','version':s2.version})
        with self.assertRaises(CommandError): call_command('apply_mivan_final_navigation',apply=True)
        self.assertEqual(Entry.objects.filter(module='Menus').count(),0)
    def test_owner_five_link_order(self):
        self.fixture()
        call_command('apply_mivan_final_navigation',apply=True)
        main=Entry.objects.get(en=MENUS[0][0]); old=main.version
        call_command('apply_mivan_menu_order');main.refresh_from_db();self.assertEqual(main.version,old)
        call_command('apply_mivan_menu_order',apply=True);main.refresh_from_db()
        self.assertEqual([x['path'] for x in main.fields['links']],['','products','news','story','contact'])
        self.assertEqual(main.fields['links'][2]['label']['en'],'Articles')
        about=Entry.objects.get(en=MENUS[1][0])
        self.assertEqual([x['path'] for x in about.fields['links']],['story','company-profile','business-partnerships','careers','manufacturing-technology','quality-certifications'])
        version=main.version
        call_command('apply_mivan_menu_order',apply=True);main.refresh_from_db();self.assertEqual(main.version,version)
