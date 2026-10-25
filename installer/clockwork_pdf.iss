#define AppName "Clockwork PDF"
#define AppVersion "0.1.1"
#define AppPublisher "Clockwork"
#define AppExeName "ClockworkPDF.exe"

[Setup]
AppId={{EA45A8A2-0C6D-44F9-8DE2-1D792D8266E3}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\ClockworkPDF
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=..\release
OutputBaseFilename=ClockworkPDF-Setup-0.1.1
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
SetupIconFile=..\clockwork_pdf\resources\branding\app-icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Start Clockwork PDF when I sign in"; GroupDescription: "Startup:"; Flags: checkedonce

[Files]
Source: "..\dist\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Clockwork PDF"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; AppUserModelID: "ClockworkPDF.App"
Name: "{userdesktop}\Clockwork PDF"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"; AppUserModelID: "ClockworkPDF.App"; Tasks: autostart

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Clockwork PDF"; ValueData: """{app}\{#AppExeName}"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch Clockwork PDF"; Flags: nowait postinstall skipifsilent

[Code]
var
  OcrPage: TInputQueryWizardPage;

procedure InitializeWizard;
begin
  OcrPage := CreateInputQueryPage(wpSelectTasks,
    '本機 OCR 語言資料',
    'Clockwork PDF 使用 PyMuPDF 本機 OCR 引擎。',
    '程式已包含 chi_tra 與 eng 語言資料。可選擇其他資料夾覆寫，或留白使用內附資料。');
  OcrPage.Add('自訂 tessdata 資料夾（選填）', False);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Folder: String;
begin
  Result := True;
  if CurPageID = OcrPage.ID then begin
    Folder := Trim(OcrPage.Values[0]);
    if (Folder <> '') and (not DirExists(Folder)) then begin
      MsgBox('找不到指定的語言資料資料夾。', mbError, MB_OK);
      Result := False;
    end else if (Folder <> '') and
      ((not FileExists(AddBackslash(Folder) + 'chi_tra.traineddata')) or
       (not FileExists(AddBackslash(Folder) + 'eng.traineddata'))) then begin
      MsgBox('指定資料夾需要包含 chi_tra.traineddata 與 eng.traineddata，或留白使用程式內附資料。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  OverridePath: String;
begin
  if (CurStep = ssPostInstall) and (Trim(OcrPage.Values[0]) <> '') then begin
    OverridePath := ExpandConstant('{localappdata}\ClockworkPDF\tessdata_override.txt');
    ForceDirectories(ExtractFileDir(OverridePath));
    SaveStringToFile(OverridePath, Trim(OcrPage.Values[0]), False);
  end;
end;
