import json
import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

if getattr(__import__("sys"), "frozen", False):
    ROOT = Path(os.getenv("APPDATA", Path.home())) / "SlimService"
    ROOT.mkdir(parents=True, exist_ok=True)
else:
    ROOT = Path(__file__).resolve().parents[1]

def load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

@dataclass(frozen=True)
class Settings:
    business: dict
    db_path: Path
    provider: str
    api_key: str
    model: str
    ai_enabled: bool
    daily_calls: int
    max_output: int
    customer_token: str
    admin_token: str
    admin_ids: tuple
    privacy_notice: str

    @property
    def tz(self):
        return timezone(timedelta(minutes=self.business["utc_offset_minutes"]))

    def now(self):
        return datetime.now(self.tz).replace(tzinfo=None)

def validate_business(b):
    for key in ("name", "address", "phone", "knowledge"):
        if not isinstance(b[key], str) or not b[key].strip() or len(b[key]) > 4000:
            raise ValueError(f"Некорректное поле: {key}")
    offset = b["utc_offset_minutes"]
    if type(offset) is not int or not -720 <= offset <= 840:
        raise ValueError("utc_offset_minutes")
    for day, hours in b["hours"].items():
        if day not in map(str, range(7)) or len(hours) != 2 or not all(isinstance(x, str) and len(x)==5 for x in hours):
            raise ValueError("Некорректный график")
        start, end = map(time.fromisoformat, hours)
        if start >= end or start.minute % 30 or end.minute % 30:
            raise ValueError("График: шаг 30 минут, без перехода через полночь")
    for key in ("mechanics", "bays"):
        names = b[key]
        if not names or len(names) != len(set(names)) or any(not isinstance(n,str) or not n.strip() or len(n)>80 for n in names):
            raise ValueError(f"Некорректный список: {key}")
    if not b["services"] or len(b["services"]) > 100:
        raise ValueError("Необходимо 1–100 услуг")
    names = set()
    for s in b["services"]:
        if not isinstance(s["name"],str) or not 1 <= len(s["name"]) <= 100 or s["name"] in names:
            raise ValueError("Название услуги")
        names.add(s["name"])
        if type(s["price"]) is not int or not 0 <= s["price"] <= 10000000 or type(s["minutes"]) is not int or not 30 <= s["minutes"] <= 480 or s["minutes"] % 30:
            raise ValueError("Цена и длительность услуги")

def load_settings(demo=False, db_path=None):
    load_env()
    config_path = ROOT / os.getenv("BUSINESS_CONFIG", "business.json")
    b = json.loads(config_path.read_text(encoding="utf-8-sig"))
    validate_business(b)
    provider = "off" if demo else os.getenv("AI_PROVIDER", "off").lower()
    if provider not in ("deepseek","openai","off"):
        raise ValueError("AI_PROVIDER: deepseek, openai или off")
    key = "" if demo or provider=="off" else os.getenv(provider.upper()+"_API_KEY", "").strip()
    model = os.getenv(provider.upper()+"_MODEL", "deepseek-flash" if provider=="deepseek" else "gpt-4o-mini")
    enabled = not demo and provider != "off" and bool(key) and os.getenv("ALLOW_EXTERNAL_AI")=="1"
    ids = tuple(dict.fromkeys(int(x.strip()) for x in os.getenv("ADMIN_IDS","").split(",") if x.strip()))
    return Settings(b, Path(db_path or ROOT / ("data/demo.db" if demo else os.getenv("DB_PATH","data/service.db"))),
                    provider,key,model,enabled,max(0,int(os.getenv("AI_DAILY_CALLS","300"))),
                    max(50,min(2000,int(os.getenv("AI_MAX_OUTPUT","500")))),
                    "" if demo else os.getenv("CUSTOMER_BOT_TOKEN","").strip(),
                    "" if demo else os.getenv("ADMIN_BOT_TOKEN","").strip(), () if demo else ids,
                    os.getenv("PRIVACY_NOTICE","Демонстрационный режим. Используйте только вымышленные данные."))
