"""Isolated presentation profile. All service prices and resource names are examples."""
import re
from dataclasses import replace
from .config import ROOT, load_settings, validate_business
from .db import UserError, compact, clean_phone
from .flow import Flow, Reply

CATALOG = [
    ("Компьютерная диагностика",1000,60,r"check|ч[еэ]к|компьютер|ошибк|индикатор"),
    ("Диагностика двигателя",1500,60,r"двигател|\bдвс\b|мощност|троит|стук|расход топлив|расход масл|теч[ьи] масл|неравномер"),
    ("Диагностика подвески",800,60,r"подвес|ходов"),
    ("Замена масла двигателя",800,60,r"(?:замен|поменя|смен).{0,30}масл(?!а?\s*(?:в )?акпп)|масл.{0,20}(?:замен|поменя)"),
    ("Замена воздушного фильтра",300,30,r"воздушн.{0,12}фильтр"),
    ("Замена свечей зажигания",800,60,r"свеч"),
    ("Замена тормозных колодок",1200,90,r"колод"),
    ("Замена тормозных дисков",2000,120,r"тормозн.{0,12}диск"),
    ("Замена антифриза",1500,60,r"антифриз|охлаждающ.{0,12}жидкост"),
    ("Замена ремня ГРМ",5000,180,r"грм"),
    ("Замена сцепления",6000,240,r"сцеплен"),
    ("Замена масла в АКПП",2500,90,r"акпп|масл.{0,15}коробк"),
    ("Развал-схождение",1800,60,r"развал|схожден"),
    ("Заправка кондиционера",2000,60,r"кондиционер|фреон"),
    ("Капитальный ремонт двигателя",35000,480,r"капитал|капремонт"),
    ("Консультация старшего менеджера",0,30,r"$^"),
]
MENU = [("Услуги и цены","catalog"),("Оставить заявку","book"),("Связаться с менеджером","manager"),("Мои заявки","mine")]
CANCEL = [("Отменить","cancel")]
NOTICE = "Это демонстрация, используйте только вымышленные имя, автомобиль и телефон. Данные заявки сохраняются в локальной базе на этом компьютере; реальному СТО ничего не отправляется."

def load_demo(db_path=None):
    settings=load_settings(demo=True,db_path=db_path or ROOT/"data"/"lichnaya_demo.db")
    business={**settings.business,"name":"СТО «ЛИЧНАЯ»","address":"Адрес филиала уточнит старший менеджер","phone":"Контакты уточняются","knowledge":"Визуальная и компьютерная диагностика двигателя; точная причина неисправности определяется специалистом. Цены, длительность и график в демо условные. Запчасти не включены. Запись согласует старший менеджер.","editable_demo_prices":True,"services":[{"name":n,"price":p,"minutes":m} for n,p,m,_ in CATALOG]}
    validate_business(business)
    return replace(settings,business=business,privacy_notice=NOTICE)

def price(s):
    return f"от {s['price']:,} ₽".replace(","," ") if s['price'] else "по согласованию"

class LichnayaFlow(Flow):
    def manager(self):
        return next(x for x in self.db.services() if not x['price'])

    def catalog(self,booking=False):
        rows=self.db.services()
        text="По какой услуге хотите оставить заявку?" if booking else "Предварительная стоимость работ (демо):\n"+"\n".join(f"{s['name']} — {price(s)}" for s in rows)+"\nЗапчасти отдельно. Точную цену уточнит старший менеджер."
        return Reply(text,[(s['name'],f"svc:{s['id']}") for s in rows]+[("Назад","menu")])

    def start_lead(self,uid,sid):
        s=self.db.service(sid)
        d={"service_id":sid,"price":s['price'],"minutes":s['minutes']}
        if not self.db.preferences(uid)['consent']:
            self.db.save_session(uid,"l_consent",d)
            return Reply(NOTICE,[("Продолжить","consent")]+CANCEL)
        self.db.save_session(uid,"l_car",d)
        return Reply("Подскажите, пожалуйста, марку, модель и год выпуска автомобиля.",CANCEL)

    def summary(self,d,t):
        s=self.db.service(d['service_id'])
        return Reply(f"Проверьте заявку:\n{s['name']} — {price(s)}\nАвтомобиль: {d['car']}\nРаботы: {d['issue']}\nПожелания: {d['preferred']}\nИмя: {d['name']}\nТелефон: {d['phone']}\n\nЭто предварительная заявка. Старший менеджер уточнит стоимость и согласует время.",[("Передать старшему менеджеру",f"confirm:{t}")]+CANCEL)

    def _action(self,uid,a):
        step,d,t=self.db.session(uid)
        if a in ('menu','cancel'):
            self.db.clear_session(uid)
            return Reply("Здравствуйте! СТО «ЛИЧНАЯ». Чем можем вам помочь?" if a=='menu' else "Хорошо, заявку отменили. Чем ещё можем помочь?",MENU)
        if a=='manager': return self.start_lead(uid,self.manager()['id'])
        if a.startswith('svc:'): return self.start_lead(uid,int(a.split(':')[1]))
        if a=='consent' and step=='l_consent':
            self.db.consent(uid); return self.start_lead(uid,d['service_id'])
        if a.startswith('confirm:'):
            r,_=self.db.create(uid,a[8:])
            return Reply(f"Спасибо, {r['name']}! Заявка №{r['id']} передана в демонстрационную панель старшего менеджера. В рабочей версии он свяжется с вами, уточнит стоимость и подтвердит время посещения.",MENU)
        if a in ('catalog','book','mine','cancelok','forget','privacy','about','ask') or a.startswith(('cancelreq:','cancelok:')):
            return super()._action(uid,a)
        raise UserError("Выберите действие из меню.")

    def quote(self,uid,text):
        q=text.lower().replace('ё','е')
        if re.search(r"\b(?:бот|робот|нейросеть)\b|ты человек|вы человек|искусственн.{0,12}интеллект",q):
            return Reply("Это автоматизированный чат записи. При необходимости подключим старшего менеджера.",MENU)
        if re.search(r"перегрев|прегрев|дым|нет тормоз|пропал[ии]? тормоз|запах бензина|мигает чек|мигает check",q):
            s=next(x for x in self.db.services() if x['name']=="Диагностика двигателя")
            return Reply("Если вы в движении, остановитесь в безопасном месте и не продолжайте поездку. При перегреве не открывайте крышку горячего расширительного бачка. Обратитесь за помощью или эвакуатором. Точную причину определит специалист.",[("Согласовать диагностику",f"svc:{s['id']}")]+MENU)
        rows={s['name']:s for s in self.db.services()}
        matches=[rows[n] for n,_,_,pattern in CATALOG if re.search(pattern,q)]
        if not matches and 'диагност' in q:
            matches=[rows['Компьютерная диагностика'],rows['Диагностика двигателя']]
        if any(s['name']=="Замена масла в АКПП" for s in matches): matches=[s for s in matches if s['name']!="Замена масла двигателя"]
        if any(s['name']=="Капитальный ремонт двигателя" for s in matches): matches=[s for s in matches if s['name']!="Диагностика двигателя"]
        if any(s['name']=="Замена масла двигателя" for s in matches): matches=[s for s in matches if s['name']!="Диагностика двигателя"]
        if matches:
            self.db.save_session(uid,"l_offer",{"service_id":matches[0]['id']})
            info="\n".join(f"{s['name']} — {price(s)}." for s in matches)
            if len(matches)>1 and not (set(s['name'] for s in matches)=={'Компьютерная диагностика','Диагностика двигателя'}): info+=f"\nЕсли нужны все перечисленные работы: от {sum(s['price'] for s in matches):,} ₽.".replace(","," ")
            return Reply(info+"\nЭто ориентир за работы, без запчастей. Старший менеджер уточнит окончательную стоимость. Можем оформить предварительную заявку?",[(f"Заявка: {s['name']}",f"svc:{s['id']}") for s in matches]+MENU)
        if re.search(r"адрес|филиал|где находитесь|график|режим работы",q):
            return Reply("Уточним подходящий филиал и график у старшего менеджера. Какой район вам удобен?",[("Оставить заявку","manager")]+MENU)
        if re.search(r"запис|заявк|менеджер|позвон",q): return self.start_lead(uid,self.manager()['id'])
        if re.search(r"прайс|какие услуг|все цены",q):return self.catalog()
        return Reply("Подскажите, пожалуйста, какая работа нужна или что беспокоит в автомобиле? Если услуги нет в прайсе, старший менеджер уточнит возможность и стоимость.",MENU)

    def message(self,uid,text):
        try:
            text=compact(text,1000); step,d,t=self.db.session(uid)
            if text in ('/start','/menu','/cancel'): return self.action(uid,'menu' if text!='/cancel' else 'cancel')
            if step=='l_offer' and (re.match(r"^(да|хорошо|давайте|запишите|записаться)(?:\b|$)",text.lower())): return self.start_lead(uid,d['service_id'])
            if step=='l_consent': return Reply("Подтвердите продолжение кнопкой ниже.",[("Продолжить","consent")]+CANCEL)
            if step=='l_car':
                d['car']=compact(text,160); self.db.save_session(uid,'l_issue',d,t); return Reply("Какие работы необходимо выполнить? Опишите симптомы или дополнительные пожелания.",CANCEL)
            if step=='l_issue':
                d['issue']=compact(text,600); self.db.save_session(uid,'l_branch',d,t);return Reply("Какой филиал или район вам удобен? Можно написать «любой».",CANCEL)
            if step=='l_branch':
                d['branch']=compact(text,45); self.db.save_session(uid,'l_preferred',d,t);return Reply("На какую дату и время вам было бы удобно подъехать?",CANCEL)
            if step=='l_preferred':
                d['preferred']=compact(text,55)+" · Филиал: "+d['branch']; self.db.save_session(uid,'l_name',d,t);return Reply("Хорошо, передадим пожелания. Как к вам обращаться?",CANCEL)
            if step=='l_name':
                d['name']=compact(text,100);self.db.save_session(uid,'l_phone',d,t);return Reply("Оставьте, пожалуйста, номер телефона для согласования заявки.",CANCEL)
            if step=='l_phone':
                d['phone']=clean_phone(text);self.db.save_session(uid,'confirm',d,t);return self.summary(d,t)
            if step=='confirm': return self.summary(d,t)
            return self.quote(uid,text)
        except UserError as e: return Reply(str(e),CANCEL)

def draft_post(topic):
    """Editable offline publication draft; no fabricated promotions or claims."""
    topic=compact(topic,160)
    q=topic.lower()
    if re.search(r"двигател|чек|check|двс|диагност",q):
        intro="Загорелся Check Engine, снизилась мощность или двигатель работает неравномерно? Причин может быть несколько — начать стоит с диагностики. При перегреве, дыме или других опасных признаках безопасно остановитесь и обратитесь за помощью."
    elif re.search(r"тормоз|колод|диск",q):
        intro="Посторонние звуки при торможении или изменение привычного поведения педали — повод проверить тормозную систему. Если тормоза работают ненадёжно, не продолжайте движение и организуйте безопасную транспортировку автомобиля."
    elif re.search(r"масл|фильтр|то\b|обслуживан",q):
        intro="Регулярное техническое обслуживание помогает поддерживать автомобиль в исправном состоянии. Интервалы замены масла и фильтров зависят от рекомендаций производителя и условий эксплуатации."
    elif re.search(r"кондиционер|фреон",q):
        intro="Кондиционер стал хуже охлаждать салон или появился необычный запах? Перед заправкой важно проверить состояние системы и определить причину."
    else:
        intro="Заметили изменения в работе автомобиля? Не откладывайте проверку: своевременная диагностика помогает выявить причину неисправности."
    return (f"{topic}\n\n{intro}\n\nВ СТО «ЛИЧНАЯ» можно уточнить подходящие работы и оформить предварительную заявку. Окончательная стоимость зависит от автомобиля и результатов осмотра.\n\nНапишите нам марку, модель, год выпуска и что вас беспокоит. Старший менеджер согласует детали и удобное время.\n\n#СТОЛичная #Автосервис #Киров")
