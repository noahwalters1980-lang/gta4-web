@echo off
rem GTA IV on the Web
rem One double-click. Downloads the build, unpacks it to your Desktop, finds
rem your own GTA IV disc image and Title Update 8, then opens the game.
setlocal EnableExtensions
title GTA IV on the Web
set "BASE={{BASE}}"
set "DESKTOP=%USERPROFILE%\Desktop"
if defined OneDrive if exist "%OneDrive%\Desktop" set "DESKTOP=%OneDrive%\Desktop"
set "DEST=%DESKTOP%\GTA IV on the Web"
set "ZIP=%TEMP%\gta4-web.zip"
set "WORK=%TEMP%\gta4-web-unzip"
set "PYEXE="

echo.
echo   GTA IV on the Web
echo   =================
echo.

rem Python 3 runs the small local server the game page needs. The full path to
rem python.exe is kept, because it usually has spaces in it. The Store's
rem python.exe is only a stub and fails the -c run below.
where py >nul 2>nul
if errorlevel 1 goto trypython
py -3 -c "import sys" >nul 2>nul
if errorlevel 1 goto trypython
for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)"') do set "PYEXE=%%P"
goto havepython

:trypython
where python >nul 2>nul
if errorlevel 1 goto havepython
python -c "import sys" >nul 2>nul
if errorlevel 1 goto havepython
for /f "delims=" %%P in ('python -c "import sys;print(sys.executable)"') do set "PYEXE=%%P"

:havepython
rem (no Python yet is fine: a private copy is fetched once the game is in place)

rem An older copy on this PC is updated in place: its game-files folder stays.
set "EXISTING="
if exist "%DEST%\web\build\link\gta4.wasm" if exist "%DEST%\play.py" set "EXISTING=1"

echo Downloading the game (about 35 MB)...
echo.
if exist "%ZIP%" del /q "%ZIP%" >nul 2>nul
where curl.exe >nul 2>nul
if errorlevel 1 goto curlfallback
curl.exe -L --fail --retry 3 --progress-bar -o "%ZIP%" "%BASE%/download"
if errorlevel 1 goto failed
goto unpack

:curlfallback
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -Uri '%BASE%/download' -OutFile '%ZIP%' } catch { exit 1 }"
if errorlevel 1 goto failed

:unpack
for %%F in ("%ZIP%") do if %%~zF LSS 20000000 goto failed
echo.
echo Unpacking...
if exist "%WORK%" rd /s /q "%WORK%" >nul 2>nul
md "%WORK%" >nul 2>nul
tar.exe -xf "%ZIP%" -C "%WORK%" >nul 2>nul
if errorlevel 1 powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%ZIP%' -DestinationPath '%WORK%' -Force" >nul 2>nul
if errorlevel 1 goto failed

set "SRC="
for /d %%D in ("%WORK%\gta4-web-*") do set "SRC=%%D"
if not defined SRC goto failed
if not exist "%SRC%\web\build\link\gta4.wasm" goto failed

if exist "%DESKTOP%" goto havedesktop
md "%DESKTOP%" >nul 2>nul
:havedesktop
if defined EXISTING goto refresh
if exist "%DEST%" rd /s /q "%DEST%" >nul 2>nul
move "%SRC%" "%DEST%" >nul 2>nul
if exist "%DEST%\web\build\link\gta4.wasm" goto ready
if exist "%DEST%" rd /s /q "%DEST%" >nul 2>nul
xcopy "%SRC%" "%DEST%\" /e /i /h /y /q >nul
if not exist "%DEST%\web\build\link\gta4.wasm" goto failed
echo Saved to: %DEST%

:refresh
rem (the new files over the old ones, but not game-files: your disc and saves stay)
echo Updating the game files. Your game-files folder is kept.
for /d %%D in ("%SRC%\*") do (
  if /i not "%%~nxD"=="game-files" if /i not "%%~nxD"=="python" xcopy "%%D" "%DEST%\%%~nxD\" /e /i /h /y /q >nul
)
for %%F in ("%SRC%\*") do xcopy "%%F" "%DEST%\" /h /y /q >nul
if not exist "%DEST%\web\build\link\gta4.wasm" goto failed
if exist "%WORK%" rd /s /q "%WORK%" >nul 2>nul
if exist "%ZIP%" del /q "%ZIP%" >nul 2>nul
echo Updated in: %DEST%

:ready
if defined PYEXE goto haspython
call :getpython
:haspython
if not defined PYEXE goto nopython
rem Your own game files: looked for where people normally keep them, and
rem unblocked, because files out of a downloaded zip keep Windows' warning.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d='%DEST%\game-files'; New-Item -ItemType Directory -Force -Path $d | Out-Null; $h=@($env:USERPROFILE+'\Downloads',$env:USERPROFILE+'\Desktop',$env:USERPROFILE+'\Documents',$env:USERPROFILE+'\Movies'); $f=@(Get-ChildItem -LiteralPath $h -Filter *.iso -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Length -ge 6GB } | Select-Object -First 1); $z=@(Get-ChildItem -LiteralPath $h -Filter *.zip -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Length -ge 6GB } | Select-Object -First 1); $u=@(Get-ChildItem -LiteralPath $h -Filter TU_1A581VI* -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1); if ($f) { Write-Host ('Disc image:    ' + $f[0].FullName) } elseif ($z) { Write-Host ('Disc image:    ' + $z[0].FullName + ' (a zip: the launcher unzips it)') } else { Write-Host 'Disc image:    not found by name yet: keep it in any folder (the launcher searches everywhere)' }; if ($u) { Copy-Item -LiteralPath $u[0].FullName -Destination $d -Force; Write-Host ('Title Update:  ' + $u[0].FullName) } else { Write-Host 'Title Update:  not found by name yet: keep it in any folder' }; Get-ChildItem -LiteralPath '%DEST%' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue"
echo.
echo Setting up the Play button on the website...
if exist "%DEST%\bridge.py" del /q "%DEST%\bridge.py" >nul 2>nul
where curl.exe >nul 2>nul
if errorlevel 1 goto bridgefallback
curl.exe -L --fail --retry 3 -s -o "%DEST%\bridge.py" "%BASE%/install/bridge.py"
goto bridgestart

:bridgefallback
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -Uri '%BASE%/install/bridge.py' -OutFile '%DEST%\bridge.py' } catch { exit 1 }"

:bridgestart
if not exist "%DEST%\bridge.py" goto nobridge
cd /d "%DEST%"
"%PYEXE%" "%DEST%\bridge.py" --install
if errorlevel 1 goto nobridge
rem (the downloaded zip is not needed again)
if exist "%ZIP%" del /q "%ZIP%" >nul 2>nul
if exist "%WORK%" rd /s /q "%WORK%" >nul 2>nul
echo.
echo Opening the game. The first start installs it: a few minutes.
call :openbrowser "%BASE%/#play"
exit /b 0

:nobridge
echo.
echo The Play button could not be set up. Starting the game directly.
"%PYEXE%" "%DEST%\play.py"
pause
exit /b 0

:failed
echo.
echo Something went wrong. Check your connection and run this file again.
pause
exit /b 1

:nopython
echo.
echo Python 3 could not be set up on this PC.
start "" "https://www.python.org/downloads/windows/"
echo Install it, tick "Add python.exe to PATH", then run this file again.
pause
exit /b 1

:getpython
rem A private copy of Python, so nothing has to be installed by hand. It goes
rem in the game folder and the helper uses it from there.
echo.
echo Getting a private copy of Python (about 11 MB)...
set "PYDIR=%DEST%\python"
set "PYZIP=%TEMP%\python-embed.zip"
if exist "%PYZIP%" del /q "%PYZIP%" >nul 2>nul
where curl.exe >nul 2>nul
if errorlevel 1 goto pyfallback
curl.exe -L --fail --retry 3 -s -o "%PYZIP%" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
goto pyunzip

:pyfallback
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -OutFile '%PYZIP%' } catch { exit 1 }"

:pyunzip
if not exist "%PYZIP%" goto :eof
if exist "%PYDIR%" rd /s /q "%PYDIR%" >nul 2>nul
md "%PYDIR%" >nul 2>nul
tar.exe -xf "%PYZIP%" -C "%PYDIR%" >nul 2>nul
if exist "%PYDIR%\python.exe" goto pyset
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%PYZIP%' -DestinationPath '%PYDIR%' -Force" >nul 2>nul
if not exist "%PYDIR%\python.exe" goto :eof

:pyset
"%PYDIR%\python.exe" -c "import sys" >nul 2>nul
if errorlevel 1 goto :eof
set "PYEXE=%PYDIR%\python.exe"
goto :eof

:openbrowser
rem (the game runs in Chrome or Edge: open one of them when it is installed)
set "SITEURL=%~1"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if exist "%CHROME%" goto openchrome
set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if exist "%CHROME%" goto openchrome
set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if exist "%CHROME%" goto openchrome
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" goto openedge
set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" goto openedge
start "" "%SITEURL%"
goto :eof

:openchrome
start "" "%CHROME%" "%SITEURL%"
goto :eof

:openedge
start "" "%EDGE%" "%SITEURL%"
goto :eof
