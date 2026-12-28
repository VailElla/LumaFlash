<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <strong>繁體中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> 維護者的時間與精力有限，**只處理 Bug 回報，無法提供使用上的個別解答**。如有操作疑問，請自行查閱[使用指南（簡體中文）](../USAGE.zh-CN.md)等資料，或詢問 AI。感謝理解！

LumaFlash 可用來建置及驗證閃光燈、引閃器與接收器的韌體，涵蓋三種更新通訊協定與 **125 個硬體目標**。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**下載刷寫程式**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) · [韌體更新包](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## 選擇韌體

1. 請在清單中核對型號、接環、電路板版本與基礎韌體版本。同一型號可能有多種硬體版本。
2. [桌面版](../../flasher/ONLINE.md)和 [Android 版](../../android_flasher/README.md)可直接下載完整韌體，預設配對值為 `D798`。X3 Pro N 的兩個下載版都會改寫熱靴韌體。若要保留，請在電腦上關閉雙晶片 TTL 後於本機製作。
3. 若要離線使用，請下載 [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) 和對應的 `.zip.sha256` 檔。先核對整包雜湊值再解壓縮。封裝內的 `SHA256SUMS` 涵蓋清單與 125 份變更檔。請依照[離線說明](../PUBLIC_RELEASE.md)產生指定目標的韌體。

> [寫入前](../../DISCLAIMER.md)請核對機身上的硬體標示，尤其是 AD200 Pro 與 X2T。手動選版可以略過型號警告。離線驗證無法確認實機相容性。

## 不接裝置也能試用 Studio

在專案根目錄以 Python 3.12 執行下列指令，再用瀏覽器開啟 `http://127.0.0.1:18780/?view=practice`。示範模式無須 USB 裝置或韌體檔案。

```sh
python studio/server.py --port 18780
```

## 從原始碼建置

發布套件不含基礎韌體或可直接寫入的映像檔。V100 系列的 5 個目標與標準版 iT32 需要另外準備指定的基準檔。若要完整重建，請依[建置指南](../FIRMWARE.md)備妥工具鏈及輸入檔。通用設定使用公開配對值 `6B21`。如需自訂配對值，請使用[命令列工具](../../keypatch/README.md)。

- [開發指南](../DEVELOPMENT.zh-CN.md) · [功能與預設](../FEATURES.md) · [觸發與曝光](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

原始碼授權 [GPL-3.0-or-later](../../LICENSE) · [貢獻者](../../NOTICE) · [權利與聯絡方式](../../LEGAL.md)
