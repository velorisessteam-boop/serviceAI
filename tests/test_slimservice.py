import tempfile
import unittest
from pathlib import Path
from autoservice.slimservice import load_demo, SlimServiceFlow, draft_post
from autoservice.db import Database, UserError
from autoservice.agent import Agent
from autoservice.web import LocalUI

class SlimServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=load_demo(Path(self.tmp.name)/'demo.db')
        self.db=Database(self.s);self.flow=SlimServiceFlow(self.db,Agent(self.db));self.uid='demo:test'
    def tearDown(self): self.tmp.cleanup()
    def test_request_end_to_end(self):
        u=self.uid; f=self.flow
        self.assertIn('СТО «SlimService»',f.action(u,'menu').text)
        q=f.message(u,'Сколько стоит замена тормозных колодок?')
        self.assertIn('1 200 ₽',q.text)
        self.assertIn('вымышленные',f.message(u,'Да').text)
        f.action(u,'consent')
        for value in ('Kia Rio, 2017','Передние колодки','Завтра после 14','Тест','+79000000000'):
            confirm=f.message(u,value)
        self.assertEqual(self.db.stats()['total'],0)
        result=f.action(u,confirm.buttons[0][1]);self.assertIn('старшего менеджера',result.text)
        f.action(u,confirm.buttons[0][1])
        rows=self.db.requests();self.assertEqual(len(rows),1);r=rows[0]
        self.assertEqual(r['status'],'pending');self.assertIsNone(r['start']);self.assertEqual(r['price'],1200)
        self.assertIn('Завтра после 14',r['preferred'])
        self.assertEqual(self.db.due(),[])
        self.db.change(r['id'],'accepted')
        self.assertEqual(self.db.requests()[0]['status'],'accepted')
    def test_price_persist(self):
        item=next(x for x in self.db.services() if x['name']=='Замена тормозных колодок')
        self.db.update_demo_price(item['id'],1700)
        db=Database(self.s)
        self.assertEqual(db.service(item['id'])['price'],1700)
        self.assertIn('1 700 ₽',SlimServiceFlow(db,Agent(db)).message(self.uid,'колодки').text)
        with self.assertRaises(UserError): db.update_demo_price(item['id'],-1)
    def test_safety_and_disclosure(self):
        self.assertIn('не продолжайте',self.flow.message(self.uid,'перегрев двигателя').text)
        self.assertIn('автоматизированный',self.flow.message(self.uid,'Вы бот?').text)
    def test_ui(self):
        ui=LocalUI(self.db,self.flow,True)
        self.assertIn('СТО «SlimService»',ui.client());self.assertIn('/price',ui.catalog())
        self.assertIn('Старший менеджер',ui.admin());self.assertIn('&lt;script&gt;',ui.content('<script>',draft_post('<script>')))
        self.assertIn('Check Engine',draft_post('Диагностика двигателя'))
        self.assertIn('тормозную систему',draft_post('Замена колодок'))

if __name__=='__main__': unittest.main()
