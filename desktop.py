"""One-file Windows entry point for SlimService."""
import os
import shutil
import sys
import threading
from pathlib import Path

if getattr(sys, "frozen", False):
    import autoservice.config as config

    bundled = Path(sys._MEIPASS) / "business.json"
    target = config.ROOT / "business.json"
    if not target.exists():
        shutil.copyfile(bundled, target)

from autoservice.config import ROOT, load_settings


def setup_tokens():
    env_file = ROOT / ".env"
    if env_file.exists():
        return

    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Подключение SlimService к Telegram")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=18)
    frame.grid()
    ttk.Label(frame, text="Токен клиентского бота").grid(row=0, column=0, sticky="w")
    customer = ttk.Entry(frame, width=54, show="•")
    customer.grid(row=1, column=0, pady=(4, 12))
    ttk.Label(frame, text="Токен бота менеджеров").grid(row=2, column=0, sticky="w")
    manager = ttk.Entry(frame, width=54, show="•")
    manager.grid(row=3, column=0, pady=(4, 12))

    def save():
        first, second = customer.get().strip(), manager.get().strip()
        if not first or not second or first == second:
            messagebox.showerror("Проверь токены", "Нужны два разных токена Telegram.", parent=root)
            return
        env_file.write_text(
            "CUSTOMER_BOT_TOKEN=" + first + "\n"
            "ADMIN_BOT_TOKEN=" + second + "\n"
            "ADMIN_IDS=8874933067,729466186\n"
            "AI_PROVIDER=off\n",
            encoding="utf-8",
        )
        root.destroy()

    ttk.Button(frame, text="Сохранить и запустить", command=save).grid(row=4, column=0, sticky="e")
    root.mainloop()
    if not env_file.exists():
        raise SystemExit("Настройка Telegram не завершена.")


def main():
    setup_tokens()
    settings = load_settings()
    from autoservice.agent import Agent
    from autoservice.db import Database
    from autoservice.flow import Flow
    from autoservice.telegram import TelegramApp
    from autoservice.web import serve

    db = Database(settings)
    flow = Flow(db, Agent(db))
    threading.Thread(target=serve, args=(db, flow, False, 8765, True), daemon=True).start()
    threading.Thread(target=TelegramApp(db, flow).run, daemon=True).start()
    print("SlimService запущен. Закрой это окно, чтобы остановить ботов и панель.", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
