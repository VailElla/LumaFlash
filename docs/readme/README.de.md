<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Deutsch</strong> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> Unsere Zeit für die Wartung ist begrenzt. **Wir bearbeiten nur Fehlermeldungen und beantworten keine Fragen zur Bedienung.** Bitte lesen Sie bei Fragen die Dokumentation oder fragen Sie einen KI-Assistenten. Vielen Dank für Ihr Verständnis.

Mit LumaFlash lässt sich Firmware für Blitzgeräte, Funkauslöser und Empfänger erstellen und prüfen. Das Projekt umfasst **125 Hardwarevarianten** mit drei Update-Protokollen.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Apps herunterladen**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) · [Firmware-Updates](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## Passende Firmware wählen

1. Modell, Anschluss, Platinenrevision und Version der Basisfirmware mit dem Manifest abgleichen. Für ein Modell kann es mehrere Platinenrevisionen geben.
2. [Desktop](../../flasher/ONLINE.md) und [Android](../../android_flasher/README.md) laden das vollständige Abbild mit dem Kopplungswert `D798` herunter. Beide X3 Pro N-Varianten ändern die Blitzschuh-Firmware. Um sie zu behalten, lokal am Computer mit deaktiviertem Dual-Chip-TTL bauen.
3. Für die Offline-Nutzung [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) und die zugehörige `.zip.sha256`-Datei herunterladen. Vor dem Entpacken die Prüfsumme vergleichen. Die enthaltene Datei `SHA256SUMS` deckt das Manifest und alle 125 Änderungsdateien ab. Die [Offline-Anleitung](../PUBLIC_RELEASE.md) beschreibt die Erstellung eines einzelnen Abbilds.

> [Vor dem Schreiben](../../DISCLAIMER.md) die Hardwarekennzeichnung am Gerät prüfen, besonders bei AD200 Pro und X2T. Bei manueller Auswahl lässt sich eine Modellwarnung übergehen. Eine Offline-Prüfung kann die Kompatibilität mit dem eigenen Gerät nicht bestätigen.

## Studio ohne Gerät ausprobieren

Den folgenden Befehl mit Python 3.12 im Projektverzeichnis ausführen und `http://127.0.0.1:18780/?view=practice` im Browser öffnen. Die Demo benötigt weder USB-Geräte noch Firmware-Dateien.

```sh
python studio/server.py --port 18780
```

## Aus dem Quellcode bauen

Das Paket enthält weder Basisfirmware noch direkt installierbare Abbilder. Die fünf V100-Varianten und der Standard-iT32 benötigen jeweils eine gesonderte Basisdatei. Der [Build-Leitfaden](../FIRMWARE.md) beschreibt den vollständigen Build. Das Standardprofil verwendet den öffentlichen Kopplungswert `6B21`. Ein eigener Wert lässt sich über die [Kommandozeile](../../keypatch/README.md) festlegen.

- [Entwicklung](../DEVELOPMENT.zh-CN.md) · [Funktionen und Voreinstellungen](../FEATURES.md) · [Auslösung und Belichtung](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Quellcodelizenz [GPL-3.0-or-later](../../LICENSE) · [Mitwirkende](../../NOTICE) · [Rechte und Kontakt](../../LEGAL.md)
