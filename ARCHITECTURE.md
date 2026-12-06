# Архитектура TS-Sound-Studio

**TS-Sound-Studio** — самостоятельная утилита управления звуковыми модами для **Euro Truck Simulator 2 (ETS2)** и **American Truck Simulator (ATS)**, состоящая из двух взаимодействующих компонентов:
1. **Нативный C++ плагин (`ts-fmod-plugin.dll`)** — форк `ts-fmod-plugin` (MIT License, оригинальный автор `dariowouters`), полностью переписанный на **чистый официальный SCS Telemetry SDK** без чтения/записи памяти игры и без хуков DirectX/оверлеев (безопасно для TruckersMP, LMMP и SCS Конвоев).
2. **Десктопный менеджер на Python (`CustomTkinter`)** — современное приложение в теме Frost Dark (`theme_frost.json`) с поддержкой ETS2 + ATS, системного трея, Windows Toast-уведомлений, 9 языков и скрытого Админ-меню.

---

## 1. Структура проекта

```text
TS-Sound-Studio/
├── build.bat                         # Автосборка C++ DLL + упаковка .exe через PyInstaller
├── requirements.txt                  # Зависимости Python-менеджера
├── remote_data.json                  # Удалённый каталог модов, ссылки лаунчера и реквизиты поддержки
├── LICENSE                           # Лицензия MIT (указаны dariowouters и nordq4)
├── README.md                         # Документация на русском и английском (RU/EN)
├── ARCHITECTURE.md                   # Этот документ
├── plugin/                           # ЧАСТЬ 1: C++ DLL плагин (чистый SCS Telemetry SDK)
│   ├── CMakeLists.txt                # Сборка через CMake
│   ├── ts-fmod-plugin.sln            # Решение Visual Studio (x64)
│   ├── ts-fmod-plugin.def            # Экспорт scs_telemetry_init и scs_telemetry_shutdown
│   ├── assets/
│   │   ├── ETS2/master.bank          # Системный master.bank для ETS2
│   │   └── ATS/master.bank           # Системный master.bank для ATS
│   ├── inc/                          # Официальные заголовки SCS Telemetry SDK + FMOD Studio/Core
│   ├── lib/                          # Библиотеки линковки FMOD (fmod_vc.lib, fmodstudio_vc.lib)
│   └── src/
│       ├── common.h                  # Парсер GUID, виртуальных клавиш (VK) и строковых утилит
│       ├── config.h / config.cpp     # Загрузка/сохранение config.json и миграция sound_levels.txt
│       ├── telemetry_data.h          # Структура каналов официального SCS SDK + данные грузовика
│       ├── sdk_stores.h              # Callback-хранилища каналов SCS SDK
│       ├── fmod_event.h / .cpp       # Обёртка над FMOD::Studio::EventInstance с безопасным release()
│       ├── fmod_manager.h / .cpp     # Движок FMOD, DSP EQ, Hot-Reload, Mute/Dim, Fade, Per-Truck
│       └── dllmain.cpp               # Точка входа SDK, фокус окна, горячие клавиши, игровой цикл
└── manager/                          # ЧАСТЬ 2: Десктопный менеджер (Python + CustomTkinter)
    ├── main.py                       # Точка входа, логирование в app.log
    ├── version.py                    # Версия, URL GitHub Releases и remote_data.json
    ├── telegram_secrets.example.py   # Шаблон настроек Telegram-бота (реальный telegram_secrets.py в .gitignore)
    ├── assets/
    │   ├── theme_frost.json          # Кастомная тема Frost Dark (#1C1F24 / #252930 / #A8D8F0)
    │   ├── locales.json              # Локализация на 9 языках (ru, uk, be, kk, en, de, pl, tr, pt)
    │   └── icon.ico / icon.png       # Иконка приложения и системного трея
    ├── core/
    │   ├── paths.py                  # Пути для dev и PyInstaller (_MEIPASS), проверка admin.key
    │   ├── i18n.py                   # Реактивная смена языка на лету
    │   ├── steam_finder.py           # Автопоиск ETS2/ATS через Steam + сканер Workshop + парсер manifest.sii
    │   ├── guid_parser.py            # Парсер .bank.guids, автотеги категорий, детектор нестандартных GUID
    │   ├── bank_manager.py           # 4-способный импорт (.scs/.zip/CF_HDROP/DnD) и детектор конфликтов
    │   ├── config_sync.py            # Синхронизация config.json, selected.bank.txt, runtime_status.json, DLL
    │   ├── game_sound_replacer.py    # Безопасная замена звуков через config_local.cfg с бэкапом
    │   ├── audio_devices.py          # Получение устройств вывода (FMOD / pycaw / sounddevice)
    │   ├── process_monitor.py        # Мониторинг eurotrucks2.exe / amtrucks.exe через psutil
    │   ├── remote_data.py            # Загрузка и кэширование remote_data.json + проверка релизов GitHub
    │   ├── feedback.py               # Отправка багов/идей в Telegram Bot API + санитизация логов
    │   ├── tray_manager.py           # Системный трей (pystray) и Windows Toast-уведомления (winotify)
    │   ├── autostart.py              # Автозапуск Windows через реестр HKCU\...\Run
    │   └── truck_catalog.py          # База тягачей ETS2 и ATS
    └── ui/
        ├── palette.py                # Палитра Frost Dark и эффекты окна (alpha / Windows DWM Mica)
        ├── app.py                    # Главное окно: мини-бар, сайдбар, живой статус, DnD, Ctrl+V, Ctrl+Shift+A
        ├── modals.py                 # Мастер нестандартных GUID, Сканер Workshop, Скрытое Админ-меню
        └── tab_*.py                  # 7 вкладок интерфейса
```

---

## 2. Взаимодействие C++ DLL и Python-менеджера (Hot-Reload и статус)

Вся коммуникация происходит безопасно через файлы в папке `<папка игры>/bin/win_x64/plugins/ts-fmod-plugin/`:

1. **`config.json`** — единый JSON-конфиг (записывается атомарно через `.tmp` + rename):
   - Глобальные флаги `plugin_muted`, `plugin_dimmed`, `dim_percent`, `mute_hotkey`, `dim_hotkey`, `auto_mute_pause_alttab`.
   - Выбранное аудиоустройство `audio_device` (`name` + `index`) — DLL применяет через `core_system_->setDriver(...)`.
   - 9 независимых каналов громкости (`volumes`: `master`, `engine`, `exhaust`, `turbo`, `brakes`, `interior`, `warnings`, `navigation`, `environment`).
   - Параметры программного DSP (`dsp`: `enabled`, `bass_gain_db`, `low_crossover_hz`, `window_bass_comp_db`, `tin_can_cut_db`).
   - Глобальный список банков `default_banks` и карта профилей по моделям тягачей `truck_profiles` (например, `"daf.xf"`, `"scania.s_2016"`).
   - Кастомная карта событий `event_mapping` для нестандартных банков.
2. **Hot-Reload (раз в секунду)** — в `fmod_manager::check_hot_reload()` плагин сверяет `last_write_time` файлов `config.json`, `selected.bank.txt` и `reload.trigger`. При изменении без перезапуска игры обновляются аудиоустройство, DSP, громкости и при необходимости перегружаются `.bank` файлы.
3. **`runtime_status.json`** — плагин раз в ~1.5 секунды (и мгновенно при смене грузовика или нажатии Mute/Dim в игре) публикует актуальное состояние: `game_id`, `truck_id`, `truck_brand`, `truck_name`, `active_profile`, `loaded_banks`, `output_devices`, `plugin_muted`, `plugin_dimmed`. Python-менеджер считывает его для живого виджета статуса в сайдбаре.

---

## 3. Программный DSP-эквалайзер и фикс открытых окон («эффект жестянки»)

На `MasterChannelGroup` ядра FMOD подключаются два программных DSP-процессора:
- **`FMOD_DSP_TYPE_THREE_EQ`**: управляет общим усилением баса (`bass_gain_db`), частотой кроссовера (`low_crossover_hz`), добавляет компенсацию провала низких частот (`window_bass_comp_db`) при открытии окон (`wnd_left` / `wnd_right`) и мягко прибирает резкие средние/верхние частоты.
- **`FMOD_DSP_TYPE_MULTIBAND_EQ`**:
  - Полоса A (Peaking ~1850 Гц, Q = 2.2) — вырезает металлический/«жестяной» резонанс открытого окна.
  - Полоса B (Peaking ~3500 Гц, Q = 1.9) — сглаживает шипение и резкость на верхах.
  - Полоса C (Low-Shelf) — сохраняет плотность и глубину баса при открытых окнах.

---

## 4. Как работает маппинг нестандартных GUID (Max2712 и др.)

В оригинальном `ts-fmod-plugin` имена событий были жестко зашиты (`event:/engine/engine`). В TS-Sound-Studio введён уровень логических слотов (`engine`, `exhaust`, `turbo`, `start_bad`, `air_brake`, `air_warning`, `park_brake`, `blinker_on` и т.д.):

1. **В Python (`manager/core/guid_parser.py`)**: при импорте `.bank.guids` парсер анализирует все строки `event:/...`. Если обнаружены нестандартные имена (например, `engine/engine_dc13`, `engine/engine_dc16`, `engine/exhaust_v8`, `engine/turbo_custom`) или несколько двигателей в одном банке, выставляется флаг `needs_guid_wizard = True`, и автоматически открывается **Мастер нестандартных GUID** (`GuidWizardModal`).
2. Выбранные пользователем события записываются в `config.json`:
   ```json
   "event_mapping": {
     "scania_v8_max2712": {
       "engine": "engine/engine_dc16",
       "exhaust": "engine/exhaust_v8",
       "turbo": "engine/turbo_custom"
     }
   }
   ```
3. **В C++ (`fmod_manager::resolve_slot_for_bank`)**: при загрузке банка плагин сначала проверяет явный `event_mapping[bank_name]`, затем стандартные имена SCS, а при отсутствии явного маппинга применяет эвристику по префиксам (`engine_dc`, `exhaust_v8`, `turbo_`). При включении нескольких банков одной категории приоритет имеет **последний банк в списке** (все предыдущие конфликтующие банки подсвечиваются в GUI жёлтой меткой `⚠️ Конфликт`).

---

## 5. Безопасная замена стандартных звуков через `config_local.cfg`

Для устранения «двойного звука» (одновременного звучания стокового движка игры и FMOD-плагина) модуль [`game_sound_replacer.py`](manager/core/game_sound_replacer.py) **не вмешивается в память игры**:

1. Находит все пользовательские профили в `Documents/Euro Truck Simulator 2/{profiles,steam_profiles}/*/config_local.cfg` (и аналогично для `American Truck Simulator`).
2. Перед первым изменением создаёт резервную копию `config_local.cfg.ts_sound_studio.bak`.
3. Для включённых категорий безопасно выставляет соответствующие `uset`-переменные в `"0"`:
   - Двигатель / Выхлоп / Турбина: `s_truck_engine_volume`, `s_truck_exhaust_volume`, `s_truck_turbo_volume`.
   - Кабина / Интерьер: `s_interior_volume`, `s_truck_effects_volume`, `s_truck_noise_volume`.
   - Окружение: `s_ambient_volume`, `s_world_volume`.
   - Навигация: `s_navigation_volume`.
4. При снятии галочки или нажатии **«Восстановить стандартные»** исходные значения точно возвращаются из резервной копии, после чего бэкап удаляется.

---

## 6. Как обновлять каталог, ссылки лаунчера и донаты через Скрытое Админ-меню

1. Запустите TS-Sound-Studio и нажмите **`Ctrl+Shift+A`** (либо создайте пустой файл `admin.key` рядом с `.exe` — файл уже добавлен в `.gitignore`, чтобы в боковом меню появилась кнопка `🛠 Admin Editor`).
2. Откроется визуальный редактор `remote_data.json` с тремя вкладками:
   - **Каталог модов (Вкладка 3)** — добавление/удаление карточек по маркам, включая поле `extract_guide` («Как установить / достать `.bank`»).
   - **Лаунчер и ссылки (Вкладка 5)** — тексты, главная кнопка скачивания и список партнёрских ссылок.
   - **Поддержка / Донат (Вкладка 7)** — текст благодарности, ссылки на площадки и реквизиты для копирования.
3. Нажмите **«Сохранить `remote_data.json`»** — файл сохранится в корне проекта.
4. Закоммитьте и запушьте обновлённый `remote_data.json` в ветку `main` репозитория на GitHub. Все пользователи автоматически получат обновлённый каталог и ссылки при следующем запуске или нажатии «Обновить каталог» (при отсутствии интернета используется локальный кэш).

---

## 7. Как подключить Telegram-бота перед сборкой `.exe`

Чтобы форма «Нашел баг / Предложить идею» (Вкладка 6) отправляла репорты и диагностические логи напрямую вам в Telegram, не раскрывая токен в публичном репозитории:

1. Создайте бота через [@BotFather](https://t.me/BotFather) и получите `TELEGRAM_BOT_TOKEN`.
2. Узнайте свой `TELEGRAM_CHAT_ID` (например, через `@userinfobot` или ID приватной группы/канала, куда добавлен бот).
3. Скопируйте шаблон `manager/telegram_secrets.example.py` в **`manager/telegram_secrets.py`**:
   ```python
   TELEGRAM_BOT_TOKEN = "123456789:AAExampleBotTokenHere"
   TELEGRAM_CHAT_ID = "987654321"
   ```
4. Файл `manager/telegram_secrets.py` уже внесён в `.gitignore` и **никогда не попадёт в Git**.
5. Запустите **`build.bat`** — скрипт автоматически обнаружит `manager/telegram_secrets.py` и вошьёт его внутрь итогового `dist\TS-Sound-Studio.exe` через флаг PyInstaller `--hidden-import manager.telegram_secrets`.
6. Перед отправкой модуль [`feedback.py`](manager/core/feedback.py) автоматически вырезает имя пользователя Windows (`C:\Users\<USER>`) из диагностического лога и применяет защиту от спама (60 секунд между отправками). Если у пользователя нет сети, репорт сохраняется локально в папку `reports/`.
