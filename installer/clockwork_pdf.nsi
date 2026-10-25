Unicode true

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "x64.nsh"

!define APP_NAME "Clockwork PDF"
!ifndef APP_VERSION
  !define APP_VERSION "0.1.1"
!endif
!ifndef FILE_VERSION
  !define FILE_VERSION "0.1.1.0"
!endif
!define APP_DIRNAME "ClockworkPDF"
!define RUN_KEY "Software\Microsoft\Windows\CurrentVersion\Run"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ClockworkPDF"
!define SINGLE_INSTANCE_MUTEX "Local\ClockworkPDF.SingleInstance"

Name "${APP_NAME} ${APP_VERSION}"
OutFile "release\ClockworkPDF-Setup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\${APP_DIRNAME}"
InstallDirRegKey HKCU "Software\ClockworkPDF" "Install_Dir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
SetDatablockOptimize on
ShowInstDetails show
ShowUninstDetails show
VIProductVersion "${FILE_VERSION}"
VIAddVersionKey /LANG=1033 "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "FileDescription" "Local PDF and image tools"
VIAddVersionKey /LANG=1033 "CompanyName" "Clockwork"

!define MUI_ICON "clockwork_pdf/resources/branding/app-icon.ico"
!define MUI_UNICON "clockwork_pdf/resources/branding/app-icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "Launch Clockwork PDF"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchClockwork
Var OCRDialog
Var OCRText
Var TessdataInput
Var TessdataPath
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
Page custom OCRSettingsPageCreate OCRSettingsPageLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "TradChinese"
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  !insertmacro MUI_LANGDLL_DISPLAY
  Call CheckClockworkClosed
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Clockwork PDF requires 64-bit Windows 11."
    Abort
  ${EndIf}
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Function un.onInit
  Call un.CheckClockworkClosed
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Function CheckClockworkClosed
  ; Match HoldTabHook's named mutex. Never kill pythonw.exe because it may
  ; belong to an unrelated Python application.
  System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "${SINGLE_INSTANCE_MUTEX}") p .r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p $0)'
    MessageBox MB_ICONEXCLAMATION|MB_OK "Exit Clockwork PDF from its tray menu, then run this installer again."
    Abort
  ${EndIf}
FunctionEnd

Function un.CheckClockworkClosed
  System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "${SINGLE_INSTANCE_MUTEX}") p .r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p $0)'
    MessageBox MB_ICONEXCLAMATION|MB_OK "Exit Clockwork PDF from its tray menu, then run this installer again."
    Abort
  ${EndIf}
FunctionEnd

Function LaunchClockwork
  Exec "$\"$INSTDIR\ClockworkPDF.exe$\""
FunctionEnd

Function OCRSettingsPageCreate
  nsDialogs::Create 1018
  Pop $OCRDialog
  ${If} $OCRDialog == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 32u "OCR uses bundled chi_tra and eng data by default. Optionally enter another tessdata folder containing both chi_tra.traineddata and eng.traineddata. Leave blank to use the bundled data."
  Pop $OCRText
  ${NSD_CreateLabel} 0 42u 100% 12u "Alternative tessdata folder (optional):"
  Pop $OCRText
  ${NSD_CreateText} 0 58u 100% 13u ""
  Pop $TessdataInput
  nsDialogs::Show
FunctionEnd

Function OCRSettingsPageLeave
  ${NSD_GetText} $TessdataInput $TessdataPath
  ${If} $TessdataPath != ""
    IfFileExists "$TessdataPath\chi_tra.traineddata" +2 0
    Goto MissingOCRData
    IfFileExists "$TessdataPath\eng.traineddata" +2 0
    Goto MissingOCRData
  ${EndIf}
  Return

  MissingOCRData:
    MessageBox MB_ICONEXCLAMATION|MB_OK "The selected folder must contain both chi_tra.traineddata and eng.traineddata."
    Abort
FunctionEnd

Section "Clockwork PDF" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  File /r "installer\stage\ClockworkPDF\*"

  CreateDirectory "$SMPROGRAMS\Clockwork PDF"
  CreateShortCut "$SMPROGRAMS\Clockwork PDF\Clockwork PDF.lnk" \
    "$INSTDIR\ClockworkPDF.exe" "" \
    "$INSTDIR\app\clockwork_pdf\resources\branding\app-icon.ico" 0
  ExecWait "$\"$INSTDIR\ClockworkPDF.exe$\" --set-shortcut-appid $\"$SMPROGRAMS\Clockwork PDF\Clockwork PDF.lnk$\"" $0
  ${If} $0 != 0
    DetailPrint "Could not set the Clockwork PDF taskbar identity on its Start Menu shortcut; continuing with the branded shortcut."
  ${EndIf}
  CreateShortCut "$SMPROGRAMS\Clockwork PDF\Uninstall Clockwork PDF.lnk" \
    "$INSTDIR\Uninstall.exe"

  WriteRegStr HKCU "Software\ClockworkPDF" "Install_Dir" "$INSTDIR"
  WriteRegStr HKCU "${RUN_KEY}" "Clockwork PDF" \
    "$\"$INSTDIR\ClockworkPDF.exe$\""
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "Clockwork"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\ClockworkPDF.exe,0"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" \
    "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ${If} $TessdataPath != ""
    CreateDirectory "$LOCALAPPDATA\ClockworkPDF"
    FileOpen $0 "$LOCALAPPDATA\ClockworkPDF\tessdata_override.txt" w
    FileWrite $0 "$TessdataPath$\r$\n"
    FileClose $0
  ${Else}
    Delete "$LOCALAPPDATA\ClockworkPDF\tessdata_override.txt"
  ${EndIf}
SectionEnd

Section "Uninstall"
  DeleteRegValue HKCU "${RUN_KEY}" "Clockwork PDF"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  DeleteRegKey HKCU "Software\ClockworkPDF"
  Delete "$SMPROGRAMS\Clockwork PDF\Clockwork PDF.lnk"
  Delete "$SMPROGRAMS\Clockwork PDF\Uninstall Clockwork PDF.lnk"
  RMDir "$SMPROGRAMS\Clockwork PDF"
  RMDir /r "$INSTDIR"
  ; User settings, OCR configuration and history in %LOCALAPPDATA%\ClockworkPDF
  ; are intentionally retained when the application is uninstalled.
SectionEnd

