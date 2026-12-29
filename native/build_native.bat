@echo off
cd /d "%~dp0"
where g++ >nul 2>&1 && goto mingw
set "VSW=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSW%" goto skip
set "VS="
for /f "usebackq delims=" %%i in (`"%VSW%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS goto skip
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul
cd /d "%~dp0"
cl /nologo /O2 /MT /EHsc /std:c++17 /utf-8 WistrsOverlay.cpp /Fe:WistrsOverlay.exe /link user32.lib gdi32.lib advapi32.lib /SUBSYSTEM:WINDOWS /MANIFEST:EMBED /MANIFESTUAC:"level='requireAdministrator' uiAccess='false'"
exit /b %errorlevel%
:mingw
windres app.rc app.o && g++ -std=c++17 -O2 -static -municode -mwindows WistrsOverlay.cpp app.o -o WistrsOverlay.exe -lgdi32 -ladvapi32
exit /b %errorlevel%
:skip
echo [INFO] Khong co trinh bien dich C++, dung WistrsOverlay.exe co san.
exit /b 0
