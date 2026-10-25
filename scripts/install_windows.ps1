param(
    [switch]$SkipBuild,
    [switch]$SkipOCRPrompt,
    [string]$PythonCommand = "py"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
if (-not $IsWindows -and $env:OS -ne "Windows_NT") { throw "此安裝腳本僅支援 Windows 11。" }

$Executable = Join-Path $ProjectRoot "dist\ClockworkPDF.exe"
if (-not $SkipBuild -or -not (Test-Path $Executable)) {
    & (Join-Path $PSScriptRoot "build_windows.ps1") -SkipInstaller -PythonCommand $PythonCommand
    if ($LASTEXITCODE -ne 0) { throw "建置未完成。" }
}
if (-not (Test-Path $Executable)) { throw "找不到 dist\ClockworkPDF.exe。" }

$InstallRoot = Join-Path $env:LOCALAPPDATA "Programs\ClockworkPDF"
New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
$InstalledExe = Join-Path $InstallRoot "ClockworkPDF.exe"
Copy-Item $Executable $InstalledExe -Force

$AppData = Join-Path $env:LOCALAPPDATA "ClockworkPDF"
$ConfigPath = Join-Path $AppData "config.json"
New-Item -ItemType Directory -Force -Path $AppData | Out-Null
$Config = [ordered]@{ autostart = $true; hold_ms = 800 }
if (Test-Path $ConfigPath) {
    try {
        $Existing = Get-Content $ConfigPath -Raw | ConvertFrom-Json
        foreach ($Property in $Existing.PSObject.Properties) { $Config[$Property.Name] = $Property.Value }
    } catch { Write-Warning "現有設定 JSON 無法讀取，會建立新的設定檔。" }
}
$Config["autostart"] = $true

if (-not $SkipOCRPrompt) {
    Write-Host "OCR 使用 PyMuPDF 本機引擎，繁體中文與英文語言資料已包含在程式中。"
    $TessdataPath = Read-Host "若要改用其他語言資料資料夾，輸入完整路徑；沒有請直接按 Enter"
    if ($TessdataPath) {
        if (-not (Test-Path $TessdataPath -PathType Container)) { throw "找不到 Tesseract 語言資料資料夾：$TessdataPath" }
        foreach ($RequiredLanguage in @("chi_tra", "eng")) {
            if (-not (Test-Path (Join-Path $TessdataPath "$RequiredLanguage.traineddata") -PathType Leaf)) {
                Write-Warning "指定資料夾缺少 $RequiredLanguage.traineddata；預設 chi_tra+eng OCR 可能無法使用。"
            }
        }
        $Config["tessdata_dir"] = (Resolve-Path $TessdataPath).Path
    }
}

$Json = ($Config | ConvertTo-Json -Depth 8) + "`n"
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($ConfigPath, $Json, $Utf8NoBom)

$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
New-Item -Path $RunKey -Force | Out-Null
Set-ItemProperty -Path $RunKey -Name "Clockwork PDF" -Value ('"' + $InstalledExe + '"')

$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Clockwork PDF"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut((Join-Path $StartMenu "Clockwork PDF.lnk"))
$Shortcut.TargetPath = $InstalledExe
$Shortcut.WorkingDirectory = $InstallRoot
$Shortcut.Description = "Local PDF and image tools"
$Shortcut.Save()

Write-Host "已安裝到 $InstallRoot"
Write-Host "登入後會在背景啟動；按住 Tab 800 毫秒可開啟輪盤。"
Write-Host "目前本機 OCR 狀態可用 `"$InstalledExe`" --diagnose 檢查。"
Write-Host "移除程式請執行 scripts\uninstall_windows.ps1；設定與歷程預設保留。"
