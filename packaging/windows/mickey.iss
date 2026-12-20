; Inno Setup script for Mickey's Windows installer. Built by .github/workflows/release.yml:
;   set MICKEY_VERSION, run PyInstaller (dist\mickey\...), then:  ISCC packaging\windows\mickey.iss
; Installs for the current user only: no administrator rights, nothing outside its own folder and the Start menu.
; The installer is UNSIGNED unless the release workflow has a signing certificate (it says so in the release notes).
#define AppVersion GetEnv("MICKEY_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{bb7d801a-9f69-4f9a-bac4-1f1ce34ebf03}
AppName=Mickey
AppVersion={#AppVersion}
AppPublisher=Mickey contributors
AppPublisherURL=https://github.com/Shankaraa/mickey
DefaultDirName={localappdata}\Mickey
DefaultGroupName=Mickey
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Mickey-{#AppVersion}-windows-x64-setup
SetupIconFile=..\..\mickey\ui\icons\mickey.ico
UninstallDisplayIcon={app}\mickey.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\..\dist\mickey\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Mickey"; Filename: "{app}\mickey.exe"
Name: "{autodesktop}\Mickey"; Filename: "{app}\mickey.exe"; Tasks: desktopicon

[Registry]
; "Ask Mickey" when you right-click the desktop, a folder's background, a folder or a file (on Windows 11 it is under
; "Show more options"). For this user only; the uninstaller removes it.
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Mickey"; ValueType: string; ValueData: "Ask Mickey"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Mickey"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\mickey.exe,0"
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Mickey\command"; ValueType: string; ValueData: """{app}\mickey.exe"" ask"
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Mickey"; ValueType: string; ValueData: "Ask Mickey"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Mickey"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\mickey.exe,0"
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Mickey\command"; ValueType: string; ValueData: """{app}\mickey.exe"" ask"
Root: HKCU; Subkey: "Software\Classes\*\shell\Mickey"; ValueType: string; ValueData: "Ask Mickey"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\Mickey"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\mickey.exe,0"
Root: HKCU; Subkey: "Software\Classes\*\shell\Mickey\command"; ValueType: string; ValueData: """{app}\mickey.exe"" ask"

[Run]
; the installer ends by starting Mickey, and Mickey's first run is the intro
Filename: "{app}\mickey.exe"; Description: "Start Mickey"; Flags: nowait postinstall skipifsilent
