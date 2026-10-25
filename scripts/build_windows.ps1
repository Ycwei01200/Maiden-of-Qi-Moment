param(
    [switch]$SkipInstaller,
    [switch]$SkipTests,
    [string]$PythonCommand = "py"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if (-not $IsWindows -and $env:OS -ne "Windows_NT") {
    throw "此腳本必須在 Windows 執行。Linux 無法建立 Windows 執行檔。"
}

function Invoke-Python {
    param([string[]]$Arguments)
    & $PythonCommand @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python 指令失敗：$($Arguments -join ' ')" }
}

$PythonCandidates = @(@("-3.12"), @("-3.11"), @())
$PythonArguments = $null
foreach ($Candidate in $PythonCandidates) {
    try {
        $VersionOutput = & $PythonCommand @Candidate --version 2>$null
        if ($LASTEXITCODE -ne 0) { continue }
        if ($VersionOutput -match "Python\s+(\d+)\.(\d+)") {
            $MajorVersion = [int]$Matches[1]
            $MinorVersion = [int]$Matches[2]
            if ($MajorVersion -gt 3 -or ($MajorVersion -eq 3 -and $MinorVersion -ge 11)) {
                $PythonArguments = $Candidate
                Write-Host "使用 $VersionOutput"
                break
            }
        }
    } catch { continue }
}
if ($null -eq $PythonArguments) {
    throw "找不到 Python 3.11 以上版本。請安裝 Python，或以 winget install Python.Python.3.12 安裝後重試。"
}

$VenvPath = Join-Path $ProjectRoot ".venv-build"
if (-not (Test-Path $VenvPath)) {
    Invoke-Python -Arguments ($PythonArguments + @("-m", "venv", $VenvPath))
}
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "無法更新 pip。" }
& $VenvPython -m pip install -r requirements-dev.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "無法安裝 Clockwork PDF 建置依賴。請檢查網路與 Python 安裝。" }

if (-not $SkipTests) {
    & $VenvPython -m pytest
    if ($LASTEXITCODE -ne 0) { throw "測試失敗；已停止建置。" }
}

$DistPath = Join-Path $ProjectRoot "dist"
$WorkPath = Join-Path $ProjectRoot "build\pyinstaller"
& $VenvPython -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name ClockworkPDF --distpath $DistPath --workpath $WorkPath `
    --icon "$ProjectRoot\clockwork_pdf\resources\branding\app-icon.ico" `
    --collect-all PySide6 --collect-all fitz --collect-all PIL `
    --collect-all win32com `
    --add-data "$ProjectRoot\clockwork_pdf\resources\branding;clockwork_pdf\resources\branding" `
    --add-data "$ProjectRoot\clockwork_pdf\resources\tessdata;clockwork_pdf\resources\tessdata" `
    --collect-submodules clockwork_pdf.engines `
    --collect-submodules clockwork_pdf.platform `
    --collect-submodules clockwork_pdf.ui `
    --hidden-import win32timezone --hidden-import pythoncom --hidden-import pywintypes `
    run_clockwork.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 建置失敗。" }

$ReleasePath = Join-Path $ProjectRoot "release"
New-Item -ItemType Directory -Force -Path $ReleasePath | Out-Null
$SourceZip = Join-Path $ReleasePath "ClockworkPDF-0.1.1-source.zip"
if (Test-Path $SourceZip) { Remove-Item $SourceZip -Force }
$ArchiveItems = Get-ChildItem $ProjectRoot -Force | Where-Object { $_.Name -notin @(".git", ".venv-build", "build", "dist", "release", ".pytest_cache", "__pycache__", ".scratch", "wheelhouse", "wheelhouses", "runtime", "stage", "clockwork") }
Compress-Archive -Path $ArchiveItems.FullName -DestinationPath $SourceZip -Force

if (-not $SkipInstaller) {
    $Compiler = @(
        (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1),
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if ($Compiler) {
        & $Compiler (Join-Path $ProjectRoot "installer\clockwork_pdf.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup 編譯失敗。" }
    } else {
        Write-Warning "未找到 Inno Setup 6。已建立 dist\ClockworkPDF.exe 與來源 ZIP；若需安裝程式，安裝 Inno Setup 後重跑此腳本。"
    }
}

Write-Host "建置完成：$DistPath\ClockworkPDF.exe"
Write-Host "來源封裝：$SourceZip"
if (Test-Path (Join-Path $ReleasePath "ClockworkPDF-Setup-0.1.1.exe")) {
    Write-Host "Windows 安裝程式：$ReleasePath\ClockworkPDF-Setup-0.1.1.exe"
}
