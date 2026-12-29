"""Channel-independent customer workflow: local form, explicit consent and confirmation."""
from dataclasses import dataclass,field
from datetime import timedelta
import time
from .db import STATUS,TRANSITIONS,UserError,compact,clean_phone

@dataclass
class Reply:
    text:str
    buttons:list=field(default_factory=list)  # list of (label, action)

MENU=[("🔧 Услуги и цены","catalog"),("📅 Записаться","book"),("📋 Мои заявки","mine"),("💬 Задать вопрос","ask"),("ℹ️ О сервисе","about"),("🗑 Удалить мои данные","privacy")]

class Flow:
    def __init__(self,db,agent):
        self.db=db; self.agent=agent; self.s=db.s; self.last_ai={}

    def catalog(self,booking=False):
        items=self.db.services()
        return Reply("Выберите услугу:" if booking else "Предварительные цены и длительность:\n"+"\n".join(f"{x['name']} — {x['price']} ₽ · {x['minutes']} мин" for x in items),
            [(x["name"],f"svc:{x['id']}") for x in items]+[("Главное меню","menu")])

    def days(self,uid,sid,day=None):
        svc=self.db.service(sid)
        if not self.db.preferences(uid)["consent"]:
            self.db.save_session(uid,"consent",{"service_id":sid,"day":day})
            return Reply("Перед оформлением заявки ознакомьтесь с уведомлением:\n"+self.s.privacy_notice+"\nИмя, телефон, автомобиль и заявка сохранятся в базе и будут доступны администратору сервиса. Введите только необходимые данные.",
                         [("Ознакомился, продолжить","consent"),("Отмена","cancel")])
        self.db.save_session(uid,"date",{"service_id":sid,"price":svc["price"],"minutes":svc["minutes"]})
        if day: return self.show_slots(uid,day)
        dates=[(self.s.now().date()+timedelta(days=i)).isoformat() for i in range(8)]
        return Reply(f"{svc['name']} · предварительно {svc['price']} ₽ · {svc['minutes']} мин\nВыберите дату или введите ГГГГ-ММ-ДД:",
                     [(d,f"date:{d}") for d in dates if self.db.day_bounds(d)]+[("Без точного времени / звонок","lead"),("Отмена","cancel")])

    def show_slots(self,uid,day):
        step,d,t=self.db.session(uid)
        if step not in ("date","slot"): raise UserError("Начните запись с выбора услуги.")
        slots=self.db.slots(d["service_id"],day)
        d["day"]=day
        self.db.save_session(uid,"slot",d,t)
        return Reply(f"Свободное время на {day} (местное)."+("" if slots else "\nСвободных окон нет."),
                     [(s[-5:],f"slot:{s}") for s in slots]+[("Другая дата","dates"),("Оставить заявку на звонок","lead"),("Отмена","cancel")])

    def begin_form(self,uid,d,t):
        self.db.save_session(uid,"name",d,t)
        return Reply("Как к вам обращаться? (До 100 символов.)",[("Отмена","cancel")])

    def summary(self,d,t):
        svc=self.db.service(d["service_id"])
        return Reply(f"Проверьте данные:\n{svc['name']} · {d['price']} ₽ предварительно\n{d['preferred']}\nИмя: {d['name']}\nТелефон: {d['phone']}\nАвтомобиль: {d['car']}\nРаботы: {d['issue']}\n\n"+("Время будет зарезервировано после проверки доступности." if d.get("slot") else "Это заявка на согласование, не бронь времени."),
                     [("✅ Подтвердить",f"confirm:{t}"),("Отмена","cancel")])

    def action(self,uid,action):
        try: return self._action(uid,action)
        except (UserError,ValueError,KeyError,TypeError) as e:
            return Reply(str(e) if isinstance(e,UserError) else "Действие устарело или недоступно.",[("Записаться заново","book"),("Главное меню","menu")])

    def _action(self,uid,a):
        step,d,t=self.db.session(uid)
        if a in ("menu","cancel"):
            self.db.clear_session(uid)
            return Reply(("Действие отменено.\n" if a=="cancel" else "")+f"Здравствуйте! Я администратор {self.s.business['name']}. Чем помочь?",MENU)
        if a in ("catalog","book"):
            self.db.clear_session(uid); return self.catalog(a=="book")
        if a=="about":
            b=self.s.business
            return Reply(f"{b['name']}\n{b['address']}\nТелефон для связи: {b['phone']}\n"+b["knowledge"],MENU)
        if a=="privacy":
            return Reply("Здесь можно удалить сохранённые данные диалога. Оформленные заявки останутся у автосервиса, чтобы менеджер мог их обработать.",[("Удалить данные диалога","forget"),("Назад","menu")])
        if a=="forget":
            self.db.forget(uid); return Reply("Данные диалога и незавершённая запись удалены. Оформленные заявки остаются у автосервиса.",MENU)
        if a=="ask":
            self.db.clear_session(uid)
            if self.s.ai_enabled and not self.db.preferences(uid)["ai_consent"]:
                return Reply(f"ИИ-консультант использует внешний API {self.s.provider}. Сообщения и ограниченная история отправляются поставщику. Не указывайте персональные данные в вопросах.\n"+self.s.privacy_notice,
                    [("Разрешаю передачу текста вопросов","ai_consent"),("Без внешнего ИИ","catalog"),("Меню","menu")])
            return Reply("Задайте вопрос об услугах или обслуживании. Не отправляйте персональные данные.",[("Меню","menu")])
        if a=="ai_consent":
            if not self.s.ai_enabled: raise UserError("ИИ отключён.")
            self.db.consent(uid,ai=True); return Reply("Задайте вопрос. Не вводите личные данные.",[("Меню","menu")])
        if a=="mine":
            self.db.clear_session(uid)
            rows=self.db.requests(uid=uid,limit=10)
            client_status={"pending":"Ждёт ответа сервиса","accepted":"Одобрена","booked":"Запись подтверждена","in_work":"Автомобиль в сервисе","waiting_parts":"Автомобиль в сервисе","ready":"Можно забирать","completed":"Завершена","rejected":"Отказано","cancelled":"Отменена"}
            return Reply("Ваши заявки:\n"+("\n".join(f"№{r['id']} · {r['service_name']} · {r['preferred']} · {client_status.get(r['status'], 'В обработке')}" for r in rows) or "Заявок пока нет."),
                         [(f"Отменить №{r['id']}",f"cancelreq:{r['id']}") for r in rows if "cancelled" in TRANSITIONS.get(r["status"],set())]+[("Меню","menu")])
        if a.startswith("cancelreq:"):
            rid=int(a.split(":")[1]); return Reply(f"Отменить заявку №{rid}?",[("Да, отменить",f"cancelok:{rid}"),("Назад","mine")])
        if a.startswith("cancelok:"):
            self.db.change(int(a.split(":")[1]),"cancelled",uid); return self._action(uid,"mine")
        if a.startswith("svc:"):
            parts=a.split(":"); return self.days(uid,int(parts[1]),parts[2] if len(parts)==3 else None)
        if a=="consent" and step=="consent":
            self.db.consent(uid); return self.days(uid,d["service_id"],d.get("day"))
        if a=="dates" and step in ("date","slot"): return self.days(uid,d["service_id"])
        if a.startswith("date:"): return self.show_slots(uid,a[5:])
        if a=="lead" and step in ("date","slot"):
            d.pop("slot",None); self.db.save_session(uid,"preferred",d,t)
            return Reply("Напишите пожелание по дате/времени или «перезвоните мне».",[("Отмена","cancel")])
        if a.startswith("slot:") and step=="slot":
            slot=a[5:]
            if not slot.startswith(d["day"]+"T") or slot not in self.db.slots(d["service_id"],d["day"]):
                raise UserError("Время уже недоступно. Начните выбор заново.")
            d.update(slot=slot,preferred=slot.replace("T"," "))
            return self.begin_form(uid,d,t)
        if a.startswith("confirm:"):
            token=a[8:]
            r,_=self.db.create(uid,token)
            label=f"✅ Запись №{r['id']} подтверждена: {r['preferred']}." if r["status"]=="booked" else f"✅ Заявка №{r['id']} · {STATUS[r['status']]}."
            if r["status"]=="pending": label+=" Администратор согласует время."
            return Reply(label,MENU)
        raise UserError("Кнопка устарела. Начните заново.")

    def message(self,uid,text):
        if not isinstance(text,str) or not text.strip(): return Reply("Отправьте текстовое сообщение.",MENU)
        text=text.strip()
        cmds={"/start":"menu","/menu":"menu","/cancel":"cancel","/forget":"forget","/my":"mine","/privacy":"privacy","🔧 Услуги и цены":"catalog","📝 Записаться":"book","📅 Записаться":"book","ℹ️ О сервисе":"about","💬 Задать вопрос":"ask"}
        if text in cmds: return self.action(uid,cmds[text])
        if text.startswith("/"): return Reply("Команды: /start, /cancel, /my, /forget, /privacy.",MENU)
        step,d,t=self.db.session(uid)
        try:
            if step=="date": return self.show_slots(uid,text)
            if step=="preferred":
                d["preferred"]=compact(text,120); return self.begin_form(uid,d,t)
            if step=="name":
                d["name"]=compact(text,100); self.db.save_session(uid,"phone",d,t)
                return Reply("Телефон для связи (с кодом страны):",[("Отмена","cancel")])
            if step=="phone":
                d["phone"]=clean_phone(text); self.db.save_session(uid,"car",d,t)
                return Reply("Марка, модель и год автомобиля:",[("Отмена","cancel")])
            if step=="car":
                d["car"]=compact(text,160); self.db.save_session(uid,"issue",d,t)
                return Reply("Кратко опишите проблему или нужные работы:",[("Отмена","cancel")])
            if step=="issue":
                d["issue"]=compact(text,600); self.db.save_session(uid,"confirm",d,t)
                return self.summary(d,t)
            if step=="confirm": return self.summary(d,t)
            if step=="slot": return self.show_slots(uid,d["day"])
            if step=="consent": return Reply("Подтвердите ознакомление или отмените.",[("Ознакомился","consent"),("Отмена","cancel")])
            if len(text)>1000: raise UserError("Сократите вопрос до 1000 символов.")
            if self.s.ai_enabled and self.db.preferences(uid)["ai_consent"]:
                last=self.last_ai.get(uid,0)
                if time.monotonic()-last<3: return Reply("Подождите несколько секунд и повторите вопрос.",MENU)
                if len(self.last_ai)>10000: self.last_ai.clear()
                self.last_ai[uid]=time.monotonic()
            result=self.agent.answer(uid,text)
            if result.handoff:
                self.db.forward_question(uid,text)
                return Reply("Не нашёл подтверждённого ответа в информации автосервиса. Передал вопрос менеджеру, он ответит в этом чате.",MENU)
            buttons=[]
            for sid,day in result.offers:
                svc=self.db.service(sid)
                buttons.append(("Запись: "+svc["name"],f"svc:{sid}"+(f":{day}" if day else "")))
            return Reply(result.text+("\n\nДанные из системы:\n"+"\n".join(dict.fromkeys(result.evidence)) if result.evidence else ""),buttons+MENU)
        except UserError as e: return Reply(str(e),[("Отмена","cancel")])
