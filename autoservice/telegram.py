"""Telegram adapter using the Bot API, with no external Python dependencies."""
import concurrent.futures
import logging
import re
import threading
import time
from collections import defaultdict
from .agent import post_json
from .db import STATUS,TRANSITIONS,UserError

log=logging.getLogger("autoservice.telegram")

class Bot:
    def __init__(self,token):
        if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+",token):
            raise ValueError("Некорректный формат токена Telegram.")
        self.url="https://api.telegram.org/bot"+token+"/"

    def call(self,method,**payload):
        response=post_json(self.url+method,payload,timeout=45 if method=="getUpdates" else 15)
        if not response.get("ok"): raise RuntimeError("Telegram API error")
        return response.get("result")

    def send(self,chat,text,buttons=()):
        # No parse_mode: user input and AI output are not interpreted as markup.
        keyboard={"inline_keyboard":[[{"text":label[:60],"callback_data":action}] for label,action in buttons]} if buttons else None
        chunks=[text[i:i+3800] for i in range(0,len(text),3800)] or ["Готово."]
        for i,chunk in enumerate(chunks):
            data={"chat_id":chat,"text":chunk}
            if keyboard and i==len(chunks)-1: data["reply_markup"]=keyboard
            self.call("sendMessage",**data)

def request_buttons(r):
    return [(f"{STATUS[target]}",f"admin:{r['id']}:{target}") for target in ("accepted","completed","rejected","cancelled") if target in TRANSITIONS.get(r["status"],set())]

def request_text(r):
    return (f"№{r['id']} · {STATUS[r['status']]}\n{r['service_name']} · {r['price']} ₽ (предв.)\n"
            f"{r['preferred']}\n{r['name']} · {r['phone']}\n{r['car']}\n{r['issue']}"+
            (f"\n{r['mechanic']} / {r['bay']}" if r["start"] else ""))

def extract(update):
    cb=update.get("callback_query")
    m=cb.get("message",{}) if cb else update.get("message",{})
    if m.get("chat",{}).get("type")!="private": return None
    sender=(cb or m).get("from",{})
    if not sender.get("id") or m["chat"]["id"]!=sender["id"]: return None
    return sender["id"], (cb.get("data") if cb else m.get("text")), (cb.get("id") if cb else None)

class TelegramApp:
    def __init__(self,db,flow,customer=None,admin=None):
        self.db=db; self.flow=flow; self.s=db.s
        self.customer=customer or Bot(self.s.customer_token)
        self.admin=admin or Bot(self.s.admin_token)
        self.stop=threading.Event()

    def customer_update(self,update):
        x=extract(update)
        if not x: return
        chat,text,cb=x
        if cb:
            self.customer.call("answerCallbackQuery",callback_query_id=cb)
            reply=self.flow.action(f"tg:{chat}",text or "")
        else: reply=self.flow.message(f"tg:{chat}",text)
        self.customer.send(chat,reply.text,reply.buttons)

    def admin_update(self,update):
        x=extract(update)
        if not x: return
        chat,text,cb=x
        if chat not in self.s.admin_ids:
            if cb: self.admin.call("answerCallbackQuery",callback_query_id=cb,text="Доступ запрещён",show_alert=True)
            else: self.admin.send(chat,"Доступ запрещён.")
            return
        if cb:
            self.admin.call("answerCallbackQuery",callback_query_id=cb)
            try:
                prefix,rid,target=(text or "").split(":")
                if prefix!="admin": raise ValueError
                self.db.change(int(rid),target)
                self.admin.send(chat,f"Статус №{rid}: {STATUS[target]}")
            except (ValueError,KeyError,UserError) as e:
                self.admin.send(chat,str(e) if isinstance(e,UserError) else "Действие недоступно.")
            return
        command=(text or "").split(" ")[0]
        if command in ("/pending","/today","/schedule"):
            rows=self.db.requests(limit=100,today=command=="/today")
            if command=="/pending": rows=[r for r in rows if r["status"] in ("pending","accepted","booked")]
            if command=="/schedule": rows=sorted((r for r in rows if r["start"] and r["start"]>=self.db.today() and r["status"] in ("booked","accepted")),key=lambda r:r["start"])
            if not rows: self.admin.send(chat,"Заявок нет.")
            for r in rows[:15]: self.admin.send(chat,request_text(r),request_buttons(r))
            if len(rows)>15: self.admin.send(chat,"Показаны первые 15. Полный список в локальной панели.")
        elif command=="/book":
            try:
                _,rid,slot=text.split()
                self.db.schedule_request(int(rid),slot)
                self.admin.send(chat,f"Запись №{rid} подтверждена после согласования.")
            except (ValueError,UserError) as e:
                self.admin.send(chat,str(e) if isinstance(e,UserError) else "Формат: /book 42 ГГГГ-ММ-ДДTЧЧ:ММ. Используйте только после согласования с клиентом.")
        elif command=="/stats":
            s=self.db.stats()
            self.admin.send(chat,f"Всего: {s['total']}\n"+"\n".join(f"{STATUS[k]}: {s[k]}" for k in STATUS)+f"\nИИ сегодня: {s['usage']['calls']} вызовов / {self.s.daily_calls}; вход {s['usage']['input_tokens']}, выход {s['usage']['output_tokens']} токенов.")
        else:
            self.admin.send(chat,"Панель администратора\n/pending — активные заявки\n/today — заявки за сегодня\n/schedule — будущие записи\n/stats — статистика\n/book ID ГГГГ-ММ-ДДTЧЧ:ММ — согласованная запись\n/help — помощь")

    def poll(self,bot,handler):
        offset=None
        def group(updates):
            for u in updates:
                try: handler(u)
                except Exception as e: log.warning("Обработка обновления: %s",type(e).__name__)
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            while not self.stop.is_set():
                try:
                    args={"timeout":25,"allowed_updates":["message","callback_query"]}
                    if offset is not None: args["offset"]=offset
                    updates=bot.call("getUpdates",**args)
                    groups=defaultdict(list)
                    for u in updates or []:
                        x=extract(u)
                        if x: groups[x[0]].append(u)
                    list(pool.map(group,groups.values()))
                    if updates: offset=max(u["update_id"] for u in updates)+1
                except Exception as e:
                    log.warning("Polling: %s, повтор через 5 секунд",type(e).__name__); self.stop.wait(5)

    def worker(self):
        while not self.stop.is_set():
            try:
                self.db.queue_reminders()
                for r in self.db.due():
                    try:
                        bot=self.admin if r["destination"]=="admin" else self.customer
                        # Recipient is a numeric Telegram ID from trusted config/Telegram.
                        buttons=[]
                        if r["destination"]=="admin" and r["request_id"]:
                            req=next((x for x in self.db.requests(limit=1000) if x["id"]==r["request_id"]),None)
                            if req: buttons=request_buttons(req)
                        bot.send(int(r["recipient"]),r["text"],buttons)
                        self.db.delivery(r["id"],True)
                    except Exception: self.db.delivery(r["id"],False)
            except Exception as e: log.warning("Outbox: %s",type(e).__name__)
            self.stop.wait(3)

    def run(self):
        if self.s.customer_token==self.s.admin_token or not self.s.admin_ids:
            raise ValueError("Нужны два разных токена и ADMIN_IDS.")
        # Verify tokens without logging secrets; do not silently remove webhooks.
        for bot in (self.customer,self.admin): bot.call("getMe")
        threads=[threading.Thread(target=self.poll,args=(self.customer,self.customer_update),daemon=True),
                 threading.Thread(target=self.poll,args=(self.admin,self.admin_update),daemon=True),
                 threading.Thread(target=self.worker,daemon=True)]
        for t in threads:t.start()
        log.info("Два Telegram-бота запущены. ИИ: %s",self.s.provider if self.s.ai_enabled else "off")
        try:
            while all(t.is_alive() for t in threads): self.stop.wait(2)
        except KeyboardInterrupt: pass
        finally: self.stop.set()
