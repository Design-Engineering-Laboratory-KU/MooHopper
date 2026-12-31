; MooHopper - Windows installer (Inno Setup 6)
;
; Built by installer/build.py, which passes the defines below. The payload is complete
; when it gets here: the plug-in and a Python environment with everything installed.
; Setup only copies files. It deliberately runs nothing afterwards (no [Run] section):
; installers that set up Python on the user's PC break in ways that depend on what else
; is installed there. If a [Run] step that starts the bundled python.exe is ever added,
; set RedirectionGuard=no, or it exits with 0xC00004BC (STATUS_UNTRUSTED_MOUNT_POINT).

#ifndef MyAppVersion
  #error Pass the version: /DMyAppVersion=X.Y.Z (installer/build.py does this)
#endif
#ifndef SourceDir
  #error Pass the staged MooHopper folder: /DSourceDir=...
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef OutputName
  #define OutputName "MooHopper_Setup_" + MyAppVersion
#endif

[Setup]
; Identifies MooHopper to Windows; a later version with the same id replaces this one.
AppId={{6F0B7C52-3E1A-4D8E-9B47-2A5C8D1E0F93}
AppName=MooHopper
AppVersion={#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
AppPublisher=Design Engineering Laboratory KU
AppPublisherURL=https://github.com/Design-Engineering-Laboratory-KU/MooHopper
; Grasshopper only looks for plug-ins in its Libraries folder, so the location is fixed.
DefaultDirName={userappdata}\Grasshopper\Libraries\MooHopper
DisableDirPage=yes
DisableProgramGroupPage=yes
; Per-user install: no administrator rights are asked for.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=MooHopper
UninstallDisplayIcon={app}\python\python.exe
ShowLanguageDialog=no
; Rhino keeps MooHopper.gha open while it runs. Setup then asks the user to close it.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[InstallDelete]
; Remove an earlier version first, so that files the new one no longer has do not linger.
; The folder holds nothing of the user's.
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{app}\MooHopper.gha"
Type: files; Name: "{app}\MooHopper.Client.dll"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[UninstallDelete]
; Python writes compiled files (__pycache__) into the folder the first time it runs.
Type: filesandordirs; Name: "{app}"

[Messages]
japanese.FinishedLabelNoIcons=MooHopper のインストールが完了しました。%n%nRhino を起動して Grasshopper を開くと、「MooHopper」タブにコンポーネントが表示されます。Rhino を起動したままだった場合は、Rhino を再起動してください。
english.FinishedLabelNoIcons=MooHopper has been installed.%n%nStart Rhino and open Grasshopper; the component is on the "MooHopper" tab. If Rhino was running, restart it.
