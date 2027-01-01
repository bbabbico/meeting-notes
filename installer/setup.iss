#ifndef AppVersion
  #define AppVersion "0.4.0"
#endif
[Setup]
AppId={{7B0E5C0B-6B1F-4C57-9D52-3B7A0A3C5E21}
AppName=회의록
AppVersion={#AppVersion}
AppPublisher=bbabbico
DefaultDirName={autopf}\MeetingNotes
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\release
OutputBaseFilename=meeting-notes-setup-{#AppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\meeting-notes.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "whisper"; GroupDescription: "받아쓰기 모델 (TinyASR은 기본으로 설치돼요)"; Description: "Whisper도 설치 (1.5GB). 앱을 처음 열 때 내려받아요. 나중에 앱에서 추가할 수도 있어요."; Flags: unchecked; Check: WhisperMissing
Name: "desktop"; GroupDescription: "바로 가기"; Description: "바탕 화면에 바로 가기 만들기"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\release\THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\회의록"; Filename: "{app}\meeting-notes.exe"
Name: "{autodesktop}\회의록"; Filename: "{app}\meeting-notes.exe"; Tasks: desktop

[Run]
Filename: "{app}\meeting-notes.exe"; Description: "회의록 열기"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\meeting-notes.exe"; Parameters: "--disconnect-ai"; RunOnceId: "ai"

[Code]
function Home: String;
begin
  Result := GetEnv('USERPROFILE') + '\.meeting-notes';
end;

function WhisperMissing: Boolean;
begin
  Result := not FileExists(Home + '\models\turbo\model.bin');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    if WizardIsTaskSelected('whisper') then begin
      ForceDirectories(Home);
      SaveStringToFile(Home + '\want-model', '', False);
    end else
      DeleteFile(Home + '\want-model');
end;
