@echo off
rem Inicia o Nexus Play (cria o ambiente na primeira execucao).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1"
if errorlevel 1 pause
