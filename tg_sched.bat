@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
if defined TG_SCHED_PYTHON goto custom
python tg_sched.py %*
exit /b %errorlevel%
:custom
"%TG_SCHED_PYTHON%" tg_sched.py %*
exit /b %errorlevel%
