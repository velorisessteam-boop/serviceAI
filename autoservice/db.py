import json
import sqlite3
import secrets
from contextlib import contextmanager
from datetime import datetime, date, time, timedelta

STATUS = {"pending":"Новая заявка","accepted":"Одобрена","booked":"Запись согласована","in_work":"В работе","waiting_parts":"Ожидает запчасти","ready":"Готова","completed":"Завершена","rejected":"Отказано","cancelled":"Отменена"}
ACTIVE = ("booked","accepted","in_work","waiting_parts","ready")
TRANSITIONS = {
    "pending":{"accepted","cancelled"},
    "booked":{"accepted","cancelled"},
    "accepted":{"in_work","waiting_parts","ready","completed","cancelled"},
    "in_work":{"waiting_parts","ready","completed","cancelled"},
    "waiting_parts":{"in_work","ready","completed","cancelled"},
    "ready":{"in_work","completed","cancelled"},
}

class UserError(Exception):
    pass

def compact(value, limit):
    if not isinstance(value,str):
        raise UserError("Некорректное значение.")
    value = value.strip()
    if not value or len(value)>limit:
        raise UserError(f"Введите текст длиной от 1 до {limit} символов.")
    return value

def clean_phone(value):
    import re
    value = compact(value, 40)
    if not re.fullmatch(r"[+0-9 ()-]+", value):
        raise UserError("Укажите телефон цифрами с кодом страны.")
    digits = re.sub(r"\D","",value)
    if not 10 <= len(digits) <= 15:
        raise UserError("Телефон должен содержать 10–15 цифр.")
    return ("+" if value.startswith("+") else "")+digits

class Database:
    def __init__(self, settings):
        self.s = settings
        self.path = settings.db_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def tx(self, write=False):
        con = sqlite3.connect(self.path,timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            if write: con.execute("BEGIN IMMEDIATE")
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def init(self):
        with self.tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='requests'").fetchone():
                cols={r[1] for r in c.execute("PRAGMA table_info(requests)")}
                if "draft_token" not in cols:
                    raise RuntimeError("Найдена база версии 1.0. Сохраните её отдельно и настройте новый DB_PATH.")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS services(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,price INTEGER NOT NULL,minutes INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS customers(uid TEXT PRIMARY KEY, consent INTEGER NOT NULL DEFAULT 0, ai_consent INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sessions(uid TEXT PRIMARY KEY, step TEXT NOT NULL, data TEXT NOT NULL, token TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, uid TEXT NOT NULL,role TEXT NOT NULL,content TEXT NOT NULL,created TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS mem_uid ON messages(uid,id);
            CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY AUTOINCREMENT,uid TEXT NOT NULL,service_id INTEGER,service_name TEXT NOT NULL,price INTEGER NOT NULL,minutes INTEGER NOT NULL,
            name TEXT NOT NULL,phone TEXT NOT NULL,car TEXT NOT NULL,issue TEXT NOT NULL,preferred TEXT NOT NULL,start TEXT,end TEXT,mechanic TEXT,bay TEXT,status TEXT NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL,draft_token TEXT UNIQUE NOT NULL);
            CREATE INDEX IF NOT EXISTS schedule_idx ON requests(status,start,end);
            CREATE TABLE IF NOT EXISTS usage(day TEXT PRIMARY KEY,calls INTEGER NOT NULL DEFAULT 0,input_tokens INTEGER NOT NULL DEFAULT 0,output_tokens INTEGER NOT NULL DEFAULT 0,failed INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, destination TEXT NOT NULL,recipient TEXT NOT NULL,text TEXT NOT NULL,request_id INTEGER,attempts INTEGER NOT NULL DEFAULT 0,next_try TEXT NOT NULL,delivered INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL, action TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reminders(request_id INTEGER PRIMARY KEY, created TEXT NOT NULL);
            """)
        with self.tx(True) as c:
            for r in c.execute("SELECT mechanic,bay FROM requests WHERE status IN ('booked','accepted','in_work','waiting_parts','ready') AND start>=?",(self.now(),)):
                if r["mechanic"] not in self.s.business["mechanics"] or r["bay"] not in self.s.business["bays"]:
                    raise RuntimeError("Нельзя удалять или переименовывать занятых мастеров/посты до завершения будущих записей.")
            if not c.execute("SELECT 1 FROM services LIMIT 1").fetchone():
                for x in self.s.business["services"]:
                    c.execute("INSERT INTO services(name,price,minutes,active) VALUES(?,?,?,1)",(x["name"],x["price"],x["minutes"]))

    def update_demo_price(self, sid, price):
        if type(price) is not int or not 1 <= price <= 10000000:
            raise UserError("Введите стоимость от 1 до 10 000 000 ₽.")
        with self.tx(True) as c:
            service = self.service(sid,c)
            if service["price"] == 0:
                raise UserError("Для услуги без известной цены стоимость уточняет менеджер.")
            c.execute("UPDATE services SET price=? WHERE id=?",(price,sid))

    def save_service(self, name, price, minutes, sid=None):
        name=compact(name,100)
        if type(price) is not int or not 0 <= price <= 10000000: raise UserError("Цена должна быть от 0 до 10 000 000 ₽.")
        if type(minutes) is not int or not 30 <= minutes <= 480 or minutes % 30: raise UserError("Длительность должна быть от 30 до 480 минут с шагом 30.")
        with self.tx(True) as c:
            duplicate=c.execute("SELECT id FROM services WHERE name=? AND active=1 AND (? IS NULL OR id<>?)",(name,sid,sid)).fetchone()
            if duplicate: raise UserError("Услуга с таким названием уже есть.")
            if sid is None:
                c.execute("INSERT INTO services(name,price,minutes,active) VALUES(?,?,?,1)",(name,price,minutes))
            else:
                c.execute("UPDATE services SET name=?,price=?,minutes=?,active=1 WHERE id=?",(name,price,minutes,sid))

    def request(self, rid):
        with self.tx() as c:
            row=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
            return dict(row) if row else None

    def forward_question(self, uid, question):
        with self.tx(True) as c:
            for admin in self.s.admin_ids:
                self.enqueue(c,"admin",admin,f"Вопрос клиента из Telegram (ID {uid.removeprefix('tg:')})\n\n{question}")

    def now(self): return self.s.now().isoformat(timespec="seconds")
    def today(self): return self.s.now().date().isoformat()

    def services(self):
        with self.tx() as c: return [dict(r) for r in c.execute("SELECT * FROM services WHERE active=1 ORDER BY id")]

    def service(self, sid, c=None):
        if type(sid) is not int: raise UserError("Выберите услугу из прайса.")
        if c is None:
            with self.tx() as con: return self.service(sid,con)
        r=c.execute("SELECT * FROM services WHERE id=? AND active=1",(sid,)).fetchone()
        if not r: raise UserError("Услуга больше недоступна.")
        return dict(r)

    def preferences(self, uid):
        with self.tx() as c:
            r=c.execute("SELECT consent,ai_consent FROM customers WHERE uid=?",(uid,)).fetchone()
            return dict(r) if r else {"consent":0,"ai_consent":0}

    def consent(self, uid, ai=False):
        with self.tx(True) as c:
            c.execute("INSERT OR IGNORE INTO customers(uid) VALUES(?)",(uid,))
            if ai:
                c.execute("UPDATE customers SET ai_consent=1 WHERE uid=?",(uid,))
            else: c.execute("UPDATE customers SET consent=1 WHERE uid=?",(uid,))

    def session(self, uid):
        with self.tx() as c:
            r=c.execute("SELECT * FROM sessions WHERE uid=?",(uid,)).fetchone()
            return (r["step"],json.loads(r["data"]),r["token"]) if r else (None,{},None)

    def save_session(self,uid,step,data,token=None):
        token=token or secrets.token_hex(16)
        with self.tx(True) as c:
            c.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?,?)",(uid,step,json.dumps(data,ensure_ascii=False),token))
        return token

    def clear_session(self,uid):
        with self.tx(True) as c: c.execute("DELETE FROM sessions WHERE uid=?",(uid,))

    def history(self,uid):
        with self.tx() as c:
            return [dict(r) for r in reversed(c.execute("SELECT role,content FROM messages WHERE uid=? ORDER BY id DESC LIMIT 12",(uid,)).fetchall())]

    def remember(self,uid,question,answer):
        with self.tx(True) as c:
            c.executemany("INSERT INTO messages(uid,role,content,created) VALUES(?,?,?,?)",[(uid,"user",question[:1000],self.now()),(uid,"assistant",answer[:1500],self.now())])
            c.execute("DELETE FROM messages WHERE uid=? AND id NOT IN (SELECT id FROM messages WHERE uid=? ORDER BY id DESC LIMIT 12)",(uid,uid))

    def forget(self,uid):
        with self.tx(True) as c:
            c.execute("DELETE FROM messages WHERE uid=?",(uid,))
            c.execute("DELETE FROM sessions WHERE uid=?",(uid,))
            c.execute("UPDATE customers SET ai_consent=0 WHERE uid=?",(uid,))

    def day_bounds(self,day):
        try: d=date.fromisoformat(day)
        except (ValueError,TypeError): raise UserError("Дата: ГГГГ-ММ-ДД.")
        if not self.s.now().date() <= d <= self.s.now().date()+timedelta(days=30):
            raise UserError("Запись доступна на ближайшие 30 дней.")
        hours=self.s.business["hours"].get(str(d.weekday()))
        if not hours: return None
        return tuple(datetime.combine(d,time.fromisoformat(h)) for h in hours)

    def allocate(self,c,start,end):
        rows=c.execute("SELECT mechanic,bay FROM requests WHERE status IN ('booked','accepted','in_work','waiting_parts','ready') AND start < ? AND end > ?",(end.isoformat(timespec="minutes"),start.isoformat(timespec="minutes"))).fetchall()
        used_m={r["mechanic"] for r in rows}; used_b={r["bay"] for r in rows}
        m=next((x for x in self.s.business["mechanics"] if x not in used_m),None)
        b=next((x for x in self.s.business["bays"] if x not in used_b),None)
        return (m,b) if m and b else None

    def slots(self,sid,day):
        bounds=self.day_bounds(day)
        if not bounds: return []
        with self.tx() as c:
            duration=timedelta(minutes=self.service(sid,c)["minutes"])
            current,end=bounds
            result=[]
            while current+duration<=end:
                if current>=self.s.now()+timedelta(minutes=30) and self.allocate(c,current,current+duration):
                    result.append(current.isoformat(timespec="minutes"))
                current+=timedelta(minutes=30)
            return result

    def validate_slot(self,c,service,slot):
        if not isinstance(slot,str): raise UserError("Выберите время из списка.")
        try: start=datetime.fromisoformat(slot)
        except ValueError: raise UserError("Некорректное время.")
        if start.tzinfo or start.second or start.microsecond or start.minute%30 or start.isoformat(timespec="minutes")!=slot:
            raise UserError("Выберите время из списка.")
        bounds=self.day_bounds(start.date().isoformat())
        end=start+timedelta(minutes=service["minutes"])
        if not bounds or start<bounds[0] or end>bounds[1] or start<self.s.now()+timedelta(minutes=30):
            raise UserError("Это время уже недоступно. Выберите другое.")
        resource=self.allocate(c,start,end)
        if not resource: raise UserError("Это время уже занято. Выберите другое.")
        return start.isoformat(timespec="minutes"),end.isoformat(timespec="minutes"),*resource

    def enqueue(self,c,dest,recipient,text,req_id=None):
        c.execute("INSERT INTO outbox(destination,recipient,text,request_id,next_try) VALUES(?,?,?,?,?)",(dest,str(recipient),text,req_id,self.now()))

    def create(self,uid,token):
        with self.tx(True) as c:
            old=c.execute("SELECT * FROM requests WHERE draft_token=? AND uid=?",(token,uid)).fetchone()
            if old: return dict(old),False
            row=c.execute("SELECT * FROM sessions WHERE uid=? AND token=? AND step='confirm'",(uid,token)).fetchone()
            if not row: raise UserError("Черновик устарел. Начните запись заново.")
            if not c.execute("SELECT 1 FROM customers WHERE uid=? AND consent=1",(uid,)).fetchone():
                raise UserError("Сначала подтвердите ознакомление с уведомлением.")
            d=json.loads(row["data"]); svc=self.service(d.get("service_id"),c)
            if (d.get("price"),d.get("minutes")) != (svc["price"],svc["minutes"]):
                raise UserError("Прайс изменился. Начните запись заново.")
            name=compact(d.get("name"),100); phone=clean_phone(d.get("phone")); car=compact(d.get("car"),160); issue=compact(d.get("issue"),600)
            preferred=compact(d.get("preferred"),120)
            slot=d.get("slot"); values=self.validate_slot(c,svc,slot) if slot else (None,None,None,None)
            status="booked" if slot else "pending"
            n=self.now()
            cur=c.execute("""INSERT INTO requests(uid,service_id,service_name,price,minutes,name,phone,car,issue,preferred,start,end,mechanic,bay,status,created,updated,draft_token)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(uid,svc["id"],svc["name"],svc["price"],svc["minutes"],name,phone,car,issue,preferred,*values,status,n,n,token))
            rid=cur.lastrowid
            c.execute("DELETE FROM sessions WHERE uid=?",(uid,))
            c.execute("INSERT INTO events(request_id,action,created) VALUES(?,?,?)",(rid,status,n))
            for admin in self.s.admin_ids:
                self.enqueue(c,"admin",admin,f"Новая {'запись' if slot else 'заявка'} №{rid}\n{svc['name']}\n{preferred}\n{name} · {phone}\n{car}\n{issue}",rid)
            return dict(c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()),True

    def requests(self,uid=None,status=None,limit=100, today=False):
        q="SELECT * FROM requests WHERE 1=1"; params=[]
        if uid is not None: q+=" AND uid=?"; params.append(uid)
        if status: q+=" AND status=?"; params.append(status)
        if today: q+=" AND substr(created,1,10)=?"; params.append(self.today())
        q+=" ORDER BY id DESC LIMIT ?"; params.append(limit)
        with self.tx() as c: return [dict(r) for r in c.execute(q,params)]

    def change(self,rid,target,uid=None,reason=None):
        with self.tx(True) as c:
            r=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
            if not r or (uid is not None and r["uid"]!=uid): raise UserError("Заявка не найдена.")
            if uid is not None and target!="cancelled": raise UserError("Действие недоступно.")
            if target not in TRANSITIONS.get(r["status"],set()): raise UserError("Статус уже изменён или переход недоступен.")
            c.execute("UPDATE requests SET status=?,updated=? WHERE id=?",(target,self.now(),rid))
            c.execute("INSERT INTO events(request_id,action,created) VALUES(?,?,?)",(rid,target,self.now()))
            if target in ("rejected","cancelled","completed"):
                c.execute("UPDATE outbox SET delivered=1,text='' WHERE request_id=? AND destination='customer' AND delivered=0 AND text LIKE 'Напоминание:%'",(rid,))
            if uid is None and r["uid"].startswith("tg:"):
                if target=="cancelled" and reason:
                    self.enqueue(c,"customer",r["uid"][3:],f"Заявка №{rid} отменена менеджером. Причина: {compact(reason,500)}")
                elif target=="accepted":
                    self.enqueue(c,"customer",r["uid"][3:],f"Заявка №{rid} одобрена. Менеджер свяжется с вами для уточнения деталей.")
            elif uid is not None:
                for admin in self.s.admin_ids:
                    self.enqueue(c,"admin",admin,f"Клиент отменил запись №{rid}\n{r['name']} · {r['phone']}\n{r['car']}\n{r['service_name']} · {r['preferred']}\nПричина/работы: {r['issue']}",rid)

    def schedule_request(self,rid,slot):
        """Operator books a lead only after agreeing the time with its customer."""
        with self.tx(True) as c:
            r=c.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone()
            if not r or r["status"] not in ("pending","accepted") or r["start"]:
                raise UserError("Согласование времени доступно только для активной заявки без брони.")
            svc=self.service(r["service_id"],c)
            if (r["price"],r["minutes"])!=(svc["price"],svc["minutes"]):
                raise UserError("Прайс или длительность изменились. Согласуйте новую заявку.")
            start,end,mechanic,bay=self.validate_slot(c,svc,slot)
            c.execute("UPDATE requests SET start=?,end=?,mechanic=?,bay=?,preferred=?,status='booked',updated=? WHERE id=?",
                      (start,end,mechanic,bay,start.replace("T"," "),self.now(),rid))
            c.execute("INSERT INTO events(request_id,action,created) VALUES(?,?,?)",(rid,"scheduled_by_admin",self.now()))
            if r["uid"].startswith("tg:"):
                self.enqueue(c,"customer",r["uid"][3:],f"Запись №{rid} подтверждена администратором: {start.replace('T',' ')}.")

    def queue_reminders(self):
        now=self.s.now(); upper=now+timedelta(hours=2)
        with self.tx(True) as c:
            rows=c.execute("SELECT * FROM requests WHERE status IN ('booked','accepted','in_work','waiting_parts','ready') AND start>? AND start<=? AND uid LIKE 'tg:%' AND id NOT IN (SELECT request_id FROM reminders)",
                (now.isoformat(timespec="seconds"),upper.isoformat(timespec="seconds"))).fetchall()
            for r in rows:
                c.execute("INSERT INTO reminders VALUES(?,?)",(r["id"],self.now()))
                self.enqueue(c,"customer",r["uid"][3:],f"Напоминание: запись №{r['id']} на {r['preferred']}. {self.s.business['address']}. Если планы изменились, откройте /my.",r["id"])

    def stats(self):
        with self.tx() as c:
            counts={r[0]:r[1] for r in c.execute("SELECT status,count(*) FROM requests GROUP BY status")}
            u=c.execute("SELECT * FROM usage WHERE day=?",(self.today(),)).fetchone()
            return {"total":sum(counts.values()),**{k:counts.get(k,0) for k in STATUS},"usage":dict(u) if u else {"calls":0,"input_tokens":0,"output_tokens":0,"failed":0}}

    def claim_call(self):
        with self.tx(True) as c:
            c.execute("INSERT OR IGNORE INTO usage(day) VALUES(?)",(self.today(),))
            cur=c.execute("UPDATE usage SET calls=calls+1 WHERE day=? AND calls<?",(self.today(),self.s.daily_calls))
            return bool(cur.rowcount)

    def record_usage(self,usage=None,failed=False):
        u=usage or {}
        with self.tx(True) as c:
            c.execute("INSERT OR IGNORE INTO usage(day) VALUES(?)",(self.today(),))
            c.execute("UPDATE usage SET input_tokens=input_tokens+?,output_tokens=output_tokens+?,failed=failed+? WHERE day=?",
                (max(0,int(u.get("prompt_tokens") or 0)),max(0,int(u.get("completion_tokens") or 0)),int(failed),self.today()))

    def due(self):
        with self.tx(True) as c:
            c.execute("""UPDATE outbox SET delivered=1,text='' WHERE delivered=0 AND destination='customer' AND text LIKE 'Напоминание:%'
            AND NOT EXISTS (SELECT 1 FROM requests r WHERE r.id=outbox.request_id AND r.status IN ('booked','accepted','in_work','waiting_parts','ready') AND r.start>?)""",(self.now(),))
            return [dict(r) for r in c.execute("SELECT * FROM outbox WHERE delivered=0 AND next_try<=? ORDER BY id LIMIT 20",(self.now(),))]

    def delivery(self,rid,success):
        with self.tx(True) as c:
            if success: c.execute("UPDATE outbox SET delivered=1,text='' WHERE id=?",(rid,))
            else: c.execute("UPDATE outbox SET attempts=attempts+1,next_try=? WHERE id=?",((self.s.now()+timedelta(minutes=2)).isoformat(timespec="seconds"),rid))
