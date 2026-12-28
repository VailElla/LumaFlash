<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <strong>繁體中文</strong> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

你可以用 LumaFlash 練習讓多盞閃光燈一起閃，也可以更新閃光燈、引閃器或接收器裡的程式。先別接 USB。下文按鈕保留介面上的簡體字，方便對照。

## 1. 下載與安裝

只需下載一個應用程式。請在[發行頁](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4)展開 **Assets**，將下載檔案的 SHA-256（檔案指紋）與 `SHA256SUMS` 裡的同名項目比對。不一致就不要開啟。

- [Mac（Apple 晶片）](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg)　打開 DMG，把 LumaFlash 拖進「應用程式」，從那裡開啟。此版本只在本機簽署，未經 Apple 公證。
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe)　儲存並執行 EXE。此檔案沒有發行者簽章。系統攔截時，請先確認來源與安裝權限。
- [Android 8.0 以上](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk)　點選已簽署的 APK，依系統提示安裝。連接實機需要支援 USB OTG 的手機和可傳輸資料的線材。

首次升級到 2026.12.28.4 請手動安裝。之後可在 **应用更新** 檢查新版。等器材操作結束後，再重新開啟電腦版或確認 Android 安裝。

## 2. 不接器材，練習引閃

開啟 **模拟引闪**。主控發出指令，燈具按群組接收功率設定。只想練習，做到這裡就可以了。

- 電腦點 **模拟试闪**，A 組是 1/16，B 組是 1/32。把 B 組設為 **关闭** 再試，應該只剩 A 組閃。將 B 組調回 1/32，在這盞燈的 **型号与无线设置** 把頻道改成 2，觀察結果，再點 **对齐频道和 ID** 恢復同步。
- 手機選 A 組，點 **全部跟随主控** 讓所有燈的頻道與組別一致，按主控的閃電鍵。輕點一盞燈，把接收組改成 B，點 **应用**。主控再發 A 組時，這盞燈就不會跟著閃。燈具上的閃電鍵只測試該燈。

沒有裝置畫面也可以模擬無線操作。模擬結果無法證明實際出光量、同步時機或相容性。

## 3. 先看機身，再選配對 KEY

韌體是器材內部執行的程式。刷錯版本可能無法開機。請先閱讀[風險說明](../../DISCLAIMER.md)，保存對應的原廠韌體與復原方法。

1. 核對機身、電池槽上的完整型號、相機接環代號與電路板版本。AD200 Pro 要看有沒有 Version A 貼紙，X2T 要看接環和 Z01、Z02 等標記。別只看檔名或自動建議。
2. KEY 是啟用配對時主控和接收端共用的四碼。整套都用線上完整韌體，可保留公開的 `D798`。加入現有器材時沿用原值，限 0–9 和 A–F 共四碼。自訂值只在本機套用於支援配對的線上完整韌體。頻道和無線 ID 另行設定。
3. **X3 Pro N** 的普通版與 [LumaSync 聯動試用版](../X3PRO-LUMASYNC.md)都包含熱靴變更。下載和演練不會改動器材，只有實際寫入其中一版，才會改寫熱靴（連接相機的部分）的韌體。要保留熱靴韌體，請在電腦選 **制作增强固件 → 本机制作**，提供支援的 V1.14，保持 **双芯片 TTL 试用** 關閉。藍牙轉送與實燈反應仍待驗證。

## 4. 準備韌體並演練

- 電腦開啟 **刷写固件**，搜尋例如 `X2T S Z01`，先選型號，再選接環與板型。保留預設值或選 **自定义 KEY**，點 **获取并校验**。看到 **文件校验通过** 後，點 **模拟刷写** 檢查檔案與步驟。
- 手機開啟 **刷写固件**。要改 KEY，先點 **联网 KEY · D798**，輸入後點 **使用自定义**。點 **联网选择设备** 選機身和版本，如有選項，一般使用選 **普通版**。到 **文件详情** 核對檔案，再點 **模拟演练**。手機只示範進度。更換 KEY 後請重新選檔。

已有檔案時，先解壓縮[完整韌體 ZIP](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1)，依[目錄](https://github.com/VailElla/LumaFlash/tree/firmware)的 SHA-256 核對單一 `.bin`、`.dfu` 或 `.fri`。電腦選 **已有完整固件 → 选择完整固件并校验**，手機選 **导入本机文件**。匯入不會改 KEY。本機製作及[隨附差分包](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1)使用 `6B21`。差分包只有變更內容，須提供完全相符的原始檔，普通版 iT32 及五款 V100 需指定的增強版。不可直接寫入 ZIP、清單或 `.lfp`。

## 5. 連接與寫入

1. 確保供電穩定，關閉其他更新工具，依器材說明進入韌體升級模式。X3 的 USB 引閃模式無法升級。用資料線只接一台，手機請允許 USB 存取。
2. 點 **检查设备连接**。G1、G2 和早期 G3 可能只回報升級方式。逐項核對機身，若有不符或不確定，請停在這裡，不要進入寫入步驟。換檔、重連或電腦超過兩分鐘都要重新檢查。
3. **僅限 Android**　G1、G2 和早期 G3 等裝置需要手動核對。若連線頁面顯示 **已核实机身型号、卡口、硬件版本与当前固件一致**，請先確認型號、接環和電路板版本都與韌體相符，再勾選這一項，才能進入下一步。
4. 點 **核对并写入真机** 開啟寫入確認視窗，再次核對檔案和裝置。若有不符或仍有疑問，點 **取消**。核對無誤後，只有電腦版需要在確認視窗內勾選。兩個平台都要點 **确认写入真机** 才會開始寫入。完成前請勿斷電、拔線或退出。狀態不明請維持連線。
5. 完成後依說明重新開機，核對版本與功能。中斷時先查復原步驟，切勿用相近版本重試。

[應用程式更新](../APP_UPDATES.md) · [詳細步驟與排錯（簡體中文）](../USAGE.zh-CN.md) · [從原始碼建置](../FIRMWARE.md)

> [!IMPORTANT]
> 維護者的時間與精力有限，**只處理 Bug 回報，無法提供使用上的個別解答**。如有操作疑問，請自行查閱[使用指南（簡體中文）](../USAGE.zh-CN.md)等資料，或詢問 AI。感謝理解！

- [開發指南](../DEVELOPMENT.zh-CN.md) · [功能與預設](../FEATURES.md) · [觸發與曝光](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

原始碼授權 [GPL-3.0-or-later](../../LICENSE) · [貢獻者](../../NOTICE) · [權利與聯絡方式](../../LEGAL.md)
