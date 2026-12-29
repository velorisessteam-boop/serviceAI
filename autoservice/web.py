"""Loopback-only local dashboard and isolated demonstration UI."""
import html
import secrets
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit
from threading import RLock
from .db import STATUS,TRANSITIONS,UserError
from .flow import MENU
from .telegram import request_text

def esc(x):return html.escape(str(x),quote=True)

STYLE="""
:root{color-scheme:light;--bg:#f4f6fa;--ink:#17243a;--muted:#69778d;--blue:#2459d3;--line:#e4e9f1;--nav:#14233b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif}
header{background:var(--nav);color:white;padding:18px 5%;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.brand{font-size:20px;font-weight:750;letter-spacing:-.4px}.brand span{color:#8cb1ff}nav{display:flex;gap:7px;flex-wrap:wrap}nav a{color:#d8e2f5;text-decoration:none;padding:9px 14px;border-radius:8px}nav a.active{background:#304661;color:white}
main{max-width:1280px;margin:auto;padding:28px 5% 50px}h1{font-size:30px;letter-spacing:-1px;margin:0 0 8px}h2{font-size:19px;margin:0 0 15px}p{margin:8px 0}.muted{color:var(--muted);font-size:13px}.notice{padding:10px 14px;border:1px solid #e8dfb9;background:#fff9e7;border-radius:10px;color:#795b19;margin:14px 0}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin:22px 0}.metric,.panel{background:white;border:1px solid var(--line);border-radius:14px;box-shadow:0 4px 14px #25365808}.metric{padding:16px}.metric b{font-size:32px;display:block;letter-spacing:-1px}.panel{padding:20px;margin-top:16px}.wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;min-width:730px}th{text-align:left;font-size:12px;color:var(--muted);font-weight:600;background:#f8f9fc;padding:11px}td{padding:12px 10px;border-bottom:1px solid var(--line);vertical-align:top}td small{color:var(--muted)}td:last-child{min-width:250px}form.inline{display:inline-block;margin:2px}.row-actions{display:flex;flex-direction:column;align-items:stretch;gap:6px;min-width:220px}.row-actions form{display:flex;gap:6px;align-items:center;margin:0}.row-actions input{min-width:0;width:100%;flex:1}.row-actions button{white-space:nowrap}.priceform{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.priceform input[name=name]{flex:1 1 190px;min-width:150px}.priceform input[name=price],.priceform input[name=minutes]{flex:0 1 110px;width:110px}.priceform button{flex:0 0 auto}
button,input,select{font:inherit}input,select{padding:9px 12px;border:1px solid var(--line);border-radius:8px;background:white;color:var(--ink)}input:focus,select:focus{outline:2px solid #8cb1ff;outline-offset:1px}.filters{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 16px}.filters input{flex:1;min-width:250px}.filters select{min-width:160px}button{cursor:pointer;background:white;color:var(--blue);border:1px solid #d5dff2;border-radius:8px;padding:8px 11px;font-weight:600}button:hover{background:#e8efff}button.primary{background:var(--blue);color:white;border-color:var(--blue)}.status{font-size:12px;white-space:nowrap;padding:4px 8px;border-radius:6px;background:#edf2fa;color:#34527c}.status.booked{background:#ddf5e9;color:#197547}.status.pending{background:#fff1d2;color:#8e6012}.status.cancelled,.status.rejected{background:#fce5e5;color:#a23a3a}
.client{max-width:760px;margin:0 auto}.chat{padding:20px;display:flex;flex-direction:column;gap:11px;min-height:320px;max-height:520px;overflow:auto}.bubble{max-width:88%;padding:12px 15px;border-radius:14px;background:#edf2fa;white-space:pre-wrap;overflow-wrap:anywhere;align-self:flex-start}.bubble.user{align-self:flex-end;background:#2459d3;color:white}.choices{display:flex;flex-wrap:wrap;gap:7px;padding:10px 20px 20px}.compose{display:flex;padding:15px 20px;border-top:1px solid var(--line);gap:8px}.compose input{width:100%;padding:10px;border:1px solid #ccd6e5;border-radius:8px}.topbar{padding:16px 20px;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:10px}.avatar{display:grid;place-items:center;background:#e6eeff;color:var(--blue);font-weight:bold;width:40px;height:40px;border-radius:50%}.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:700px){.grid{grid-template-columns:1fr 1fr}.two{grid-template-columns:1fr}main{padding:20px 4%}.panel{padding:12px}.chat{max-height:440px}.bubble{max-width:96%}h1{font-size:24px}}
"""

class LocalUI:
    def __init__(self,db,flow,demo):
        self.db=db;self.flow=flow;self.demo=demo;self.lock=RLock();self.csrf=secrets.token_urlsafe(24)
        self.special=bool(demo and db.s.business.get('editable_demo_prices'))
        self.uid="demo:visitor";self.chat=[];self.reply=self.flow.action(self.uid,"menu") if demo else None
        if demo:self.chat.append(("agent",self.reply.text))

    def action_form(self,action,label,primary=False):
        return f'<form class="inline" method="post" action="/action"><input type="hidden" name="csrf" value="{self.csrf}"><input type="hidden" name="action" value="{esc(action)}"><button class="{"primary" if primary else ""}">{esc(label)}</button></form>'

    def page(self,tab,content):
        tabs=[("/","Панель","admin"),("/catalog","Прайс","catalog")]
        if self.demo: tabs.insert(1,("/client","Клиентский чат","client"))
        if self.special: tabs=[("/client","Чат клиента","client"),("/","Старший менеджер","admin"),("/catalog","Прайс","catalog"),("/content","Публикации","content")]
        nav="".join(f'<a href="{url}" class="{"active" if key==tab else ""}">{label}</a>' for url,label,key in tabs)
        if self.special:
            extra=""":root{--bg:#f4f3ef;--ink:#172a2a;--nav:#173d3a;--blue:#126c60;--line:#dce4df;--muted:#667775}header{padding:18px 5%;border-bottom:4px solid #d6a64c}nav a.active{background:#356158}.brand span{color:#e6c374}.bubble.user{background:#126c60}.bubble{background:#e8f0ed}.avatar{background:#d9ebe4}.panel{box-shadow:0 12px 32px #163c3410}button:hover{background:#e4f2ec}button.primary{background:#126c60;border-color:#126c60}input,textarea{font:inherit;border:1px solid #cbd9d1;border-radius:8px;padding:9px}textarea{width:100%;min-height:220px;resize:vertical}.tag{font-size:11px;font-weight:700;letter-spacing:1px;color:#946d23}.client .topbar{background:#fff}.hero{max-width:760px;margin:auto}.priceform{display:flex;gap:8px;align-items:center}.priceform input{width:115px}button:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid #d6a64c;outline-offset:2px}.chat{min-height:270px}.compose input{min-width:0}.choices button{font-size:13px}.notice{font-size:13px}@media(max-width:600px){header{padding:12px 4%}nav{gap:2px}nav a{font-size:12px;padding:7px}.compose{padding:12px}.choices{padding:10px 12px}.chat{padding:12px}}"""
            return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>СТО «SlimService» · Демонстрация</title><style>{STYLE}{extra}</style></head><body><header><div class="brand">СТО<span>_</span>SlimService</div><nav>{nav}</nav></header><main>{content}</main></body></html>'
        return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>AutoService AI · {esc(self.db.s.business["name"])}</title><style>{STYLE}</style></head><body><header><div class="brand">AutoService <span>AI</span> <small>2.0</small></div><nav>{nav}</nav></header><main>{content}</main></body></html>'

    def admin(self,notice="",query="",order="newest"):
        s=self.db.stats()
        metrics=[("Все заявки",s["total"]),("Ожидают",s["pending"]),("Записаны",s["booked"]),("Завершены",s["completed"])]
        cards="".join(f'<div class="metric"><span class="muted">{label}</span><b>{value}</b></div>' for label,value in metrics)
        rows=self.db.requests(limit=250)
        query=query.strip().lower()
        if query:
            rows=[r for r in rows if query in " ".join(str(r[k]) for k in ("id","name","phone","car","service_name","issue","preferred")).lower()]
        if order=="oldest": rows=list(reversed(rows))
        elif order=="appointment": rows.sort(key=lambda r:r["start"] or r["preferred"])
        elif order=="status": rows.sort(key=lambda r:STATUS[r["status"]])
        table=""
        for r in rows:
            labels={"accepted":"Одобрена","in_work":"В работе","waiting_parts":"Ожидает запчасти","ready":"Готова","completed":"Завершена"}
            options=[(k,labels[k]) for k in ("accepted","in_work","waiting_parts","ready","completed") if k in TRANSITIONS.get(r["status"],set())]
            actions=""
            if options:
                options_html="".join(f'<option value="{key}">{label}</option>' for key,label in options)
                actions+=f'<form method="post" action="/action"><input type="hidden" name="csrf" value="{self.csrf}"><input type="hidden" name="action" value="adminstatus:{r["id"]}"><select name="target" aria-label="Статус заявки">{options_html}</select><button>Обновить</button></form>'
            if "cancelled" in TRANSITIONS.get(r["status"],set()):
                actions+=f'<form method="post" action="/action"><input type="hidden" name="csrf" value="{self.csrf}"><input type="hidden" name="action" value="admin:{r["id"]}:cancelled"><input name="reason" maxlength="500" required placeholder="Причина отмены"><button>Отменить</button></form>'
            if not actions: actions="—"
            if not r["start"] and r["status"] in ("pending","accepted"):
                actions+=f'<form method="post" action="/schedule" style="margin-top:7px"><input type="hidden" name="csrf" value="{self.csrf}"><input type="hidden" name="rid" value="{r["id"]}"><label class="muted">Согласованное с клиентом время</label><input type="datetime-local" name="slot" step="1800" required style="width:100%;margin:3px 0"><button>Подтвердить время</button></form>'
            if actions!="—": actions=f'<div class="row-actions">{actions}</div>'
            table+=f'<tr><td><strong>#{r["id"]}</strong><br><small>{esc(r["created"][:10])}</small></td><td><b>{esc(r["service_name"])}</b><br><small>{r["price"]} ₽ · {r["minutes"]} мин</small></td><td>{esc(r["name"])}<br><small>{esc(r["phone"])}</small><br>{esc(r["car"])}<br><small>{esc(r["issue"])}</small></td><td>{esc(r["preferred"])}<br><small>{esc(r["mechanic"] or "-")} · {esc(r["bay"] or "-")}</small></td><td><span class="status {r["status"]}">{STATUS[r["status"]]}</span></td><td>{actions or "—"}</td></tr>'
        if not table:table='<tr><td colspan="6" class="muted">Пока нет заявок. Оформите первую запись в клиентском чате или Telegram.</td></tr>'
        schedule=sorted([r for r in rows if r["start"] and r["status"] in ("booked","accepted") and r["start"]>=self.db.today()],key=lambda r:r["start"])
        agenda="".join(f'<p><b>{esc(r["start"].replace("T"," "))}</b> · {esc(r["service_name"])} · {esc(r["mechanic"])} / {esc(r["bay"])}</p>' for r in schedule[:25]) or '<p class="muted">Нет будущих броней.</p>'
        warning='<div class="notice">Демо: отдельная база, внешний ИИ и Telegram отключены. Используйте вымышленные данные.</div>' if self.demo else '<div class="notice">Локальная панель владельца. Не публикуйте её в интернете; доступ имеет пользователь этого компьютера.</div>'
        c=f'<h1>Панель управления</h1><p class="muted">{esc(self.db.s.business["name"])} · заявки и загрузка сервиса</p>{warning}'
        if notice:c+=f'<div class="notice">{esc(notice)}</div>'
        c+=f'<div class="grid">{cards}</div><section class="panel"><h2>Заявки и записи</h2><form class="filters" method="get" action="/"><input name="q" value="{esc(query)}" placeholder="Поиск по имени, телефону, машине, услуге или №"><select name="sort"><option value="newest" {"selected" if order=="newest" else ""}>Сначала новые</option><option value="oldest" {"selected" if order=="oldest" else ""}>Сначала старые</option><option value="appointment" {"selected" if order=="appointment" else ""}>По времени визита</option><option value="status" {"selected" if order=="status" else ""}>По статусу</option></select><button class="primary">Показать</button></form><div class="wrap"><table><thead><tr><th>№</th><th>Услуга</th><th>Клиент</th><th>Дата и ресурсы</th><th>Статус</th><th>Действия</th></tr></thead><tbody>{table}</tbody></table></div><p class="muted">Показано до 250 заявок.</p></section><div class="two"><section class="panel"><h2>Расписание</h2>{agenda}</section><section class="panel"><h2>Использование ИИ сегодня</h2><p>Провайдер: <b>{esc(self.db.s.provider if self.db.s.ai_enabled else "выключен")}</b></p><p>API-вызовы: <b>{s["usage"]["calls"]} / {self.db.s.daily_calls}</b></p><p>Токены: {s["usage"]["input_tokens"]} вход / {s["usage"]["output_tokens"]} выход</p><p>Ошибки: {s["usage"]["failed"]}</p></section></div>'
        return self.page("admin",c)

    def catalog(self):
        rows=""
        for r in self.db.services():
            rows+=f'<tr><td><form method="post" action="/service" class="priceform"><input type="hidden" name="csrf" value="{self.csrf}"><input type="hidden" name="sid" value="{r["id"]}"><input aria-label="Название услуги" name="name" maxlength="100" required value="{esc(r["name"])}"><input aria-label="Цена в рублях" name="price" type="number" min="0" max="10000000" required value="{r["price"]}"><input aria-label="Длительность в минутах" name="minutes" type="number" min="30" max="480" step="30" required value="{r["minutes"]}"><button>Сохранить</button></form></td></tr>'
        add=f'<form method="post" action="/service" class="priceform"><input type="hidden" name="csrf" value="{self.csrf}"><input name="name" maxlength="100" required placeholder="Название услуги"><input name="price" type="number" min="0" max="10000000" required placeholder="Цена ₽"><input name="minutes" type="number" min="30" max="480" step="30" required placeholder="Минуты"><button class="primary">Добавить услугу</button></form>'
        return self.page("catalog",f'<h1>Услуги и цены</h1><p class="muted">Укажи название, цену в рублях и длительность. Нулевую цену используй, если стоимость согласует менеджер.</p><section class="panel">{add}</section><section class="panel wrap"><table><thead><tr><th>Название · цена · длительность</th></tr></thead><tbody>{rows}</tbody></table></section>')

    def client(self):
        chat="".join(f'<div class="bubble {"user" if role=="user" else ""}">{esc(msg)}</div>' for role,msg in self.chat[-24:])
        buttons="".join(self.action_form("client:"+a,label,a.startswith("confirm:")) for label,a in self.reply.buttons)
        if self.special:
            return self.page("client",f'<div class="client"><div class="tag">ДЕМОНСТРАЦИЯ ДЛЯ РУКОВОДИТЕЛЯ</div><h1>Запись в автосервис</h1><p class="muted">Проверьте консультацию, предварительные цены и передачу заявки старшему менеджеру.</p><div class="notice">Условный прайс. Используйте вымышленные контакты — это не действующая линия СТО.</div><section class="panel" style="padding:0;overflow:hidden"><div class="topbar"><div class="avatar">СТО</div><div><b>СТО «SlimService»</b><div class="muted">Служба записи и консультаций</div></div><div style="margin-left:auto">{self.action_form("client:reset","Новый диалог")}</div></div><div class="chat" id="chat" aria-live="polite">{chat}<div id="end"></div></div><div class="choices">{buttons}</div><form class="compose" method="post" action="/message"><input type="hidden" name="csrf" value="{self.csrf}"><input aria-label="Сообщение" name="text" maxlength="1000" placeholder="Например: горит Check Engine…" required autocomplete="off"><button class="primary">Отправить</button></form></section><p class="muted">Можно проверить: «сколько стоит замена колодок», «горит Check Engine» или «записаться».</p></div><script>document.getElementById("end").scrollIntoView({{block:"nearest"}})</script>')
        return self.page("client",f'<div class="client"><h1>Клиентский чат</h1><p class="muted">Интерактивная демонстрация клиентского сценария. Без Telegram и без API.</p><section class="panel" style="padding:0;overflow:hidden"><div class="topbar"><div class="avatar">AI</div><div><b>{esc(self.db.s.business["name"])}</b><div class="muted">Демонстрационный администратор</div></div></div><div class="chat" id="chat">{chat}<div id="end"></div></div><div class="choices">{buttons}</div><form class="compose" method="post" action="/message"><input type="hidden" name="csrf" value="{self.csrf}"><input name="text" maxlength="1000" placeholder="Напишите сообщение…" required autocomplete="off"><button class="primary">Отправить</button></form></section><a href="/">← Панель владельца</a></div><script>document.getElementById("end").scrollIntoView({{block:"nearest"}})</script>')

    def content(self,topic="",draft=""):
        return self.page("content",f'<h1>Публикации для ВКонтакте</h1><p class="muted">Создайте и отредактируйте черновик. Публикация вручную, без подключения аккаунта.</p><section class="panel"><form method="post" action="/content"><input type="hidden" name="csrf" value="{self.csrf}"><label for="topic">Тема публикации</label><p><input id="topic" name="topic" maxlength="160" required value="{esc(topic)}" placeholder="Например: диагностика двигателя" style="width:100%"></p><button class="primary">Создать черновик</button></form></section><section class="panel"><h2>Текст публикации</h2><textarea id="draft" aria-label="Редактируемый черновик">{esc(draft)}</textarea><button onclick="document.getElementById(\'draft\').select();try{{document.execCommand(\'copy\')}}catch(e){{}}">Выделить / копировать текст</button></section>')

    def client_action(self,a):
        if self.special and a=="reset":
            self.reply=self.flow.action(self.uid,"menu");self.chat=[("agent",self.reply.text)];return
        label=next((l for l,k in self.reply.buttons if k==a),"Действие")
        self.reply=self.flow.action(self.uid,a)
        self.chat.extend([("user",label),("agent",self.reply.text)]);self.chat=self.chat[-24:]

    def client_message(self,text):
        self.reply=self.flow.message(self.uid,text)
        self.chat.extend([("user",text),("agent",self.reply.text)]);self.chat=self.chat[-24:]

def serve(db,flow,demo=False,port=8765,open_browser=False):
    ui=LocalUI(db,flow,demo)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def valid_host(self): return self.headers.get("Host") in (f"127.0.0.1:{port}",f"localhost:{port}")
        def output(self,body,status=200):
            raw=body.encode("utf-8")
            self.send_response(status);self.send_header("Content-Type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY");self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");self.end_headers();self.wfile.write(raw)
        def redirect(self,path):
            self.send_response(303);self.send_header("Location",path);self.end_headers()
        def do_GET(self):
            if not self.valid_host():return self.output("Forbidden",403)
            with ui.lock:
                parts=urlsplit(self.path); path=parts.path
                if path=="/":
                    query=parse_qs(parts.query)
                    self.output(ui.admin(query=query.get("q",[""])[0],order=query.get("sort",["newest"])[0]))
                elif path=="/catalog":self.output(ui.catalog())
                elif path=="/client" and demo:self.output(ui.client())
                elif path=="/content" and ui.special:self.output(ui.content())
                else:self.output("Не найдено",404)
        def do_POST(self):
            if not self.valid_host():return self.output("Forbidden",403)
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=8192:return self.output("Неверный запрос",400)
                if self.headers.get("Content-Type","").split(";")[0]!="application/x-www-form-urlencoded":return self.output("Неверный формат",400)
                data=parse_qs(self.rfile.read(size).decode("utf-8"),max_num_fields=6)
                if not secrets.compare_digest(data.get("csrf",[""])[0],ui.csrf):return self.output("Forbidden",403)
                with ui.lock:
                    if self.path in ("/service","/price"):
                        sid=int(data["sid"][0]) if data.get("sid") else None
                        db.save_service(data["name"][0],int(data["price"][0]),int(data["minutes"][0]),sid)
                        return self.redirect("/catalog")
                    if self.path=="/content" and ui.special:
                        from .slimservice import draft_post
                        topic=data.get("topic",[""])[0];return self.output(ui.content(topic,draft_post(topic)))
                    if self.path=="/message" and demo:
                        ui.client_message(data.get("text",[""])[0][:1000]);return self.redirect("/client")
                    if self.path=="/schedule":
                        db.schedule_request(int(data["rid"][0]),data["slot"][0])
                        return self.redirect("/")
                    if self.path=="/action":
                        a=data.get("action",[""])[0]
                        if a.startswith("client:") and demo:
                            ui.client_action(a[7:]);return self.redirect("/client")
                        if a.startswith("admin:"):
                            _,rid,target=a.split(":");db.change(int(rid),target,reason=data.get("reason",[None])[0]);return self.redirect("/")
                        if a.startswith("adminstatus:"):
                            _,rid=a.split(":");db.change(int(rid),data["target"][0]);return self.redirect("/")
                self.output("Не найдено",404)
            except (ValueError,KeyError,UserError) as e:
                self.output(ui.admin(str(e) if isinstance(e,UserError) else "Некорректное действие"),400)
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    print(f"Локальная панель: http://127.0.0.1:{port}",flush=True)
    if open_browser:
        import webbrowser
        from threading import Thread
        Thread(target=webbrowser.open,args=(f"http://127.0.0.1:{port}"+('/client' if demo else '/'),),daemon=True).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
