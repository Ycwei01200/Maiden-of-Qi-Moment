# Clockwork PDF

版本 **0.1.1** 統一採用透明背景的聖誕角色圖示，顯示於系統匣、工作視窗、Windows 工作列、原生啟動器與工作頁左上角的 XII 徽章。Windows 捷徑與程式使用相同的 AppUserModelID，讓工作列圖示保持一致。

Clockwork PDF 是 Windows 11 的本機文件工具。程式平時收在系統匣，登入 Windows 後會自動啟動；按住 Tab 800 毫秒會在滑鼠所在螢幕開啟羅馬數字工具輪盤，按住 Tab 並將游標移到工具上，放開 Tab 即可開啟工作頁。短按 Tab、Shift+Tab 與其他修飾鍵組合會交由原本的應用程式處理。

文件、圖片、設定與處理歷程都留在本機。程式不會上傳文件，也不會在執行時下載 OCR 語言資料或其他工具。

## 功能

| 類別 | 工具 |
| --- | --- |
| PDF 轉檔 | PDF 轉可編輯 Word、PowerPoint、Excel；另提供明確標示的「每頁為圖片」PowerPoint 模式與文字擷取 Markdown |
| 轉成 PDF | Microsoft Office 文件轉 PDF、圖片合併成 PDF |
| PDF 圖片 | 將 PDF 頁面匯出為 PNG 或 JPG |
| 壓縮 | PDF、圖片與 Office OOXML 壓縮，提供高畫質、均衡、較小檔案三種預設 |
| 合併與分割 | 合併 PDF、分割 PDF、擷取頁面 |
| 頁面整理 | 排序、旋轉、裁切、加入頁碼、刪除頁面 |
| OCR | 建立可搜尋 PDF、擷取 OCR 文字 |
| 標記與遮蔽 | 加入浮水印、圖片或簽名；加入永久遮蔽區域 |
| 密碼保護 | 使用 AES-256 加密或移除 PDF 密碼 |
| 圖片工具 | 調整尺寸、轉換格式、壓縮圖片 |
| 進階 | 比較兩份 PDF 的可擷取文字、嘗試修復 PDF |

轉檔品質依來源文件而異。可編輯 PowerPoint 會重建文字與版面，圖片模式則將每頁轉成投影片圖片。Excel 匯出會盡力擷取文字與表格，複雜版面仍需人工檢查。OCR 可搜尋 PDF 會保留原始掃描影像，並加入可搜尋的文字圖層。簽名圖章是圖片，不是憑證式數位簽章。PDF/A 尚未提供；修復與 Markdown 輸出皆為最佳嘗試，不會重建複雜表格或原始版面。

## 安裝與執行

### Windows 11 使用者

使用 `ClockworkPDF-0.1.1-Windows.zip` 安裝時，不需要先安裝 Python 或系統管理員權限。Office 轉 PDF 需要電腦已安裝對應的 Microsoft Word、Excel 或 PowerPoint。

1. 解壓縮 `ClockworkPDF-0.1.1-Windows.zip`。
2. 閱讀 `QUICK_START.md`，然後執行 `Setup.exe`。
3. 安裝完成後，程式會加入目前使用者的登入啟動，並收在系統匣。

安裝程式內含 CPython 3.13.17、Windows x64 相依套件與官方繁體中文、英文 OCR 語言資料。安裝過程可指定其他包含 `chi_tra` 與 `eng` 的語言資料資料夾；留白會使用程式內附資料。OCR 使用 PyMuPDF 本機引擎，不需另外安裝 Tesseract，也不會在執行期間下載資料。

解除安裝可從 Windows「設定 → 應用程式」執行，使用者設定與處理歷程會保留。

來源封裝另提供 Windows PowerShell PyInstaller 安裝流程，適合開發者自行從原始碼建置。該流程需要 Python 3.11 以上版本與網路連線安裝套件：`Set-ExecutionPolicy -Scope Process Bypass`，再執行 `scripts\install_windows.ps1`。

### 開發與預覽

```powershell
python -m pip install -r requirements-dev.txt
python -m clockwork_pdf --diagnose
python -m clockwork_pdf --preview
python -m pytest
```

`--preview` 會顯示輪盤；`--preview --category pages` 可直接預覽指定工作頁。Windows 常駐模式不會在啟動時顯示主視窗。

## OCR 設定

OCR 完全在本機執行。PyMuPDF 套件提供 OCR 引擎，程式內附繁體中文與英文 `.traineddata` 語言資料，預設語言是 `chi_tra+eng`。要使用其他語言資料，可在安裝時指定資料夾，或設定：

```powershell
$env:CLOCKWORK_TESSDATA = 'D:\OCR\tessdata'
python -m clockwork_pdf --diagnose
```

診斷會檢查 chi_tra 與 eng 語言資料。預設語言資料來源與授權資訊見 `clockwork_pdf/resources/tessdata/PROVENANCE.md`。

## 依賴與支援範圍

- Qt 介面使用較小的 PySide6 Essentials；PDF 與圖片操作使用 PyMuPDF、Pillow；Office 可編輯匯出使用 python-docx、python-pptx、openpyxl。
- Office 文件轉 PDF 使用 Windows COM 自動化與已安裝的 Microsoft Office。
- 所有輸出會寫入使用者指定的資料夾並使用不覆寫來源的檔名。
- 此版本不提供 PDF/A；不支援的操作會回報錯誤，不會以近似格式冒充成功。

## 建置腳本

- `scripts/build_nsis.py` 與 `installer/clockwork_pdf.nsi`：在 Linux x64 或 Windows 建置含 CPython embeddable runtime 與鎖定 Windows wheels 的 per-user Windows 安裝程式；需要 NSIS 3.x 與建置時網路。建置器會驗證 CPython runtime 的 SHA-256，並產生安裝程式與來源封裝資訊清單。
- `scripts/package_release.py`：將安裝程式、快速開始說明與建置資訊清單封裝成版本化 Windows ZIP，並為安裝程式、兩個 ZIP 產生 SHA-256 清單。
- `scripts/build_windows.ps1`：建立 Windows one-file 執行檔、執行自動測試、產生來源 ZIP；找到 Inno Setup 6.1 以上版本時會編譯原生安裝程式。
- `scripts/install_windows.ps1`：建立並安裝目前使用者版本，設定登入啟動與選用的 OCR 路徑。
- `scripts/uninstall_windows.ps1`：移除程式與捷徑；使用者資料預設保留。
- `installer/clockwork_pdf.iss`：Inno Setup 安裝程式規格。

## 驗證狀態

0.1.1 程式碼凍結後，自動測試為 **62 passed**，涵蓋 PDF、圖片、OCR、UI、品牌資源與 hook 狀態邏輯。安裝程式會在建置時檢查封裝清單與雜湊；此工作區是 Linux，無法執行 Windows 安裝程式，也無法驗證 Microsoft Office COM、全域鍵盤 hook、多螢幕或登入啟動。請在 Windows 11 實機完成最終驗收。
