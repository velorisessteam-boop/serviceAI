import argparse
import logging
import sys
from autoservice.config import load_settings
from autoservice.db import Database
from autoservice.agent import Agent
from autoservice.flow import Flow

def main():
    parser=argparse.ArgumentParser(description="AutoService AI 2.0")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--demo",action="store_true",help="offline demo with separate local database")
    mode.add_argument("--slimservice",action="store_true",help="branded offline demo")
    mode.add_argument("--dashboard",action="store_true",help="local owner dashboard for the real bot database")
    mode.add_argument("--check",action="store_true",help="validate configuration and initialize database, no network")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--open",action="store_true",help="open local web UI in default browser")
    opts=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    try:
        if opts.slimservice:
            from autoservice.slimservice import load_demo, SlimServiceFlow
            s=load_demo(); db=Database(s); flow=SlimServiceFlow(db,Agent(db))
        else:
            s=load_settings(demo=opts.demo)
            db=Database(s); flow=Flow(db,Agent(db))
        if opts.check:
            print(f"OK: {s.business['name']}; {len(db.services())} services; AI {'enabled' if s.ai_enabled else 'off'}")
        elif opts.demo or opts.slimservice or opts.dashboard:
            from autoservice.web import serve
            serve(db,flow,opts.demo or opts.slimservice,opts.port,open_browser=opts.open)
        else:
            from autoservice.telegram import TelegramApp
            TelegramApp(db,flow).run()
    except KeyboardInterrupt: pass
    except Exception as e:
        # Never output provider HTTP URLs or headers, since Telegram URL contains a secret.
        print("Ошибка запуска:",str(e) if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__,file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":sys.exit(main())
