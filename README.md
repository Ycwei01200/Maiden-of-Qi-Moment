# Clockwork PDF

在 Windows 11 上處理 PDF 和圖片的小工具。**所有檔案都在你的電腦上處理，不會上傳到網路。**

## 怎麼用

1. 程式開機後會自己啟動，平常躲在右下角的系統匣。
2. **按住 Tab 鍵約 1 秒**，滑鼠旁邊會跳出一個圓形工具選單。
3. 繼續按著 Tab，把滑鼠移到想用的工具上。
4. **放開 Tab**，就會打開那個工具。

只是輕按 Tab（或 Shift+Tab 等組合鍵）不會跳出選單，原本的程式照常收到按鍵。

## 能做什麼

| 想做的事 | 可用的工具 |
| --- | --- |
| PDF 轉成別的檔案 | 轉 Word、PowerPoint、Excel（可編輯）；轉成每頁一張圖的 PowerPoint；擷取文字成 Markdown |
| 別的檔案轉成 PDF | Word / Excel / PowerPoint 轉 PDF；多張圖片合併成 PDF |
| PDF 轉圖片 | 每頁存成 PNG 或 JPG |
| 讓檔案變小 | 壓縮 PDF、圖片、Office 檔，有「高畫質 / 均衡 / 較小檔案」三種選擇；壓不小時會保留原檔，不會越壓越大 |
| 合併、分割 | 合併多個 PDF、拆開 PDF、抽出某幾頁 |
| 整理頁面 | 調整順序、旋轉、裁切、加頁碼、刪除頁面 |
| 掃描檔認字（OCR） | 讓掃描的 PDF 可以搜尋文字、把圖片裡的字抓出來 |
| 蓋章與塗黑 | 加浮水印、圖片或簽名圖；把機密區域永久塗黑 |
| 加密碼 | 幫 PDF 加上或移除密碼（AES-256） |
| 圖片處理 | 改尺寸、換格式、壓縮 |
| 其他 | 比對兩份 PDF 的文字差異、嘗試修復壞掉的 PDF |

### 先知道這幾件事

- **轉檔結果不一定和原檔一模一樣。** 版面越複雜（多欄、表格、特殊排版），越需要自己檢查一下。
- 轉 Word 時，一般文字 PDF 會盡量還原段落、表格和底色框；掃描的 PDF 則改用 OCR 認字。
- 「簽名」是貼上一張簽名圖片，**不是**有法律效力的數位憑證簽章。
- 目前還不支援 PDF/A。「修復 PDF」和「轉 Markdown」是盡力而為，不保證還原原本的版面。
- Office 轉 PDF 需要電腦裡已經裝好 Microsoft Word、Excel 或 PowerPoint。

## 安裝

不需要先裝 Python，也不需要系統管理員權限。

1. 解壓縮 `ClockworkPDF-0.1.1-Windows.zip`。
2. 看一下裡面的 `QUICK_START.md`，然後執行 `Setup.exe`。
3. 裝好後程式會出現在系統匣，之後每次登入 Windows 都會自動啟動。

**解除安裝：** Windows「設定 → 應用程式」裡找到 Clockwork PDF 移除。你的設定和處理紀錄會保留。

## OCR（掃描檔認字）

- 內建**繁體中文和英文**，裝好就能用，不用另外下載任何東西。
- 想用其他語言：安裝時可以指定放語言資料的資料夾，或之後用下面的方式設定，再用診斷指令確認有沒有讀到：

```powershell
$env:CLOCKWORK_TESSDATA = 'D:\OCR\tessdata'
python -m clockwork_pdf --diagnose
```

語言資料的來源與授權寫在 `clockwork_pdf/resources/tessdata/PROVENANCE.md`。

---

## 給開發者

### 在自己電腦上跑起來

需要 Python 3.11 以上。

```powershell
python -m pip install -r requirements-dev.txt
python -m clockwork_pdf --diagnose   # 檢查環境和 OCR 語言資料
python -m clockwork_pdf --preview    # 直接顯示工具選單
python -m pytest                     # 跑自動測試
```

`--preview --category pages` 可以直接打開某一個工具頁。

### 用到的套件

| 用途 | 套件 |
| --- | --- |
| 視窗介面 | PySide6 Essentials |
| PDF 與圖片處理、OCR | PyMuPDF、Pillow |
| 轉 Word（還原版面） | pdf2docx、python-docx |
| 轉 PowerPoint、Excel | python-pptx、openpyxl |
| Office 轉 PDF | Windows COM 自動化（呼叫已安裝的 Microsoft Office） |

輸出檔一律存到你指定的資料夾，檔名不會蓋掉原檔。

### 打包與安裝腳本

| 檔案 | 做什麼 |
| --- | --- |
| `scripts/install_windows.ps1` | 從原始碼裝到自己電腦（需要網路下載套件）。先執行 `Set-ExecutionPolicy -Scope Process Bypass` |
| `scripts/uninstall_windows.ps1` | 移除程式和捷徑，預設保留使用者資料 |
| `scripts/build_windows.ps1` | 打包成單一 `.exe`、跑測試、產生原始碼 ZIP；有 Inno Setup 6.1+ 時也會做安裝程式 |
| `scripts/build_nsis.py` + `installer/clockwork_pdf.nsi` | 做內含 Python 的 Windows 安裝程式（需要 NSIS 3.x 與網路），會檢查 Python 檔案的雜湊值 |
| `scripts/package_release.py` | 把安裝程式和說明打包成發佈用 ZIP，並附 SHA-256 檢查碼 |
| `installer/clockwork_pdf.iss` | Inno Setup 安裝程式設定 |

### 還沒自動測到的部分

自動測試涵蓋 PDF、圖片、OCR、介面和按鍵判斷邏輯。以下需要在 Windows 11 實機手動確認：Office 轉 PDF、全域 Tab 鍵偵測、多螢幕、開機自動啟動、安裝程式本身。
