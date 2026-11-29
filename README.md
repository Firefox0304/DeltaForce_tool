# 三角洲行動 批量序號兌換工具

匯入憑證、貼上序號，批量兌換並即時顯示結果。憑證只存在記憶體，不會寫入任何檔案，匯出的 CSV 也不含憑證。僅支援 Windows。

## 獲取登入憑證

使用本工具前需要先前往[DeltaForce兌換中心](https://redeem.df.garena.sg/zh-tw/cdkgarena.html)，並且使用Chrome擴充功能[Get cookies.txt LOCALLY](https://chromewebstore.google.com/detail/cclelndahbckbenkjhflpdbgdldlbecc?utm_source=item-share-cb)取得Cookies.txt

### 取得登入憑證-詳細操作步驟
1. 前往[DeltaForce兌換中心](https://redeem.df.garena.sg/zh-tw/cdkgarena.html)
2. 登入後點選擴充功能圖標(於左上角，一個像小房子的)
3. 點擊"Export All Cookies"按鈕以取得登入憑證

## 執行缺少任何套件時

    pip install -r requirements.txt
    pythonw df_redeem_tool.pyw

缺少 pywebview 或 requests 時，啟動器會自動 pip 安裝。

匯入方式：可用按鈕選檔，或直接把 .txt 拖進視窗。第一行含 `# Netscape HTTP Cookie File` 的檔案會當成憑證，其他 .txt 當成序號。
鍵盤：焦點不在序號欄時，↑↓ 調整兌換間隔（每次 0.5 秒）。

## 資料夾結構

    df_redeem_tool.pyw   啟動器
    modules/             redeem.py（核心邏輯）、webui.py（橋接）、winshell.py（標題列與視窗控制）、crashlog.py
    web/                 index.html、style.css、app.js
    fonts/               Noto Sans TC（OFL 授權）
    assets/              Logo 與 icon.ico
    tests/               單元測試（python -m unittest discover -s tests -t .）
    crash_log/           只有出錯時才會建立

## crash_log

- Python 例外、網頁錯誤、背景執行緒錯誤：發生當下才建立 `crash_log/` 並寫入。
- 程式直接當掉：先記在系統暫存資料夾，下次啟動發現有內容才搬進 `crash_log/`。
- 最多保留 20 個檔案。