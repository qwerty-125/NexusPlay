# Testes internos do instalador (chamado por build_installer.ps1 -Test).
#
# Usa a variante de teste do instalador ("Nexus Play (teste interno)", outro
# AppId), instalada numa pasta temporária e com um perfil de usuário falso
# (LOCALAPPDATA/APPDATA apontando para a pasta temporária). Assim a instalação
# real do Nexus Play e os dados reais deste computador nunca são tocados.
param(
    [Parameter(Mandatory)] [string]$Python,
    [Parameter(Mandatory)] [string]$AppDir,
    [Parameter(Mandatory)] [string]$Setup,
    [Parameter(Mandatory)] [string]$UpgradeSetup,
    [Parameter(Mandatory)] [string]$Version
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$installer = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $installer "logs"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$work = Join-Path ([IO.Path]::GetTempPath()) "NexusPlay-teste-$stamp"
$local = Join-Path $work "perfil\Local"
$roaming = Join-Path $work "perfil\Roaming"
$dataDir = Join-Path $local "Nexus Play"
$legacyDir = Join-Path $roaming "NexusPlay"
$installDir = Join-Path $work "programa"
$appName = "Nexus Play (teste interno)"
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{0F5C1B7E-3D2A-4E7B-9C61-7A4D2B9E8F10}_is1"
$startMenuLink = Join-Path ([Environment]::GetFolderPath("Programs")) "$appName.lnk"
$desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "$appName.lnk"
$testData = Join-Path $PSScriptRoot "test_data.py"
$report = New-Object System.Collections.Generic.List[string]
$failures = 0
$savedEnv = @{ LOCALAPPDATA = $env:LOCALAPPDATA; APPDATA = $env:APPDATA; NEXUS_PLAY_HOME = $env:NEXUS_PLAY_HOME }

Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class NexusTestWin {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdc, uint flags);
}
"@
[void][NexusTestWin]::SetProcessDPIAware()

function Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    $line = "{0}  {1}{2}" -f ($(if ($Ok) { "[OK]   " } else { "[FALHA]" }), $Name, $(if ($Detail) { " — $Detail" } else { "" }))
    $script:report.Add($line)
    Write-Host $line -ForegroundColor $(if ($Ok) { "Green" } else { "Red" })
    if (-not $Ok) { $script:failures++ }
}

function Invoke-Py([string[]]$Arguments) {
    $ErrorActionPreference = "Continue"
    $output = & $Python @Arguments 2>&1 | Out-String
    return @{ Ok = ($LASTEXITCODE -eq 0); Text = $output.Trim() }
}

function Save-WindowImage([System.Diagnostics.Process]$Process, [string]$Target) {
    for ($i = 0; $i -lt 20 -and $Process.MainWindowHandle -eq [IntPtr]::Zero; $i++) {
        Start-Sleep -Milliseconds 250
        $Process.Refresh()
    }
    $handle = $Process.MainWindowHandle
    if ($handle -eq [IntPtr]::Zero) { return $false }
    Start-Sleep -Milliseconds 1500                     # deixa as capas e animações terminarem
    $rect = New-Object NexusTestWin+RECT
    [void][NexusTestWin]::GetWindowRect($handle, [ref]$rect)
    $width = $rect.Right - $rect.Left; $height = $rect.Bottom - $rect.Top
    if ($width -le 0 -or $height -le 0) { return $false }
    $bitmap = New-Object System.Drawing.Bitmap $width, $height
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $hdc = $graphics.GetHdc()
    $ok = [NexusTestWin]::PrintWindow($handle, $hdc, 2)
    $graphics.ReleaseHdc($hdc); $graphics.Dispose()
    if ($ok) { $bitmap.Save($Target, [System.Drawing.Imaging.ImageFormat]::Png) }
    $bitmap.Dispose()
    return $ok
}

# Abre o app, espera a janela ficar pronta (linha do log), opcionalmente
# fotografa a janela e fecha o processo.
function Test-AppRun([string]$Exe, [string]$DataRoot, [string]$Label, [string]$Image = "") {
    $log = Join-Path $DataRoot "logs\nexus.log"
    $skip = if (Test-Path $log) { @(Get-Content -Encoding UTF8 $log).Count } else { 0 }
    $process = Start-Process -FilePath $Exe -WorkingDirectory (Split-Path $Exe) -PassThru
    $deadline = (Get-Date).AddSeconds(90)
    $lines = @()
    do {
        Start-Sleep -Milliseconds 500
        if (Test-Path $log) { $lines = @(Get-Content -Encoding UTF8 $log | Select-Object -Skip $skip) }
        $ready = [bool]($lines -match "Janela pronta")
    } until ($ready -or $process.HasExited -or (Get-Date) -gt $deadline)
    $imageOk = $false
    if ($ready -and $Image) { $imageOk = Save-WindowImage $process $Image }
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force; [void]$process.WaitForExit(15000) }
    Start-Sleep -Milliseconds 500
    $errors = @($lines | Where-Object { $_ -match "\b(ERROR|CRITICAL)\b" })
    Check "$Label abre e mostra a janela" $ready $(if ($ready) { ($lines -match "Janela pronta" | Select-Object -First 1) -replace "^.*Janela", "Janela" } else { "não ficou pronto em 90 s" })
    Check "$Label sem erros no log" ($errors.Count -eq 0) ($errors | Select-Object -First 2 | Out-String).Trim()
    if ($Image) { Check "$Label janela capturada" $imageOk $(if ($imageOk) { Split-Path -Leaf $Image } else { "" }) }
    return $lines
}

function Install([string]$Installer, [string]$Label, [string[]]$Extra = @()) {
    $arguments = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$installDir`"",
                   "/LOG=`"$(Join-Path $work "instalacao-$Label.log")`"") + $Extra
    $process = Start-Process -FilePath $Installer -ArgumentList $arguments -Wait -PassThru
    Check "Instalação ($Label) concluída" ($process.ExitCode -eq 0) "código $($process.ExitCode)"
}

function Uninstall([string]$Label, [string[]]$Extra = @()) {
    $exe = Join-Path $installDir "unins000.exe"
    if (-not (Test-Path $exe)) { Check "Desinstalador presente ($Label)" $false; return }
    $arguments = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") + $Extra
    $process = Start-Process -FilePath $exe -ArgumentList $arguments -Wait -PassThru
    $deadline = (Get-Date).AddSeconds(90)
    while (((Test-Path $uninstallKey) -or (Test-Path $exe)) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    Check "Desinstalação ($Label) concluída" ($process.ExitCode -eq 0 -and -not (Test-Path $uninstallKey)) "código $($process.ExitCode)"
}

function Link-Target([string]$Path) {
    if (-not (Test-Path $Path)) { return "" }
    return (New-Object -ComObject WScript.Shell).CreateShortcut($Path).TargetPath
}

try {
    if (Test-Path $uninstallKey) { throw "A variante de teste já está instalada; desinstale-a antes ($uninstallKey)." }
    New-Item -ItemType Directory -Force $local, $roaming, $logs | Out-Null
    $env:LOCALAPPDATA = $local
    $env:APPDATA = $roaming
    Remove-Item Env:NEXUS_PLAY_HOME -ErrorAction SilentlyContinue
    Write-Host "Pasta temporária dos testes: $work"

    # 1) Programa gerado, antes de instalar: primeira execução num perfil novo.
    $exe = Join-Path $AppDir "Nexus Play.exe"
    $lines = Test-AppRun $exe $dataDir "Pacote gerado" (Join-Path $logs "teste-$stamp-primeira-execucao.png")
    Check "Dados criados em %LOCALAPPDATA%\Nexus Play" (Test-Path (Join-Path $dataDir "nexus.db")) $dataDir
    $clean = Invoke-Py @($testData, "clean", $dataDir)
    Check "Instalação zerada (banco novo, biblioteca vazia, configurações padrão)" $clean.Ok $clean.Text
    Check "Nenhum dado gravado na pasta do programa" (-not (Get-ChildItem $AppDir -Recurse -Include *.db, *.log, dados -ErrorAction SilentlyContinue))
    Remove-Item -Recurse -Force $dataDir

    # 2) Instalação.
    Install $Setup "nova" @("/TASKS=desktopicon")
    $installedExe = Join-Path $installDir "Nexus Play.exe"
    Check "Programa copiado para a pasta escolhida" (Test-Path $installedExe) $installDir
    Check "Licenças instaladas" ((Get-ChildItem (Join-Path $installDir "licencas") -Filter *.txt -ErrorAction SilentlyContinue).Count -ge 9)
    Check "Atalho no Menu Iniciar" ((Link-Target $startMenuLink) -eq $installedExe) $startMenuLink
    Check "Atalho na área de trabalho (opcional, marcado)" ((Link-Target $desktopLink) -eq $installedExe) $desktopLink
    $entry = Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue
    Check "Registrado em Aplicativos instalados" ($null -ne $entry -and $entry.DisplayName -eq $appName -and
        $entry.DisplayVersion -eq $Version -and $entry.Publisher -eq "Nexus Play" -and
        "$($entry.DisplayIcon)" -like "*Nexus Play.exe*" -and "$($entry.UninstallString)" -like "*unins000.exe*") `
        $(if ($entry) { "$($entry.DisplayName) $($entry.DisplayVersion), $($entry.Publisher)" } else { "chave ausente" })

    # 3) Primeira execução do programa instalado.
    [void](Test-AppRun $installedExe $dataDir "Programa instalado" (Join-Path $logs "teste-$stamp-instalado.png"))
    $clean = Invoke-Py @($testData, "clean", $dataDir)
    Check "Primeira execução instalada começa zerada" $clean.Ok $clean.Text
    Check "Pasta do programa sem dados do usuário" (-not (Get-ChildItem $installDir -Recurse -Include *.db, *.log, dados -ErrorAction SilentlyContinue))

    # 4) Usuário com dados.
    $seed = Invoke-Py @($testData, "seed", $dataDir)
    Check "Dados de usuário simulados" $seed.Ok $seed.Text
    [void](Test-AppRun $installedExe $dataDir "Programa com dados")
    $kept = Invoke-Py @($testData, "check-seed", $dataDir)
    Check "Dados intactos depois de usar o app" $kept.Ok $kept.Text

    # 5) Atualização para uma versão mais nova.
    Install $UpgradeSetup "atualizacao"
    $entry = Get-ItemProperty $uninstallKey -ErrorAction SilentlyContinue
    Check "Atualização registrada (versão 99.0.0, uma só entrada)" ($entry.DisplayVersion -eq "99.0.0")
    $kept = Invoke-Py @($testData, "check-seed", $dataDir)
    Check "Atualização preservou os dados" $kept.Ok $kept.Text
    [void](Test-AppRun $installedExe $dataDir "Programa atualizado")
    $kept = Invoke-Py @($testData, "check-seed", $dataDir)
    Check "Dados intactos depois de abrir a versão atualizada" $kept.Ok $kept.Text

    # 6) Desinstalação normal: remove o programa, mantém os dados.
    Uninstall "normal"
    Check "Arquivos do programa removidos" (-not (Test-Path $installedExe) -and -not (Test-Path (Join-Path $installDir "_internal")))
    Check "Atalhos removidos" (-not (Test-Path $startMenuLink) -and -not (Test-Path $desktopLink))
    $kept = Invoke-Py @($testData, "check-seed", $dataDir)
    Check "Desinstalação manteve os dados do usuário" $kept.Ok $kept.Text

    # 7) Dados de uma versão anterior (%APPDATA%\NexusPlay) continuam sendo usados.
    Move-Item $dataDir $legacyDir
    Install $Setup "reinstalacao"
    $lines = Test-AppRun $installedExe $legacyDir "Programa com dados antigos"
    Check "Usa a pasta de dados antiga sem mover nada" ([bool]($lines -match [regex]::Escape($legacyDir)) -and
        -not (Test-Path (Join-Path $dataDir "nexus.db")))
    $kept = Invoke-Py @($testData, "check-seed", $legacyDir)
    Check "Dados antigos intactos" $kept.Ok $kept.Text

    # 8) Desinstalação com remoção dos dados (escolha explícita do usuário).
    New-Item -ItemType Directory -Force $dataDir | Out-Null
    Uninstall "com remoção dos dados" @("/REMOVERDADOS")
    Check "Dados removidos só quando pedido" (-not (Test-Path $legacyDir) -and -not (Test-Path $dataDir))
    Check "Programa removido" (-not (Test-Path $installedExe))
} catch {
    Check "Execução dos testes" $false $_.Exception.Message
} finally {
    # Garante que nada da variante de teste fique no computador.
    if (Test-Path (Join-Path $installDir "unins000.exe")) {
        Start-Process (Join-Path $installDir "unins000.exe") -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait
        Start-Sleep -Seconds 3
    }
    foreach ($link in @($startMenuLink, $desktopLink)) { if (Test-Path $link) { Remove-Item -Force $link } }
    if (Test-Path $uninstallKey) { Remove-Item -Force $uninstallKey }
    foreach ($name in $savedEnv.Keys) { Set-Item "Env:$name" -Value $savedEnv[$name] -ErrorAction SilentlyContinue }
    if ($null -eq $savedEnv.NEXUS_PLAY_HOME) { Remove-Item Env:NEXUS_PLAY_HOME -ErrorAction SilentlyContinue }
    $reportFile = Join-Path $logs "teste-$stamp.txt"
    $header = "Testes internos do instalador — Nexus Play $Version — $(Get-Date -Format 'dd/MM/yyyy HH:mm')"
    @($header, "") + $report + @("", "$($report.Count - $failures) de $($report.Count) verificações passaram.") |
        Set-Content -Encoding UTF8 $reportFile
    if ($failures -eq 0) { Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue }
    else { Write-Host "Arquivos dos testes mantidos para análise: $work" -ForegroundColor Yellow }
    Write-Host "`n$($report.Count - $failures) de $($report.Count) verificações passaram. Relatório: $reportFile"
}
exit $(if ($failures -eq 0) { 0 } else { 1 })
