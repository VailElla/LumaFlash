<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Deutsch</strong> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Mit LumaFlash können Sie am Bildschirm das Auslösen mehrerer Blitze üben oder die Software eines Blitzgeräts, Funkauslösers oder Empfängers aktualisieren. Lassen Sie das USB-Kabel zunächst abgezogen. Die fett gedruckten chinesischen Bezeichnungen finden Sie so in der App.

## 1. App installieren

Laden Sie eine Datei herunter. Vergleichen Sie deren SHA-256-Prüfsumme mit dem Eintrag für denselben Dateinamen in `SHA256SUMS` auf der [Downloadseite](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4). Öffnen Sie die Datei nur bei Übereinstimmung.

- [Mac mit Apple-Chip](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg) — Öffnen Sie das DMG, ziehen Sie LumaFlash in den Ordner „Programme“ und starten Sie die App dort. Sie ist lokal signiert und hat keine Apple-Notarisierung.
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe) — Speichern und starten Sie die EXE-Datei. Sie hat keine Herausgebersignatur. Prüfen Sie bei einer Sperre die Quelle und Ihre Installationsrechte.
- [Android ab Version 8](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) — Öffnen Sie die signierte APK und folgen Sie den Anweisungen. Zum Anschließen eines Geräts braucht das Telefon USB-Host-Unterstützung (OTG).

Installieren Sie 2026.12.28.4 einmal manuell. Danach können Sie unter **应用更新** nach Updates suchen. Warten Sie, bis alle Vorgänge am Gerät abgeschlossen sind, bevor Sie die App neu starten oder das Android-Update bestätigen.

## 2. Ohne Geräte üben

Öffnen Sie **模拟引闪**. Der Sender steuert die Blitzleistung für jede Gruppe getrennt. Wenn Sie nur üben möchten, können Sie nach diesem Abschnitt aufhören.

- Am Computer klicken Sie auf **模拟试闪**. Gruppe A blitzt mit 1/16 und B mit 1/32 Leistung. Stellen Sie B auf **关闭** (Aus). Beim nächsten Test sollte nur A reagieren. Stellen Sie B wieder auf 1/32 und wechseln Sie beim Blitz B unter **型号与无线设置** auf Kanal 2. Mit **对齐频道和 ID** gleichen Sie Kanal und ID wieder an den Sender an.
- Wählen Sie auf dem Telefon A. Tippen Sie auf **全部跟随主控**, um Kanal und Gruppe abzugleichen, dann auf das Blitzsymbol am Sender. Tippen Sie auf einen Blitz, wechseln Sie zur Empfangsgruppe B und bestätigen Sie mit **应用**. Beim nächsten Auslösen von A bleibt dieser Blitz aus. Das Blitzsymbol am Blitzgerät testet nur dieses Gerät.

Auch ohne nachgebildetes Gerätedisplay können Sie die Funksteuerung üben. Die Simulation belegt weder die tatsächliche Lichtleistung noch die Kompatibilität.

## 3. Gerät und Kopplungscode bestimmen

Die Firmware ist das Programm im Gerät. Mit der falschen Version kann es unter Umständen nicht mehr starten. Lesen Sie die [Risikohinweise](../../DISCLAIMER.md) und halten Sie die passende Originaldatei und die Anleitung zur Wiederherstellung bereit.

1. Prüfen Sie am Gehäuse oder im Batteriefach die vollständige Modellbezeichnung, den Buchstaben für den Kameraanschluss und die Platinenrevision. Achten Sie beim AD200 Pro darauf, ob ein Aufkleber „Version A“ vorhanden ist, beim X2T auf Kennzeichnungen wie Z01 oder Z02. Verlassen Sie sich nicht allein auf Vorschläge oder Dateinamen.
2. Bei aktiver Kopplung verwenden Sender und Empfänger denselben vierstelligen KEY. Für ein komplett online geladenes Set können Sie den öffentlichen Standardwert `D798` beibehalten. Übernehmen Sie bei vorhandenen Geräten deren Code aus 0–9 und A–F. Die App passt unterstützte vollständige Downloads lokal an. Kanal und Funk-ID stellen Sie separat ein.
3. **X3 Pro N** — Das Herunterladen und der Probelauf ändern nichts am Gerät. Erst wenn Sie die Standardversion oder die [LumaSync-Testversion](../X3PRO-LUMASYNC.md) auf das Gerät schreiben, wird die Firmware des Blitzschuhs geändert. Um sie zu behalten, wählen Sie am Computer **制作增强固件 → 本机制作**, verwenden eine unterstützte V1.14-Datei und lassen **双芯片 TTL 试用** ausgeschaltet. Bluetooth-Weiterleitung und Reaktion echter Leuchten sind noch ungeprüft.

## 4. Datei vorbereiten und Ablauf testen

Mit der [**离线固件库**](../OFFLINE_LIBRARY.md) können Sie die Firmware ohne Internetzugang oder Basisdatei vorbereiten und testen. Der Standard-KEY ist `D798`. Wählen Sie am Computer das Modell und klicken Sie unter **使用离线固件** auf **获取并校验**. Wählen Sie auf Android zuerst **默认 KEY · D798** oder einen eigenen Code und tippen Sie dann auf **离线选择设备**. Ohne Bibliothek folgen Sie den Online-Schritten unten.

- Computer — Öffnen Sie **刷写固件**, suchen Sie etwa nach `X2T S Z01` und wählen Sie Modell und genaue Variante. Behalten Sie die Vorgabe oder wählen Sie **自定义 KEY**. Klicken Sie zum Herunterladen und Prüfen auf **获取并校验**. Sobald **文件校验通过** erscheint, testen Sie Datei und Ablauf mit **模拟刷写**.
- Android — Öffnen Sie **刷写固件**. Zum Ändern des Codes tippen Sie auf **联网 KEY · D798**, geben den Wert ein und wählen **使用自定义**. Wählen Sie unter **联网选择设备** Modell und Variante und für den normalen Einsatz gegebenenfalls **普通版**. Prüfen Sie **文件详情**. **模拟演练** zeigt nur den Fortschritt einer Übung. Wählen Sie nach jeder KEY-Änderung die Datei erneut aus.

Entpacken Sie bei einem [vollständigen ZIP-Archiv](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) die passende `.bin`-, `.dfu`- oder `.fri`-Datei und vergleichen Sie deren SHA-256 mit dem [Katalog](https://github.com/VailElla/LumaFlash/tree/firmware). Der Import über **已有完整固件 → 选择完整固件并校验** am Computer oder **导入本机文件** auf Android lässt den KEY unverändert. Lokale Erstellung und [mitgeliefertes Änderungspaket](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) verwenden `6B21`. Das Paket erfordert die genaue Basisdatei, beim Standard-iT32 und allen fünf V100-Varianten eine bestimmte erweiterte Version. Schreiben Sie niemals ein ZIP, ein Manifest oder eine `.lfp`-Datei direkt auf das Gerät.

## 5. Anschließen und schreiben

1. Sichern Sie die Stromversorgung, schließen Sie andere Updateprogramme und aktivieren Sie den Aktualisierungsmodus laut Geräteanleitung. Der USB-Auslösemodus des X3 ist dafür ungeeignet. Schließen Sie nur ein Gerät per USB-Datenkabel an und erlauben Sie unter Android den USB-Zugriff.
2. Wählen Sie **检查设备连接**. G1, G2 und ältere G3 melden eventuell nur das Updateverfahren. Bei Abweichungen oder Unsicherheit halten Sie hier an und gehen Sie nicht zum Schreiben über. Nach erneutem Anschließen, einem Dateiwechsel oder zwei Minuten am Computer erneut prüfen.
3. **Nur Android.** Bei G1, G2 und älteren G3 ist eine manuelle Prüfung erforderlich. Erscheint auf der Verbindungsseite **已核实机身型号、卡口、硬件版本与当前固件一致**, vergleichen Sie Modell, Kameraanschluss und Platinenrevision mit der Firmware. Setzen Sie das Häkchen nur bei Übereinstimmung, um fortzufahren.
4. Öffnen Sie mit **核对并写入真机** den Bestätigungsdialog und prüfen Sie Gerät und Datei erneut. Bei Abweichungen oder Zweifeln wählen Sie **取消**. Wenn alles stimmt, setzen Sie nur am Computer das Häkchen im Dialog. Auf beiden Plattformen starten Sie mit **确认写入真机**. Lassen Sie bis zum Abschluss Stromversorgung, Kabel und App unverändert.
5. Starten Sie das Gerät wie angegeben neu und prüfen Sie Version und Funktionen. Bleibt der Status unklar, halten Sie die Verbindung aufrecht. Beachten Sie nach einem bestätigten Abbruch die Wiederherstellungsanleitung.

[App-Updates](../APP_UPDATES.md) · [Ausführliche Anleitung auf Chinesisch](../USAGE.zh-CN.md) · [Erstellung aus dem Quellcode](../FIRMWARE.md)

> [!IMPORTANT]
> Unsere Zeit für die Wartung ist begrenzt. **Wir bearbeiten nur Fehlermeldungen und beantworten keine Fragen zur Bedienung.** Bitte lesen Sie bei Fragen die Dokumentation oder fragen Sie einen KI-Assistenten. Vielen Dank für Ihr Verständnis.

- [Entwicklung](../DEVELOPMENT.zh-CN.md) · [Funktionen und Voreinstellungen](../FEATURES.md) · [Auslösung und Belichtung](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Quellcodelizenz [GPL-3.0-or-later](../../LICENSE) · [Mitwirkende](../../NOTICE) · [Rechte und Kontakt](../../LEGAL.md)
