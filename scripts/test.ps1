# Executa a suíte de testes (instala dependências de desenvolvimento se faltarem).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    & py -3.12 -m venv .venv
}
& $venvPython -m pip install --disable-pip-version-check -q -r requirements-dev.txt
& $venvPython -m pytest @args
exit $LASTEXITCODE
