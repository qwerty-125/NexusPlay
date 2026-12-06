# Inicia o Nexus Play a partir do código-fonte.
# Na primeira execução cria o ambiente virtual (.venv) com Python 3.12
# e instala as dependências de requirements.txt.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "Criando ambiente virtual com Python 3.12..."
    & py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 não encontrado. Instale em https://www.python.org/downloads/" }
    & $venvPython -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar dependências." }
}

$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
Start-Process -FilePath $pythonw -ArgumentList "-m", "nexus_play" -WorkingDirectory $root
