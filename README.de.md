<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Deutsch</strong> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Mit LumaFlash lässt sich Firmware für Blitzgeräte, Funkauslöser und Empfänger erstellen und prüfen. Das Projekt umfasst **125 Hardwarevarianten** mit drei Update-Protokollen.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Aktuelle Version herunterladen**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Passende Firmware wählen

1. Modell, Anschluss, Platinenrevision und Version der Basisfirmware mit dem Manifest abgleichen. Für ein Modell kann es mehrere Platinenrevisionen geben.
2. Das [Desktop-Programm](flasher/ONLINE.md) und die [Android-App](android_flasher/README.md) verwenden denselben Katalog. Beide prüfen die ausgewählte Datei und speichern sie für die Offline-Nutzung zwischen.
3. Für den manuellen Download `LumaFlash-<version>.zip` und die zugehörige `.zip.sha256`-Datei wählen. Vor dem Entpacken die Prüfsumme des ZIP-Archivs vergleichen. Die enthaltene Datei `SHA256SUMS` deckt das Manifest und alle 125 Firmware-Abbilder ab.

> [Vor dem Schreiben](DISCLAIMER.md) die Hardwarekennzeichnung am Gerät prüfen, besonders bei AD200 Pro und X2T. Bei manueller Auswahl lässt sich eine Modellwarnung übergehen. Eine Offline-Prüfung kann die Kompatibilität mit dem eigenen Gerät nicht bestätigen.

## Studio ohne Gerät ausprobieren

Den folgenden Befehl mit Python 3.12 im Projektverzeichnis ausführen und `http://127.0.0.1:18780/?mock=1` im Browser öffnen. Die Demo benötigt weder USB-Geräte noch Firmware-Dateien.

```sh
python studio/server.py --port 18780
```

## Aus dem Quellcode bauen

Der [Build-Leitfaden](docs/FIRMWARE.md) beschreibt die benötigten Werkzeuge und Eingabedateien. Nur Dateien verwenden, für die eine Nutzungsberechtigung besteht. Das ZIP-Archiv enthält geänderte Firmware-Abbilder auf Basis von Drittsoftware. Unveränderte Eingabedateien sind ausgeschlossen. Die Standardversion verwendet den öffentlichen Kopplungswert `6B21`. Ein eigener Wert lässt sich über die [Kommandozeile](keypatch/README.md) festlegen.

- [Entwicklung](docs/DEVELOPMENT.zh-CN.md) · [Funktionen und Voreinstellungen](docs/FEATURES.md) · [Auslösung und Belichtung](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Quellcodelizenz [GPL-3.0-or-later](LICENSE) · [Mitwirkende](NOTICE) · [Rechte und Kontakt](LEGAL.md)
