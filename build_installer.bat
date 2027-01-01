@echo off
setlocal
cd /d "%~dp0"

rem ===== Usage: build_installer.bat [version]   example: build_installer.bat 1.0.1 =====
set "APP_NAME=knode_viewer"
set "VERSION=%~1"
if "%VERSION%"=="" set "VERSION=1.0.0"

echo ==================================================
echo  %APP_NAME% installer build (Inno Setup)
echo ==================================================

set "BUILD_DIR=C:\knode_viewer_build\dist\%APP_NAME%"
if not exist "%BUILD_DIR%\%APP_NAME%.exe" set "BUILD_DIR=%USERPROFILE%\knode_viewer_build\dist\%APP_NAME%"
if not exist "%BUILD_DIR%\%APP_NAME%.exe" goto :no_build

rem If Inno Setup is installed in an unusual place, write the full path of ISCC.exe here
set "ISCC_MANUAL="

set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
if "%ISCC%"=="" for /f "delims=" %%P in ('where iscc.exe 2^>nul') do set "ISCC=%%P"
if not "%ISCC_MANUAL%"=="" set "ISCC=%ISCC_MANUAL%"
if not "%ISCC%"=="" if not exist "%ISCC%" set "ISCC="
if "%ISCC%"=="" goto :no_inno
if not exist "knode_viewer.iss" goto :no_iss

for %%I in ("%BUILD_DIR%\..\..") do set "ROOT=%%~fI"
set "INST_DIR=%ROOT%\installer"

echo Compiler     : %ISCC%
echo Build folder : %BUILD_DIR%
echo Version      : %VERSION%
echo Output folder: %INST_DIR%
echo.

"%ISCC%" "/DBuildDir=%BUILD_DIR%" "/DMyAppVersion=%VERSION%" "/O%INST_DIR%" "knode_viewer.iss"
if errorlevel 1 goto :fail

echo.
echo ==================================================
echo  Done.
echo  Installer: %INST_DIR%\%APP_NAME%_setup_%VERSION%.exe
echo ==================================================
goto :end

:no_build
echo [ERROR] %APP_NAME%.exe build was not found. Run "build_exe(one-dir).bat" first.
goto :end

:no_inno
echo [ERROR] Inno Setup (ISCC.exe) was not found. Install Inno Setup 6 or 7 from https://jrsoftware.org/isdl.php and run this file again.
echo         If it is already installed, put the full path of ISCC.exe in ISCC_MANUAL at the top of this file.
goto :end

:no_iss
echo [ERROR] knode_viewer.iss was not found. Put it in the same folder as this file.
goto :end

:fail
echo [ERROR] Installer build failed. Read the messages above.
goto :end

:end
echo.
pause
endlocal
