@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
if exist "%~dp0tg_sched_gui.vbs" (
    start "" wscript //nologo "%~dp0tg_sched_gui.vbs" %*
    exit /b 0
)
if defined TG_SCHED_PYTHON goto custom
start "" pythonw "%~dp0tg_sched_gui_qt.pyw" %*
exit /b 0
:custom
start "" "%TG_SCHED_PYTHON%" "%~dp0tg_sched_gui_qt.pyw" %*
exit /b 0
