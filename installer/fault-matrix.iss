; Fault-Matrix Windows installer (unsigned v1).
; Built by scripts\build-installer.ps1, which stages the embedded Python 3.11 runtime,
; the wheel (dashboard already inside web\dist) and launch-fault-matrix.cmd, then calls
; Inno Setup. Nothing is downloaded at install time and no Node is bundled.
;
; Per-user install (PrivilegesRequired=lowest): no admin prompt, PATH goes to HKCU.
; The binary is unsigned; SmartScreen will warn. See docs\install.md.

#define AppName "Fault-Matrix"
#define AppVersion "0.1.0"
#define Stage AddBackslash(SourcePath) + "..\build\installer"

[Setup]
AppId={{9C1E2F6A-7B4D-4E8A-9F31-2C5D8A4B7E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
DefaultDirName={autopf}\Fault-Matrix
DefaultGroupName=Fault-Matrix
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=fault-matrix-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesEnvironment=yes
UninstallDisplayName={#AppName}
VersionInfoVersion=0.1.0.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#Stage}\runtime\*"; DestDir: "{app}\runtime"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#Stage}\wheel\*.whl"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\launch-fault-matrix.cmd"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Fault-Matrix"; Filename: "{app}\launch-fault-matrix.cmd"; WorkingDir: "{%USERPROFILE}"; Comment: "Create a config, run it, open the dashboard"

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}\runtime\Scripts"; Flags: preservestringtype; Check: NeedsAddPath('{app}\runtime\Scripts')

[Run]
Filename: "{app}\launch-fault-matrix.cmd"; Description: "Create a config and open the dashboard"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
{ Append to PATH once; reinstalling must not add a second copy. }
function NeedsAddPath(Param: string): Boolean;
var
  Existing: string;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Existing) then
  begin
    Result := True;
    Exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(Existing) + ';') = 0;
end;
