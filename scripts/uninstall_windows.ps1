param([switch]$RemoveUserData)

$ErrorActionPreference = "Stop"
if (-not $IsWindows -and $env:OS -ne "Windows_NT") { throw "此移除腳本僅支援 Windows。" }

$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
Remove-ItemProperty -Path $RunKey -Name "Clockwork PDF" -ErrorAction SilentlyContinue
$Running = Get-Process -Name "ClockworkPDF" -ErrorAction SilentlyContinue
if ($Running) {
    $Running | Stop-Process -Force -ErrorAction Stop
    Start-Sleep -Milliseconds 300
    if (Get-Process -Name "ClockworkPDF" -ErrorAction SilentlyContinue) {
        throw "Clockwork PDF is still running; close it and rerun this script."
    }
}
$InstallRoot = Join-Path $env:LOCALAPPDATA "Programs\ClockworkPDF"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Clockwork PDF"
Remove-Item $InstallRoot -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $StartMenu -Recurse -Force -ErrorAction SilentlyContinue
if ($RemoveUserData) {
    Remove-Item (Join-Path $env:LOCALAPPDATA "ClockworkPDF") -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "已移除程式與本機設定、處理歷程。"
} else {
    Write-Host "已移除程式。使用者設定與處理歷程仍保留在 %LOCALAPPDATA%\ClockworkPDF。"
}
