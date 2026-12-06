; Instalador do Nexus Play (Inno Setup 6.6 ou mais novo).
;
; Não compile este arquivo diretamente: use instalador\build_installer.bat, que
; gera antes o programa (PyInstaller), as imagens do assistente e as licenças.
;
; - Instala só para o usuário atual, sem pedir administrador.
; - Os dados do usuário (%LOCALAPPDATA%\Nexus Play: biblioteca, configurações,
;   imagens, backups, logs) nunca ficam na pasta do programa e não são apagados
;   numa atualização. Na desinstalação, apagar os dados é uma escolha explícita,
;   com confirmação.
; - O AppId abaixo identifica o programa no Windows: NUNCA o altere, ou as
;   próximas versões deixarão de atualizar a instalação existente.

#if Ver < EncodeVer(6, 6, 0)
  #error É preciso o Inno Setup 6.6 ou mais novo (https://jrsoftware.org/isdl.php).
#endif

#ifndef AppVersion
  #define AppVersion "1.0.1"
#endif
#ifndef AppSource
  #define AppSource "..\build\app\Nexus Play"
#endif
#ifndef WizardDir
  #define WizardDir "..\build\wizard"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
; Link do repositório (opcional): aparece em "Aplicativos instalados" do Windows.
; Ex.: build_installer.bat -AppUrl https://github.com/<usuario>/<repositorio>
#ifndef AppUrl
  #define AppUrl ""
#endif

#define AppExe "Nexus Play.exe"

#ifdef TestBuild
  ; Variante usada só pelos testes internos (scripts\test_installer.ps1): outra
  ; identidade, para nunca tocar numa instalação real do Nexus Play.
  #define AppName "Nexus Play (teste interno)"
  #define AppGuid "0F5C1B7E-3D2A-4E7B-9C61-7A4D2B9E8F10"
  #define OutputName "NexusPlay-Setup-x64-TESTE"
#else
  #define AppName "Nexus Play"
  #define AppGuid "6B3C2E51-9A4F-4C8E-B1D7-3F0A5E2C9D41"
  #define OutputName "NexusPlay-Setup-x64"
#endif

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Nexus Play
AppCopyright=Nexus Play
#if AppUrl != ""
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
#endif
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Nexus Play
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=Instalador do Nexus Play {#AppVersion} (x64)
VersionInfoCompany=Nexus Play
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableDirPage=auto
DisableReadyPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 1809 ou mais novo (mínimo do Qt 6); feito e testado para o Windows 11.
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile=..\..\resources\nexus.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern dark
WizardImageFile={#WizardDir}\wizard-164x314.bmp,{#WizardDir}\wizard-192x386.bmp,{#WizardDir}\wizard-246x459.bmp,{#WizardDir}\wizard-273x556.bmp,{#WizardDir}\wizard-328x604.bmp,{#WizardDir}\wizard-355x700.bmp,{#WizardDir}\wizard-410x797.bmp
WizardSmallImageFile={#WizardDir}\wizard-small-55x55.png,{#WizardDir}\wizard-small-64x68.png,{#WizardDir}\wizard-small-83x80.png,{#WizardDir}\wizard-small-92x97.png,{#WizardDir}\wizard-small-110x106.png,{#WizardDir}\wizard-small-119x123.png,{#WizardDir}\wizard-small-138x140.png
; Fecha o Nexus Play aberto antes de trocar os arquivos (Gerenciador de Reinicialização
; do Windows); o mutex é criado pelo próprio app enquanto está aberto.
CloseApplications=yes
RestartApplications=no
AppMutex=NexusPlayRunning
SetupMutex=NexusPlaySetupMutex

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
ptbr.WelcomeLabel2=Este assistente vai instalar o [name/ver] no seu computador.%n%nSe uma versão anterior já estiver instalada, ela será atualizada e sua biblioteca, seus favoritos, seus jogos fixados e suas configurações serão mantidos.%n%nRecomendamos fechar o Nexus Play antes de continuar.

[CustomMessages]
ptbr.ShortcutsGroup=Atalhos:
ptbr.DesktopIcon=Criar um atalho na área de trabalho
ptbr.LaunchApp=Abrir o Nexus Play
ptbr.NewerInstalled=Uma versão mais nova do Nexus Play (%1) já está instalada.%n%nInstalar a versão %2 por cima dela pode impedir que a biblioteca atual seja aberta.%n%nDeseja continuar mesmo assim?
ptbr.RemoveDataAsk=Deseja também apagar os seus dados do Nexus Play?%n%nIsso inclui a biblioteca de jogos, favoritos, itens fixados, configurações, capas, backups e logs:%n%1%n%nEscolha "Não" para mantê-los (recomendado). Assim, ao instalar o Nexus Play de novo, tudo continua como estava. Os seus jogos, o Minecraft e os outros programas não são afetados em nenhum caso.
ptbr.RemoveDataConfirm=Tem certeza? Os dados do Nexus Play serão apagados permanentemente e não poderão ser recuperados.
ptbr.RemoveDataFailed=Não foi possível apagar todos os dados. Você pode apagar a pasta manualmente:%n%1

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:ShortcutsGroup}"

[InstallDelete]
; Bibliotecas da versão anterior (podem não existir mais na nova).
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licencas"

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\licenses\*"; DestDir: "{app}\licencas"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "Launcher de jogos"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "Launcher de jogos"; Tasks: desktopicon

[Registry]
; "Iniciar com o Windows" é ligado pelo próprio app; ao desinstalar, a entrada é removida.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "NexusPlay"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"; ValueType: none; ValueName: "NexusPlay"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchApp}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Só o que é do programa. Os dados do usuário ficam fora de {app}.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licencas"
Type: files; Name: "{app}\{#AppExe}"
Type: dirifempty; Name: "{app}"

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#AppGuid}' + '}_is1';

function InstalledVersion(): String;
begin
  Result := '';
  if not RegQueryStringValue(HKCU, UninstallKey, 'DisplayVersion', Result) then
    RegQueryStringValue(HKLM, UninstallKey, 'DisplayVersion', Result);
end;

function InitializeSetup(): Boolean;
var
  Installed: String;
  InstalledPacked, CurrentPacked: Int64;
begin
  Result := True;
  Installed := InstalledVersion();
  if (Installed <> '') and StrToVersion(Installed, InstalledPacked) and
     StrToVersion('{#AppVersion}', CurrentPacked) and
     (ComparePackedVersion(InstalledPacked, CurrentPacked) > 0) then
    Result := SuppressibleMsgBox(FmtMessage(CustomMessage('NewerInstalled'), [Installed, '{#AppVersion}']),
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
end;

{ ---------------------------------------------------------------- desinstalação }

function HasParam(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

{ Pastas de dados que o app pode ter usado: a atual e a das versões anteriores. }
function DataFolders(): TArrayOfString;
begin
  SetArrayLength(Result, 2);
#ifdef TestBuild
  { Nos testes, os perfis são falsos (variáveis de ambiente apontando para uma pasta temporária). }
  Result[0] := ExpandConstant('{%LOCALAPPDATA}\Nexus Play');
  Result[1] := ExpandConstant('{%APPDATA}\NexusPlay');
#else
  Result[0] := ExpandConstant('{localappdata}\Nexus Play');
  Result[1] := ExpandConstant('{userappdata}\NexusPlay');
#endif
end;

function SafeToDelete(const Folder: String): Boolean;
begin
  Result := DirExists(Folder);
#ifdef TestBuild
  { Proteção extra: o teste só apaga dentro da sua própria pasta temporária. }
  Result := Result and (Pos('NexusPlay-teste', Folder) > 0);
#endif
end;

procedure RemoveUserData();
var
  Folders: TArrayOfString;
  Existing, Failed: String;
  I: Integer;
  Confirmed: Boolean;
begin
  Folders := DataFolders();
  Existing := '';
  for I := 0 to GetArrayLength(Folders) - 1 do
    if SafeToDelete(Folders[I]) then
      Existing := Existing + Folders[I] + #13#10;
  if Existing = '' then
    Exit;

#ifdef TestBuild
  Confirmed := HasParam('/REMOVERDADOS');
#else
  Confirmed := False;
#endif
  { Duas perguntas, ambas com "Não" como padrão; numa desinstalação silenciosa nada é apagado. }
  if not Confirmed and not UninstallSilent then
    Confirmed :=
      (MsgBox(FmtMessage(CustomMessage('RemoveDataAsk'), [Existing]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) and
      (MsgBox(CustomMessage('RemoveDataConfirm'), mbError, MB_YESNO or MB_DEFBUTTON2) = IDYES);
  if not Confirmed then
    Exit;

  Failed := '';
  for I := 0 to GetArrayLength(Folders) - 1 do
    if SafeToDelete(Folders[I]) then
      if not DelTree(Folders[I], True, True, True) then
        Failed := Failed + Folders[I] + #13#10;
  if (Failed <> '') and not UninstallSilent then
    MsgBox(FmtMessage(CustomMessage('RemoveDataFailed'), [Failed]), mbError, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveUserData();
end;
