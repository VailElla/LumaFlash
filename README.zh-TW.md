<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>繁體中文</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash 可用來建置及驗證閃光燈、引閃器與接收器的韌體，涵蓋三種更新通訊協定與 **125 個硬體目標**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下載刷寫程式**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.1) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.1/LumaFlash-2026.12.28.1-Android.apk) · [韌體更新包](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## 選擇韌體

1. 請在清單中核對型號、接環、電路板版本與基礎韌體版本。同一型號可能有多種硬體版本。
2. 用[桌面燒錄工具](flasher/ONLINE.md)或 [Android 應用程式](android_flasher/README.md)下載變更檔。依照提示選取您有權使用的基礎韌體或基準檔。程式會在本機合成韌體，核對 SHA-256 後快取結果。
3. 若要離線使用，請下載 `LumaFlash-<version>.zip` 和對應的 `.zip.sha256` 檔。先核對整包雜湊值再解壓縮。封裝內的 `SHA256SUMS` 涵蓋清單與 125 份變更檔。請依照[離線說明](docs/PUBLIC_RELEASE.md)產生指定目標的韌體。

> [寫入前](DISCLAIMER.md)請核對機身上的硬體標示，尤其是 AD200 Pro 與 X2T。手動選版可以略過型號警告。離線驗證無法確認實機相容性。

## 不接裝置也能試用 Studio

在專案根目錄以 Python 3.12 執行下列指令，再用瀏覽器開啟 `http://127.0.0.1:18780/?mock=1`。示範模式無須 USB 裝置或韌體檔案。

```sh
python studio/server.py --port 18780
```

## 從原始碼建置

發布套件不含基礎韌體或可直接寫入的映像檔。V100 系列的 5 個目標與標準版 iT32 需要另外準備指定的基準檔。若要完整重建，請依[建置指南](docs/FIRMWARE.md)備妥工具鏈及輸入檔。通用設定使用公開配對值 `6B21`。如需自訂配對值，請使用[命令列工具](keypatch/README.md)。

- [開發指南](docs/DEVELOPMENT.zh-CN.md) · [功能與預設](docs/FEATURES.md) · [觸發與曝光](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

原始碼授權 [GPL-3.0-or-later](LICENSE) · [貢獻者](NOTICE) · [權利與聯絡方式](LEGAL.md)
