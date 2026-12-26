<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <strong>Français</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash permet de compiler et de vérifier les micrologiciels des flashs, déclencheurs radio et récepteurs. Il couvre **125 configurations matérielles** et trois protocoles de mise à jour.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Télécharger la dernière version**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Choisir une image

1. Dans le manifeste, vérifiez le modèle, la monture, la révision de la carte et la version du micrologiciel de base. Un même modèle peut avoir plusieurs révisions matérielles.
2. [L’outil de bureau](flasher/ONLINE.md) et [l’application Android](android_flasher/README.md) consultent le même catalogue. Tous deux vérifient le fichier choisi et le mettent en cache pour une utilisation hors ligne.
3. Pour un téléchargement manuel, récupérez `LumaFlash-<version>.zip` et le fichier `.zip.sha256` associé. Comparez l’empreinte du ZIP avant de le décompresser. Le fichier `SHA256SUMS` permet de vérifier le manifeste et les 125 images.

> [Avant toute écriture](DISCLAIMER.md), vérifiez la référence de la carte sur l’appareil, en particulier pour les AD200 Pro et X2T. La sélection manuelle permet de passer outre une alerte de modèle. La vérification hors ligne ne garantit pas la compatibilité avec votre appareil.

## Essayer Studio sans matériel

À la racine du projet, lancez la commande ci-dessous avec Python 3.12, puis ouvrez `http://127.0.0.1:18780/?mock=1` dans un navigateur. La démo fonctionne sans périphérique USB ni fichier de micrologiciel.

```sh
python studio/server.py --port 18780
```

## Compiler à partir des sources

Suivez le [guide de compilation](docs/FIRMWARE.md) pour préparer les outils et les fichiers que vous êtes autorisé à utiliser. Le ZIP contient des images modifiées à partir de micrologiciels tiers. Les fichiers d’origine non modifiés en sont exclus. La version commune utilise la valeur d’appairage publique `6B21`. Pour choisir une autre valeur, utilisez la [ligne de commande](keypatch/README.md).

- [Guide de développement](docs/DEVELOPMENT.zh-CN.md) · [Fonctions et préréglages](docs/FEATURES.md) · [Déclenchement et exposition](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Licence du code [GPL-3.0-or-later](LICENSE) · [Contributions](NOTICE) · [Droits et contact](LEGAL.md)
