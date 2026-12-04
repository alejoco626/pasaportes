#define NombreApp "Pasaportes Dream & Travel"
#ifndef VersionApp
  #define VersionApp "1.0.0"
#endif

[Setup]
AppId={{3F9A6C1E-7B24-4E5D-A0C8-52D1E9B47A63}
AppName={#NombreApp}
AppVersion={#VersionApp}
AppPublisher=Dream & Travel
DefaultDirName={localappdata}\Programs\Pasaportes Dream & Travel
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=salida
OutputBaseFilename=Pasaportes-Instalador
SetupIconFile=Icono_Pasaporte.ico
UninstallDisplayIcon={app}\Pasaportes.exe
UninstallDisplayName={#NombreApp}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "dist\Pasaportes\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#NombreApp}"; Filename: "{app}\Pasaportes.exe"; AppUserModelID: "DreamTravel.Pasaportes"
Name: "{autodesktop}\{#NombreApp}"; Filename: "{app}\Pasaportes.exe"; AppUserModelID: "DreamTravel.Pasaportes"; Tasks: escritorio

[Run]
; Instalación normal: ofrece abrir la app.
Filename: "{app}\Pasaportes.exe"; Description: "Abrir {#NombreApp} ahora"; Flags: nowait postinstall skipifsilent
; Actualización automática (silenciosa): reabre la app y le avisa para que muestre las novedades.
Filename: "{app}\Pasaportes.exe"; Parameters: "--actualizado"; Flags: nowait skipifnotsilent

[Code]
function SetEnvironmentVariable(lpName, lpValue: String): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function InitializeSetup(): Boolean;
begin
  { El programa reabierto no debe heredar la carpeta temporal del anterior (error "Failed to load Python DLL"). }
  SetEnvironmentVariable('PYINSTALLER_RESET_ENVIRONMENT', '1');
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Codigo: Integer;
begin
  { Si la app sigue abierta, se cierra para poder reemplazar Pasaportes.exe. Sin /T: el instalador lo lanza la propia app y es su proceso hijo, no debe cerrarse a sí mismo. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Pasaportes.exe', '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  Sleep(800);
  Result := '';
end;
