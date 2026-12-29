# Сервис ИИ — AutoService AI

Программное ядро помощника для автоматизации обслуживания клиентов. Содержит базовый режим и отдельную демонстрацию СТО «SlimService» на вымышленных данных.

## Быстрый запуск

- Windows: `start_slimservice.bat`.
- Или Python 3.10+: `python app.py --slimservice --port 8766 --open`.
- Тесты: `python -m unittest discover -s tests -v`.

Инструкция: [START_HERE.md](START_HERE.md). Расширенная документация: [README_RU.md](README_RU.md).

В демоверсии внешние API и Telegram отключены. Цены не являются официальным прайсом СТО. Используйте вымышленные контакты. Настоящие секреты храните исключительно в локальном `.env`, не в Git.

## Telegram для SlimService

Настройки филиала и примерный прайс находятся в `business.json`. Для подключения скопируйте `.env.example` в `.env` и впишите токены клиентского бота и бота менеджеров. ID Кирилла и Никиты уже указаны в шаблоне. Нейросеть выключена.

Кириллу и Никите нужно открыть бота менеджеров и нажать «Старт», чтобы получать заявки. Для запуска обоих ботов откройте `run_windows.bat`. Рабочая SQLite-база создаётся при запуске.


## Windows application

Run dist/SlimService.exe for the packaged app. It starts Telegram and the local panel together. Build it from source with PyInstaller using the command in the project history. User tokens and the database are stored under %APPDATA%\SlimService.
