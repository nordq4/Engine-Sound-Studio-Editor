# TS-Sound-Studio

**TS-Sound-Studio** — современная утилита для управления FMOD звуковыми модами в **Euro Truck Simulator 2 (ETS2)** и **American Truck Simulator (ATS)** с безопасным для мультиплеера C++ плагином и удобным десктопным менеджером на Python (`CustomTkinter`).

> **Multiplayer-Safe (TruckersMP / LMMP / SCS Convoy)**: C++ плагин работает строго через официальный **SCS Telemetry SDK** — без чтения/записи памяти игры и без DirectX-оверлеев.

---

## 🇷🇺 Русский

### Основные возможности

#### C++ DLL Плагин (`plugin/`)
- **Чистый официальный SCS Telemetry SDK**: полная совместимость с ETS2 и ATS, без вмешательства в память и без риска бана в мультиплеере.
- **Глобальный Mute и «Тихий режим» (1 кнопка)**:
  - Мгновенное отключение звука (`plugin_muted`, по умолчанию `F8`) без выгрузки плагина.
  - «Тихий режим» (`plugin_dimmed`, по умолчанию `F9`, снижение громкости на 60%) — идеально для Discord и рации CB.
- **Авто-приглушение при Alt+Tab и на паузе**: плавный `fade-out` при сворачивании игры или паузе (`game.paused`) и плавный `fade-in` при возврате (отключается в настройках).
- **Автоопределение тягача (Per-Truck Audio)**: автоматическая смена звуковых банков при пересадке на другой грузовик (`daf.xf`, `scania.s_2016`, `volvo.fh16_2012` и др.).
- **Умный маппинг нестандартных GUID**: полная поддержка модов Max2712 и любых кастомных событий (`engine_dc13`, `engine_dc16`, `exhaust_v8`, `turbo_custom`) через `event_mapping` в `config.json`.
- **Фикс открытых окон («эффект жестянки») и DSP-эквалайзер баса**: программная цепочка `FMOD_DSP_TYPE_THREE_EQ` + резонансный `MULTIBAND_EQ` убирает металлический призвук открытых окон и компенсирует провал низких частот.
- **9 каналов громкости и Hot-Reload (1 сек.)**: раздельная настройка Двигателя, Выхлопа, Турбины, Тормозов, Кабины, Варнингов, Навигации и Окружения + переключение аудиоустройства (`setDriver`) на лету.

#### Десктопный менеджер (`manager/`)
- **Дизайн Frost Dark (`theme_frost.json`)**: глубокий серый `#1C1F24` / `#252930`, ледяно-голубые акценты `#A8D8F0`, лёгкая полупрозрачность окна / Windows Mica.
- **Поддержка ETS2 + ATS**: автопоиск Steam, переключение в сайдбаре и автопереключение при запуске игры.
- **4 способа импорта**: выбор файлов, Drag-and-Drop (`.bank`, `.bank.guids`, `.scs`, `.zip` с авто-распаковкой), вставка из проводника по `Ctrl+V` (`CF_HDROP`) и **Сканер Steam Workshop** с чтением `manifest.sii`.
- **Детектор конфликтов и Мастер нестандартных GUID**: подсветка конфликтующих банков и удобный мастер назначения событий.
- **Безопасная замена стандартных звуков игры**: обнуление ползунков в `config_local.cfg` с автоматическим резервным копированием и восстановлением.
- **Системный трей и Toast-уведомления**: сворачивание в трей и уведомления справа снизу при запуске игры и конфликтах.
- **9 языков на лету**: Русский, Українська, Беларуская, Қазақ тілі, English, Deutsch, Polski, Türkçe, Português.
- **Каталог модов, Лаунчер/Партнёры, Обратная связь в Telegram, Поддержка и Скрытое Админ-меню (`Ctrl+Shift+A` / `admin.key`)**.

### Быстрая сборка на Windows
1. Установите **Visual Studio 2022 Build Tools** (рабочая нагрузка «Разработка классических приложений на C++») и **Python 3.11+**.
2. *(Опционально)* Скопируйте `manager/telegram_secrets.example.py` в `manager/telegram_secrets.py` и укажите токен бота.
3. Запустите **`build.bat`** — скрипт скомпилирует `ts-fmod-plugin.dll` и соберёт готовый `dist\TS-Sound-Studio.exe`.

Подробная техническая документация: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 🇬🇧 English

### Key Features
- **100% Pure Official SCS Telemetry SDK (ETS2 + ATS)**: No game memory scanning/patching and no DirectX hooks — safe for TruckersMP, LMMP, and SCS Convoy.
- **One-Key Global Mute & Quiet Mode (Dim)**: Configurable hotkeys (default `F8` / `F9`) and adjustable dim reduction (default 60%) for Discord / CB radio.
- **Auto Fade-Out on Alt+Tab & Game Pause**: Smooth audio fade-out when tabbed out or paused, and smooth fade-in on return.
- **Per-Truck Audio Profiles**: Automatically detects the current truck (`truck.id` / `brand_id`) via SCS SDK and hot-swaps the bound `.bank` set.
- **Smart Non-Standard GUID Mapping**: Custom `event_mapping` + interactive GUID Wizard for multi-engine packs (Max2712, Kriechbaum, etc.).
- **Open-Window "Tin-Can" Fix & Bass DSP EQ**: Built-in FMOD `THREE_EQ` + multiband resonance filter for deep, warm cabin sound even with windows open.
- **9 Separate Volume Channels & 1-Second Hot-Reload**: Live volume, EQ, bank, and FMOD output device switching without restarting the game.
- **Frost Dark Desktop Manager (`CustomTkinter`)**:
  - 4-way import (File Picker, Drag & Drop `.scs`/`.zip`/`.bank`, Explorer `Ctrl+V`, and Steam Workshop Scanner with `manifest.sii` titles).
  - Conflict detector, safe `config_local.cfg` stock sound muting with backup/restore, system tray & Windows Toast notifications.
  - 9 live languages (`ru`, `uk`, `be`, `kk`, `en`, `de`, `pl`, `tr`, `pt`), remote mod catalog, Telegram bug/idea feedback, and Hidden Admin Menu (`Ctrl+Shift+A`).

### Quick Build (Windows)
1. Install **Visual Studio 2022 Build Tools (C++)** and **Python 3.11+**.
2. *(Optional)* Copy `manager/telegram_secrets.example.py` to `manager/telegram_secrets.py` and configure your Telegram Bot credentials.
3. Run **`build.bat`** to compile `plugin/compiled/ts-fmod-plugin.dll` and bundle `dist/TS-Sound-Studio.exe`.

---

## Credits & License

This project is a fork and major evolution of **[ts-fmod-plugin](https://github.com/dariowouters/ts-fmod-plugin)** by **dariowouters** (and inspired by TS FMOD community tools).

Licensed under the **MIT License** — see [LICENSE](LICENSE) for full details.
- Copyright (c) 2020 **dariowouters** (original `ts-fmod-plugin`)
- Copyright (c) 2026 **nordq4** (`TS-Sound-Studio`)
