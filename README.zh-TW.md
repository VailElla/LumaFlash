<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>繁體中文</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash 可用來建置及驗證閃光燈、引閃器與接收器的韌體，涵蓋三種更新通訊協定與 **125 個硬體目標**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下載最新版本**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## 選擇韌體

1. 請在清單中核對型號、接環、電路板版本與基礎韌體版本。同一型號可能有多種硬體版本。
2. 用[桌面燒錄工具](flasher/ONLINE.md)或 [Android 應用程式](android_flasher/README.md)搜尋同一份目錄。兩者都會驗證並快取所選檔案，離線時仍可載入。
3. 手動下載時，請選擇 `LumaFlash-<version>.zip` 與同名的 `.zip.sha256` 檔。先核對整包的雜湊值再解壓縮。封裝內的 `SHA256SUMS` 可驗證清單及全部 125 個映像檔。

> [寫入前](DISCLAIMER.md)請核對機身上的硬體標示，尤其是 AD200 Pro 與 X2T。手動選版可以略過型號警告。離線驗證無法確認實機相容性。

## 不接裝置也能試用 Studio

在專案根目錄以 Python 3.12 執行下列指令，再用瀏覽器開啟 `http://127.0.0.1:18780/?mock=1`。示範模式無須 USB 裝置或韌體檔案。

```sh
python studio/server.py --port 18780
```

## 從原始碼建置

請依照[建置指南](docs/FIRMWARE.md)備妥工具鏈與您有權使用的輸入檔。整包收錄以第三方韌體為基礎的修改版映像檔，未附未經修改的基礎韌體。通用版採用公開配對值 `6B21`。如需自訂配對值，請使用[命令列工具](keypatch/README.md)。

- [開發指南](docs/DEVELOPMENT.zh-CN.md) · [功能與預設](docs/FEATURES.md) · [觸發與曝光](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

原始碼授權 [GPL-3.0-or-later](LICENSE) · [貢獻者](NOTICE) · [權利與聯絡方式](LEGAL.md)
