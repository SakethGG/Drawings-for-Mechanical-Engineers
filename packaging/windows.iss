; The installer of the application for Windows, for Inno Setup 6. build_windows.py runs it:
;     ISCC /DVersion=1.1.0 /DApplication=C:\...\dist\Mechdraw /OC:\...\dist packaging\windows.iss
#define Page "https://github.com/SakethGG/Drawings-for-Mechanical-Engineers"

[Setup]
AppId=Mechdraw
AppName=Mechdraw
AppVersion={#Version}
AppVerName=Mechdraw {#Version}
AppPublisher=Mechdraw (open source, MIT licence)
AppPublisherURL={#Page}
AppSupportURL={#Page}/issues
AppUpdatesURL={#Page}/releases
VersionInfoVersion={#Version}
; It is installed for one person, so nobody has to know the password of an administrator
PrivilegesRequired=lowest
DefaultDirName={autopf}\Mechdraw
DisableProgramGroupPage=yes
; Processors of Intel and AMD, and ARM with Windows 11, which runs programs for these too
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; mechdraw/windows.py makes this mutex, so that nothing is replaced or removed while Mechdraw is open
AppMutex=Mechdraw
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Mechdraw.exe
UninstallDisplayName=Mechdraw
WizardStyle=modern
Compression=lzma2/max
LZMAUseSeparateProcess=yes
SolidCompression=yes
OutputBaseFilename=Mechdraw-{#Version}-windows

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"; Flags: unchecked

[InstallDelete]
; What an older version has left. Only next to its program: somebody may choose a folder with a "python" of their own
Type: filesandordirs; Name: "{app}\python"; Check: FileExists(ExpandConstant('{app}\Mechdraw.exe'))
Type: filesandordirs; Name: "{app}\app"; Check: FileExists(ExpandConstant('{app}\Mechdraw.exe'))
Type: filesandordirs; Name: "{app}\licences"; Check: FileExists(ExpandConstant('{app}\Mechdraw.exe'))

[Files]
Source: "{#Application}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Mechdraw"; Filename: "{app}\Mechdraw.exe"
Name: "{autodesktop}\Mechdraw"; Filename: "{app}\Mechdraw.exe"; Tasks: desktop

[Run]
Filename: "{app}\Mechdraw.exe"; Description: "Start Mechdraw"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; What Mechdraw can make again, and what does not work without it. The drawings stay
Type: filesandordirs; Name: "{localappdata}\Mechdraw\cache"
Type: filesandordirs; Name: "{localappdata}\Mechdraw\.venv"

[Messages]
ConfirmUninstall=Remove %1 from this computer?%n%nYour drawings stay in the folder %localappdata%\Mechdraw.
