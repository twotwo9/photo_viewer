@echo off
setlocal
cd /d "%~dp0"

rem ===================== settings =====================
set "APP_NAME=knode_viewer"
set "ENTRY=photo_viewer_tree.py"
set "ICON_FILE=knode viewer.ico"
rem Build output goes here (change if you want another place)
set "OUT_DIR=C:\knode_viewer_build"
rem The exe icon and the window icon use knode viewer.ico and app_icon.png in this folder.
rem 1 = also install optional packages (rawpy, python-vlc, send2trash, opencv-python)
set "INSTALL_OPTIONAL=1"
rem 1 = build with a console window (shows error messages, for debugging)
set "CONSOLE=0"
rem 1 = also make %OUT_DIR%\dist\%APP_NAME%.zip
set "MAKE_ZIP=0"
rem ====================================================

echo ==================================================
echo  %APP_NAME% build  (PyInstaller, one-dir)
echo ==================================================

python --version >nul 2>nul
if errorlevel 1 goto :no_python
if not exist "%ENTRY%" goto :no_entry

echo.
echo [1/4] Installing build packages: pyinstaller, pillow
python -m pip install --upgrade pip
python -m pip install --upgrade pyinstaller pillow numpy
if errorlevel 1 goto :pip_fail

echo.
if "%INSTALL_OPTIONAL%"=="1" (
    echo [2/4] Installing optional packages: rawpy, python-vlc, send2trash, opencv-python
    python -m pip install --upgrade rawpy
    python -m pip install --upgrade python-vlc
    python -m pip install --upgrade send2trash
    python -m pip install --upgrade opencv-python
) else (
    echo [2/4] Skipping optional packages
)

echo.
echo [3/4] Building...
set "EXTRA="
set "ICON_OPT="
set "WINDOW_OPT=--windowed"
if "%CONSOLE%"=="1" set "WINDOW_OPT="
set "ADD_ICO="
set "ADD_PNG="
if exist "%ICON_FILE%" set ICON_OPT=--icon "%~dp0%ICON_FILE%"
if exist "%ICON_FILE%" set ADD_ICO=--add-data "%~dp0%ICON_FILE%;."
if exist "app_icon.png" set ADD_PNG=--add-data "%~dp0app_icon.png;."
python -c "import rawpy" >nul 2>nul && set "EXTRA=%EXTRA% --collect-all rawpy"
python -c "import av" >nul 2>nul && set "EXTRA=%EXTRA% --collect-all av"

if not exist "%OUT_DIR%" mkdir "%OUT_DIR%" 2>nul
if not exist "%OUT_DIR%" goto :try_fallback
echo test>"%OUT_DIR%\_write_test.tmp" 2>nul
if not exist "%OUT_DIR%\_write_test.tmp" goto :try_fallback
del "%OUT_DIR%\_write_test.tmp"
goto :outdir_ok

:try_fallback
echo [WARN] Cannot write to %OUT_DIR% - no permission. Using %USERPROFILE%\knode_viewer_build instead.
set "OUT_DIR=%USERPROFILE%\knode_viewer_build"
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%" 2>nul
if not exist "%OUT_DIR%" goto :no_outdir

:outdir_ok
if exist "%OUT_DIR%\dist\%APP_NAME%" rmdir /s /q "%OUT_DIR%\dist\%APP_NAME%"
python -m PyInstaller --noconfirm --clean --onedir %WINDOW_OPT% --distpath "%OUT_DIR%\dist" --workpath "%OUT_DIR%\build" --specpath "%OUT_DIR%" --name "%APP_NAME%" %ICON_OPT% %ADD_ICO% %ADD_PNG% %EXTRA% "%~dp0%ENTRY%"
if errorlevel 1 goto :build_fail

echo.
echo [4/4] Finishing...
rem If a folder named vlc_portable (libvlc.dll, libvlccore.dll, plugins) is next to this file, it is copied into the build.
if exist "vlc_portable\libvlc.dll" xcopy "vlc_portable" "%OUT_DIR%\dist\%APP_NAME%\" /E /I /Y >nul
if exist "%OUT_DIR%\build" rmdir /s /q "%OUT_DIR%\build"
if "%MAKE_ZIP%"=="1" powershell -NoProfile -Command "Compress-Archive -Path '%OUT_DIR%\dist\%APP_NAME%' -DestinationPath '%OUT_DIR%\dist\%APP_NAME%.zip' -Force"

echo.
echo ==================================================
echo  Build finished.
echo  Run : %OUT_DIR%\dist\%APP_NAME%\%APP_NAME%.exe
echo  Copy the whole %OUT_DIR%\dist\%APP_NAME% folder to move the program.
echo  Video playback needs VLC (same 64/32 bit as Python) installed on the PC.
echo ==================================================
goto :end

:no_python
echo [ERROR] Python was not found. Install Python 3.8+ and check "Add python.exe to PATH".
goto :end

:no_entry
echo [ERROR] %ENTRY% was not found. Put this file in the same folder as the program files.
goto :end

:no_outdir
echo [ERROR] Could not create or write to %OUT_DIR%. Run as administrator or change OUT_DIR at the top of this file.
goto :end

:pip_fail
echo [ERROR] Package installation failed. Check the internet connection and try again.
goto :end

:build_fail
echo [ERROR] Build failed. Read the messages above. Setting CONSOLE=1 helps when the exe closes right away.
goto :end

:end
echo.
pause
endlocal
