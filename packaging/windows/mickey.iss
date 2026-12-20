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

[Run]
Filename: "{app}\mickey.exe"; Description: "Start Mickey"; Flags: nowait postinstall skipifsilent
