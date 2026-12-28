; Inno Setup recipe; build.ps1 runs it with /DAppVersion=x.y.z
#ifndef AppVersion
  #error Run packaging\build.ps1 instead of compiling this file directly.
#endif

[Setup]
AppId={{6C0D5B0E-3E0B-4B0C-9C53-7A0F5D1E8B42}
AppName=PDF Studio
AppVersion={#AppVersion}
AppVerName=PDF Studio {#AppVersion}
DefaultDirName={autopf}\PDF Studio
DisableProgramGroupPage=yes
; For the current user only, so no administrator password is needed.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=PDF Studio Setup {#AppVersion}
SetupIconFile=..\src\app_icon.ico
UninstallDisplayIcon={app}\PDF Studio.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"

[InstallDelete]
; Libraries of an older version must not mix with the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\PDF Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\PDF Studio"; Filename: "{app}\PDF Studio.exe"; AppUserModelID: "PDFStudio.Desktop"
Name: "{autodesktop}\PDF Studio"; Filename: "{app}\PDF Studio.exe"; AppUserModelID: "PDFStudio.Desktop"; Tasks: desktopicon

[Registry]
; Offer PDF Studio under "Open with". The default PDF program stays as it is.
Root: HKCU; Subkey: "Software\Classes\PDFStudio.pdf"; ValueType: string; ValueData: "PDF document"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\PDFStudio.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\PDF Studio.exe,0"
Root: HKCU; Subkey: "Software\Classes\PDFStudio.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\PDF Studio.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PDFStudio.pdf"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\PDF Studio.exe"; Description: "Open PDF Studio"; Flags: nowait postinstall skipifsilent
