import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from autoservice.config import load_settings
from autoservice.db import Database,UserError,clean_phone
from autoservice.agent import Agent
from autoservice.flow import Flow
from autoservice.web import LocalUI
from autoservice.telegram import TelegramApp

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.s=load_settings(demo=True,db_path=Path(self.temp.name)/"test.db")
        self.db=Database(self.s);self.agent=Agent(self.db);self.flow=Flow(self.db,self.agent)
        self.svc=self.db.services()[0]
        self.day=next((self.s.now().date()+timedelta(days=i)).isoformat() for i in range(1,8) if self.db.slots(self.svc["id"],(self.s.now().date()+timedelta(days=i)).isoformat()))
        self.slot=self.db.slots(self.svc["id"],self.day)[0]
    def tearDown(self): self.temp.cleanup()
    def draft(self,uid,slot=None):
        self.db.consent(uid)
        return self.db.save_session(uid,"confirm",{"service_id":self.svc["id"],"price":self.svc["price"],"minutes":self.svc["minutes"],"name":"Тест","phone":"+79000000000","car":"Тест авто","issue":"Тест","preferred":slot or "Позвонить","slot":slot})
    def test_seed(self):
        self.assertEqual(len(self.db.services()),7)
        self.assertEqual(len(Database(self.s).services()),7)
    def test_customer_full_flow(self):
        u="demo:a"; sid=self.svc["id"]
        self.assertIn("ознаком",self.flow.action(u,f"svc:{sid}").text.lower())
        self.flow.action(u,"consent")
        self.flow.action(u,"date:"+self.day)
        self.flow.action(u,"slot:"+self.slot)
        self.flow.message(u,"Иван")
        self.assertIn("телефон",self.flow.message(u,"ошибка").text.lower())
        self.flow.message(u,"+79000000000")
        self.flow.message(u,"Тестовая машина")
        rep=self.flow.message(u,"Проверить")
        self.assertEqual(self.db.stats()["total"],0)
        confirm=rep.buttons[0][1]
        r=self.flow.action(u,confirm)
        self.assertIn("подтверждена",r.text)
        self.flow.action(u,confirm)
        self.assertEqual(self.db.stats()["total"],1)
        self.assertIn("№1",self.flow.action(u,"mine").text)
        self.flow.action(u,"cancelok:1")
        self.assertEqual(self.db.stats()["cancelled"],1)
    def test_capacity_concurrent(self):
        users=[f"demo:{i}" for i in range(5)]
        tokens=[self.draft(u,self.slot) for u in users]
        def create(x):
            try: return self.db.create(*x)[0]
            except UserError:return None
        with ThreadPoolExecutor(max_workers=5) as pool:
            successes=[r for r in pool.map(create,zip(users,tokens)) if r]
        self.assertEqual(len(successes),3)
        self.assertEqual(len({r["mechanic"] for r in successes}),3)
        self.assertNotIn(self.slot,self.db.slots(self.svc["id"],self.day))
        self.db.change(successes[0]["id"],"cancelled")
        self.assertIn(self.slot,self.db.slots(self.svc["id"],self.day))
    def test_overlapping_duration(self):
        for u in ("demo:a","demo:b","demo:c"):self.db.create(u,self.draft(u,self.slot))
        second=(__import__("datetime").datetime.fromisoformat(self.slot)+timedelta(minutes=30)).isoformat(timespec="minutes")
        self.assertNotIn(second,self.db.slots(self.svc["id"],self.day))
    def test_access_scope_and_status(self):
        u="demo:a";r,_=self.db.create(u,self.draft(u))
        with self.assertRaises(UserError):self.db.change(r["id"],"cancelled","demo:b")
        with self.assertRaises(UserError):self.db.change(r["id"],"completed")
        self.db.change(r["id"],"accepted")
        self.db.schedule_request(r["id"],self.slot)
        self.assertEqual(self.db.stats()["booked"],1)
        with self.assertRaises(UserError):self.db.schedule_request(r["id"],self.slot)
    def test_stale_and_no_consent(self):
        t=self.draft("demo:a")
        with self.assertRaises(UserError):self.db.create("demo:b",t)
        self.db.clear_session("demo:a")
        with self.assertRaises(UserError):self.db.create("demo:a",t)
        self.assertEqual(self.db.stats()["total"],0)
    def test_invalid_slot(self):
        u="demo:a"; t=self.draft(u,self.day+"T03:00")
        with self.assertRaises(UserError):self.db.create(u,t)
    def test_price_snapshot(self):
        t=self.draft("demo:a")
        b=copy.deepcopy(self.s.business);b["services"][0]["price"]+=100
        db=Database(replace(self.s,business=b))
        with self.assertRaises(UserError):db.create("demo:a",t)
    def test_memory_persistent_and_forget(self):
        self.db.consent("a",ai=True)
        for i in range(9):self.db.remember("a",str(i),"response")
        self.assertEqual(len(Database(self.s).history("a")),12)
        self.assertEqual(self.db.history("b"),[])
        self.db.forget("a")
        self.assertEqual(self.db.history("a"),[])
        self.assertEqual(self.db.preferences("a")["ai_consent"],0)
    def test_agent_tools(self):
        s=replace(self.s,provider="deepseek",ai_enabled=True,api_key="fake",daily_calls=5)
        db=Database(s);db.consent("a",ai=True)
        seen=[]
        def fake(url,payload,headers,timeout):
            seen.append(payload.copy())
            if len(seen)==1:
                return {"choices":[{"message":{"role":"assistant","content":None,"tool_calls":[{"id":"1","type":"function","function":{"name":"offer_booking","arguments":'{"service_id":1}'}}]}}],"usage":{"prompt_tokens":50,"completion_tokens":12}}
            self.assertEqual(payload["messages"][-1]["role"],"tool")
            return {"choices":[{"message":{"role":"assistant","content":"Могу предложить запись."}}],"usage":{"prompt_tokens":80,"completion_tokens":8}}
        r=Agent(db,fake).answer("a","Хочу записаться")
        self.assertEqual(r.offers,[(1,None)])
        self.assertEqual(db.stats()["total"],0)
        self.assertEqual(db.stats()["usage"]["input_tokens"],130)
        self.assertEqual(db.stats()["usage"]["calls"],2)
    def test_ai_no_consent_limit_failure(self):
        db=Database(replace(self.s,provider="openai",ai_enabled=True,api_key="fake",daily_calls=1))
        seen=[]
        def fail(*a,**kw):seen.append(a);raise RuntimeError
        agent=Agent(db,fail)
        agent.answer("a","масло");self.assertFalse(seen)
        db.consent("a",ai=True)
        agent.answer("a","масло");agent.answer("a","масло")
        self.assertEqual(len(seen),1)
        self.assertEqual(db.stats()["usage"]["failed"],1)
    def test_ui_escaping(self):
        ui=LocalUI(self.db,self.flow,True)
        ui.client_message("<script>alert(1)</script>")
        self.assertIn("&lt;script&gt;",ui.client())
        self.assertIn("Клиентский чат",ui.client())
        self.assertIn("Панель управления",ui.admin())
    def test_telegram_admin_auth(self):
        class Fake:
            def __init__(self):self.sent=[]
            def send(self,*a):self.sent.append(a)
            def call(self,*a,**kw):pass
        s=replace(self.s,admin_ids=(99,))
        db=Database(s);a=Fake();b=Fake()
        app=TelegramApp(db,Flow(db,Agent(db)),a,b)
        update={"message":{"chat":{"type":"private","id":123},"from":{"id":123},"text":"/stats"}}
        app.admin_update(update)
        self.assertEqual(b.sent[-1][1],"Доступ запрещён.")
        app.customer_update(update)
        self.assertTrue(a.sent)
    def test_outbox_from_booking(self):
        db=Database(replace(self.s,admin_ids=(99,)))
        u="tg:5";r,_=db.create(u,self.draft(u,self.slot))
        due=db.due();self.assertEqual(due[0]["recipient"],"99")
        db.delivery(due[0]["id"],True)
        self.assertEqual(db.due(),[])
        db.change(r["id"],"accepted")
        self.assertEqual(db.due()[0]["recipient"],"5")
    def test_reminder_once_cancelled(self):
        from datetime import datetime
        class Fixed:
            def __init__(self, base, now): self.base=base; self.fixed=now
            def __getattr__(self,k): return getattr(self.base,k)
            def now(self): return self.fixed
        now=datetime.fromisoformat(self.slot)-timedelta(hours=1)
        db=Database(Fixed(self.s,now))
        uid="tg:9"
        r,_=db.create(uid,self.draft(uid,self.slot))
        db.queue_reminders();db.queue_reminders()
        self.assertEqual(len(db.due()),1)
        self.assertIn("Напоминание",db.due()[0]["text"])
        db.change(r["id"],"cancelled",uid)
        self.assertFalse(db.due())

    def test_unknown_tool_cannot_write(self):
        from autoservice.agent import AgentResult
        with self.assertRaises(UserError): self.agent.execute("create_booking",{"uid":"other"},AgentResult(""))
        self.assertEqual(self.db.stats()["total"],0)

    def test_dangerous_symptoms(self):
        r=self.agent.answer("demo:a","У автомобиля идёт дым")
        self.assertIn("остановитесь",r.text)
        self.assertFalse(r.offers)

    def test_phone(self):
        self.assertEqual(clean_phone("+7 (900) 000-00-00"),"+79000000000")
        with self.assertRaises(UserError):clean_phone("hello")
if __name__=="__main__":unittest.main()
