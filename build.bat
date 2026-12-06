@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul

echo ================================================================
echo   TS-Sound-Studio — One-Click Build (C++ DLL + Python EXE)
echo ================================================================
echo.

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

REM ----------------------------------------------------------------
REM STEP 1: Build C++ Plugin DLL (ts-fmod-plugin.dll, x64 Release)
REM ----------------------------------------------------------------
echo [1/3] Compiling C++ DLL (plugin\compiled\ts-fmod-plugin.dll)...

set "MSBUILD_EXE="
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
    for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -requires Microsoft.Component.MSBuild -find MSBuild\**\Bin\MSBuild.exe 2^>nul`) do (
        set "MSBUILD_EXE=%%i"
    )
)

if defined MSBUILD_EXE (
    echo   Using MSBuild: "!MSBUILD_EXE!"
    "!MSBUILD_EXE!" "%ROOT_DIR%\plugin\ts-fmod-plugin.sln" /p:Configuration=Release /p:Platform=x64 /m /nologo /v:minimal
    if errorlevel 1 (
        echo [ERROR] MSBuild failed! Trying CMake fallback...
        set "MSBUILD_EXE="
    )
)

if not defined MSBUILD_EXE (
    where cmake >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Neither Visual Studio MSBuild nor CMake was found!
        echo Install Visual Studio 2022 Build Tools (Desktop development with C++^) and re-run build.bat.
        pause
        exit /b 1
    )
    echo   Using CMake to build x64 Release DLL...
    cmake -S "%ROOT_DIR%\plugin" -B "%ROOT_DIR%\plugin\build" -A x64
    if errorlevel 1 exit /b 1
    cmake --build "%ROOT_DIR%\plugin\build" --config Release
    if errorlevel 1 exit /b 1
)

if not exist "%ROOT_DIR%\plugin\compiled\ts-fmod-plugin.dll" (
    echo [ERROR] Expected DLL not found at plugin\compiled\ts-fmod-plugin.dll
    pause
    exit /b 1
)
echo   [OK] Built plugin\compiled\ts-fmod-plugin.dll
echo.

REM ----------------------------------------------------------------
REM STEP 2: Setup Python venv & install dependencies
REM ----------------------------------------------------------------
echo [2/3] Setting up Python virtual environment & dependencies...

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found in PATH!
    pause
    exit /b 1
)

if not exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    python -m venv "%ROOT_DIR%\.venv"
    if errorlevel 1 exit /b 1
)

call "%ROOT_DIR%\.venv\Scripts\activate.bat"
python -m pip install --upgrade pip >nul
pip install -r "%ROOT_DIR%\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Failed to install Python dependencies!
    pause
    exit /b 1
)
echo   [OK] Python dependencies ready.
echo.

REM ----------------------------------------------------------------
REM STEP 3: Package standalone TS-Sound-Studio.exe with PyInstaller
REM ----------------------------------------------------------------
echo [3/3] Packaging TS-Sound-Studio.exe via PyInstaller...

set "EXTRA_HIDDEN="
if exist "%ROOT_DIR%\manager\telegram_secrets.py" (
    echo   [INFO] Detected manager\telegram_secrets.py — embedding Telegram Bot config into EXE.
    set "EXTRA_HIDDEN=--hidden-import manager.telegram_secrets"
) else (
    echo   [WARN] manager\telegram_secrets.py not found — Feedback tab will save reports locally.
)

pyinstaller --noconfirm --clean --onefile --noconsole ^
    --name "TS-Sound-Studio" ^
    --icon "%ROOT_DIR%\manager\assets\icon.ico" ^
    --add-data "%ROOT_DIR%\manager\assets;manager\assets" ^
    --add-data "%ROOT_DIR%\remote_data.json;." ^
    --add-data "%ROOT_DIR%\plugin\compiled\ts-fmod-plugin.dll;plugin\compiled" ^
    --add-data "%ROOT_DIR%\plugin\assets\ETS2\master.bank;plugin\assets\ETS2" ^
    --add-data "%ROOT_DIR%\plugin\assets\ATS\master.bank;plugin\assets\ATS" ^
    --collect-all customtkinter ^
    --collect-all tkinterdnd2 ^
    --collect-all winotify ^
    --hidden-import pystray._win32 ^
    --hidden-import pycaw ^
    --hidden-import comtypes ^
    --hidden-import win32clipboard ^
    --hidden-import win32con ^
    %EXTRA_HIDDEN% ^
    "%ROOT_DIR%\manager\main.py"

if errorlevel 1 (
    echo [ERROR] PyInstaller failed!
    pause
    exit /b 1
)

REM ----------------------------------------------------------------
REM STEP 4 (Optional): Build Windows Installer via Inno Setup 6
REM ----------------------------------------------------------------
set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ISCC_EXE%" (
    echo.
    echo [4/4] Building Windows Installer (dist\TS-Sound-Studio-Setup.exe)...
    "%ISCC_EXE%" "%ROOT_DIR%\installer.iss"
) else (
    echo.
    echo [INFO] Inno Setup 6 not installed — skipping Setup installer (portable EXE is ready).
)

echo.
echo ================================================================
echo   BUILD SUCCEEDED!
echo   Portable EXE: %ROOT_DIR%\dist\TS-Sound-Studio.exe
if exist "%ROOT_DIR%\dist\TS-Sound-Studio-Setup.exe" echo   Installer:    %ROOT_DIR%\dist\TS-Sound-Studio-Setup.exe
echo   Output DLL:   %ROOT_DIR%\plugin\compiled\ts-fmod-plugin.dll
echo ================================================================
pause
exit /b 0
