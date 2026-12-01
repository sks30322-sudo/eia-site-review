; 환경입지검토서 작성 프로그램 설치 스크립트 (Inno Setup 6)
; build.ps1 이 build\stage 를 만든 뒤 호출한다.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "환경입지검토서 작성"
#define StageDir "..\build\stage"

[Setup]
AppId={{7BD9A974-E469-432A-8B83-09B0BEFA7C00}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=EIA Site Review
DefaultDirName={localappdata}\Programs\EIA-SiteReview
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=EIA-SiteReview-Setup-{#AppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\eia-icon-v3.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; GroupDescription: "추가 작업:"

[Files]
Source: "{#StageDir}\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\src\*"; DestDir: "{app}\src"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "bootstrap.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "app.ico"; DestDir: "{app}"; DestName: "eia-icon-v3.ico"; Flags: ignoreversion

[InstallDelete]
; 재설치 시 이전 버전 코드 정리 (자동 업데이트로 바뀐 src 포함)
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\src.old"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\bootstrap.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\eia-icon-v3.ico"
Name: "{group}\{#AppName} 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\bootstrap.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\eia-icon-v3.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\bootstrap.pyw"""; WorkingDir: "{app}"; Description: "프로그램 실행"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\src.old"
Type: filesandordirs; Name: "{app}\runtime"
