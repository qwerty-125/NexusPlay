# Gera o instalador do Nexus Play para distribuição.
#
#   build_installer.bat                 gera instalador\dist\NexusPlay-Setup-x64.exe
#   build_installer.bat -Test           gera e roda os testes internos do instalador
#   build_installer.bat -RunUnitTests   roda antes a suíte de testes do projeto
#   build_installer.bat -AppUrl https://github.com/<usuario>/<repositorio>
#
# Funciona de qualquer pasta: os caminhos são relativos a este arquivo.
# Pré-requisitos (verificados abaixo): Python 3.12 e Inno Setup 6.6 ou mais novo.
param(
    [switch]$Test,
    [switch]$RunUnitTests,
    [string]$AppUrl = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$installer = $PSScriptRoot
$root = Split-Path -Parent $installer
$build = Join-Path $installer "build"
$dist = Join-Path $installer "dist"
$logs = Join-Path $installer "logs"
$venv = Join-Path $build "venv"
$python = Join-Path $venv "Scripts\python.exe"
$appOut = Join-Path $build "app"
$appDir = Join-Path $appOut "Nexus Play"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONDONTWRITEBYTECODE = "1"

New-Item -ItemType Directory -Force $build, $dist, $logs | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logFile = Join-Path $logs "build-$stamp.log"
Start-Transcript -Path $logFile | Out-Null

# Programas externos escrevem avisos no stderr; no Windows PowerShell 5.1 isso
# vira erro fatal com "Stop". Eles rodam com "Continue" e o resultado é conferido
# pelo código de saída.
function Invoke-Native([scriptblock]$Command, [string]$Failure) {
    $ErrorActionPreference = "Continue"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

function Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }

function Find-Python312 {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) { $candidates += , @("py", "-3.12") }
    if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += , @("python") }
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $extra = @($candidate | Select-Object -Skip 1)
        $ErrorActionPreference = "Continue"
        $version = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$version".Trim() -eq "3.12") { return , $candidate }
    }
    return $null
}

function Find-Iscc {
    $paths = @(
        (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }
    # A versão mínima (6.6) é conferida pelo próprio NexusPlay.iss ao compilar.
    return $paths | Select-Object -First 1
}

try {
    $version = [regex]::Match((Get-Content -Raw -Encoding UTF8 (Join-Path $root "nexus_play\__init__.py")),
        '__version__\s*=\s*"([^"]+)"').Groups[1].Value
    if (-not $version) { throw "Versão não encontrada em nexus_play\__init__.py." }
    Write-Host "Nexus Play $version — gerando o instalador" -ForegroundColor Green
    Write-Host "Projeto: $root"

    Step "Pré-requisitos"
    $iscc = Find-Iscc
    if (-not $iscc) {
        throw ("Inno Setup 6 não encontrado (é preciso a versão 6.6 ou mais nova). Instale a versão gratuita em " +
            "https://jrsoftware.org/isdl.php e rode este script de novo.")
    }
    Write-Host "Inno Setup: $iscc"
    if (-not (Test-Path $python)) {
        $base = Find-Python312
        if (-not $base) {
            throw ("Python 3.12 (64 bits) não encontrado. Instale-o em https://www.python.org/downloads/ " +
                "(marque 'Add python.exe to PATH') e rode este script de novo.")
        }
        Write-Host "Criando o ambiente de build em $venv ..."
        $exe = $base[0]
        $baseArgs = @($base | Select-Object -Skip 1)
        Invoke-Native { & $exe @baseArgs -m venv $venv } "Falha ao criar o ambiente de build."
    }
    $bits = (& $python -c "import struct; print(struct.calcsize('P') * 8)").Trim()
    if ($bits -ne "64") { throw "O Python do ambiente de build precisa ser de 64 bits." }
    Write-Host "Python: $(& $python --version)"
    Invoke-Native { & $python -m pip install --disable-pip-version-check -q -r (Join-Path $installer "requirements-build.txt") } `
        "Falha ao instalar as dependências de build (é preciso internet na primeira vez)."

    if ($RunUnitTests) {
        Step "Testes do projeto"
        Invoke-Native { & $python -m pip install --disable-pip-version-check -q "pytest>=8" "pytest-qt>=4.4" } `
            "Falha ao instalar o pytest."
        $env:QT_QPA_PLATFORM = "offscreen"
        Push-Location $root
        try {
            Invoke-Native { & $python -m pytest -q -p no:cacheprovider tests } "Os testes falharam; o build foi interrompido."
        } finally {
            Pop-Location
            Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
        }
    }

    Step "Licenças de terceiros"
    Invoke-Native { & $python (Join-Path $installer "scripts\collect_licenses.py") } "Falha ao copiar as licenças."

    Step "Imagens do assistente"
    $wizard = Join-Path $build "wizard"
    Invoke-Native { & $python (Join-Path $installer "scripts\make_wizard_images.py") $wizard } "Falha ao gerar as imagens."
    $icon = Join-Path $root "resources\nexus.ico"
    if (-not (Test-Path $icon)) {
        Invoke-Native { & $python (Join-Path $root "scripts\make_icon.py") $icon } "Falha ao gerar o ícone."
    }

    Step "Programa (PyInstaller)"
    foreach ($old in @($appOut, (Join-Path $build "pyinstaller"))) {
        if (Test-Path $old) { Remove-Item -Recurse -Force $old }
    }
    Push-Location $root
    try {
        Invoke-Native { & $python -m PyInstaller --noconfirm --clean --log-level WARN `
            --distpath $appOut --workpath (Join-Path $build "pyinstaller") `
            (Join-Path $installer "config\nexus_play.spec") } "O PyInstaller falhou."
    } finally { Pop-Location }
    if (-not (Test-Path (Join-Path $appDir "Nexus Play.exe"))) { throw "O executável não foi gerado." }

    Step "Verificação do pacote (privacidade e componentes)"
    Invoke-Native { & $python (Join-Path $installer "scripts\check_package.py") $appDir } `
        "O pacote não passou na verificação; o instalador não foi gerado."

    Step "Instalador (Inno Setup)"
    $iss = Join-Path $installer "config\NexusPlay.iss"
    $defines = @("/DAppVersion=$version", "/DAppSource=$appDir", "/DWizardDir=$wizard", "/DOutputDir=$dist")
    if ($AppUrl) { $defines += "/DAppUrl=$($AppUrl.TrimEnd('/'))" }
    Invoke-Native { & $iscc /Q @defines $iss } "O Inno Setup falhou."
    $setup = Join-Path $dist "NexusPlay-Setup-x64.exe"
    if (-not (Test-Path $setup)) { throw "O instalador não foi gerado." }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($setup)
    try { $hash = -join ($sha.ComputeHash($stream) | ForEach-Object { $_.ToString("X2") }) }
    finally { $stream.Dispose(); $sha.Dispose() }
    "$hash  NexusPlay-Setup-x64.exe" | Set-Content -Encoding ASCII (Join-Path $dist "NexusPlay-Setup-x64.exe.sha256")
    $sizeMb = [math]::Round((Get-Item $setup).Length / 1MB, 1)

    if ($Test) {
        Step "Testes internos do instalador"
        $testDir = Join-Path $build "teste"
        foreach ($variant in @(@{ Version = $version; Out = "atual" }, @{ Version = "99.0.0"; Out = "atualizacao" })) {
            Invoke-Native { & $iscc /Q "/DTestBuild=1" "/DAppVersion=$($variant.Version)" "/DAppSource=$appDir" `
                "/DWizardDir=$wizard" "/DOutputDir=$(Join-Path $testDir $variant.Out)" $iss } "Falha ao gerar o instalador de teste."
        }
        & (Join-Path $installer "scripts\test_installer.ps1") -Python $python -AppDir $appDir `
            -Setup (Join-Path $testDir "atual\NexusPlay-Setup-x64-TESTE.exe") `
            -UpgradeSetup (Join-Path $testDir "atualizacao\NexusPlay-Setup-x64-TESTE.exe") -Version $version
        if ($LASTEXITCODE -ne 0) { throw "Os testes internos do instalador falharam." }
    }

    Write-Host "`nPronto." -ForegroundColor Green
    Write-Host "Instalador: $setup ($sizeMb MB)"
    Write-Host "SHA-256:    $hash"
    Write-Host "Log:        $logFile"
    $exitCode = 0
} catch {
    Write-Host "`nERRO: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Detalhes no log: $logFile"
    $exitCode = 1
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
