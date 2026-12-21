#define AppVer "1.10.0"
[Setup]
AppId={{6E2B1F0C-8C1A-4D7E-9A51-0B7E2D3C4A10}
AppName=Veil VPN
AppVersion={#AppVer}
AppPublisher=Veil
VersionInfoVersion=1.10.0
VersionInfoCompany=Veil
VersionInfoDescription=Veil VPN Setup
VersionInfoProductName=Veil VPN
VersionInfoCopyright=Copyright (c) 2026 Veil contributors
DefaultDirName={autopf}\Veil
DefaultGroupName=Veil VPN
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=installer_out
OutputBaseFilename=VeilInstaller
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\Veil.exe
Compression=lzma2/normal
SolidCompression=no
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "dist_dir\Veil\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Veil VPN"; Filename: "{app}\Veil.exe"
Name: "{group}\Uninstall Veil VPN"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Veil VPN"; Filename: "{app}\Veil.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Veil.exe"; Description: "Launch Veil VPN"; Flags: nowait postinstall skipifsilent shellexec
Filename: "{app}\Veil.exe"; Flags: nowait shellexec; Check: WizardSilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM Veil.exe"; Flags: runhidden; RunOnceId: "KillVeil"
Filename: "schtasks"; Parameters: "/delete /tn ""Veil VPN (startup)"" /f"; Flags: runhidden; RunOnceId: "DelStartupTask"
Filename: "schtasks"; Parameters: "/delete /tn ""Veil VPN"" /f"; Flags: runhidden; RunOnceId: "DelLaunchTask"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Veil"; Flags: uninsdeletevalue dontcreatekey
