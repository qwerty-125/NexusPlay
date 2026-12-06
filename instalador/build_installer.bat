@echo off
rem Gera o instalador do Nexus Play (instalador\dist\NexusPlay-Setup-x64.exe).
rem Opcoes: -Test (testes internos do instalador), -RunUnitTests, -AppUrl <link do GitHub>
setlocal
rem Evita que modulos do PowerShell 7 (quando o .bat e chamado de dentro dele) quebrem o PowerShell 5.1.
set "PSModulePath="
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_installer.ps1" %*
set "CODE=%ERRORLEVEL%"
if "%NEXUS_NO_PAUSE%"=="" pause
exit /b %CODE%
