<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <strong>Français</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash permet de simuler le déclenchement de plusieurs flashs et de mettre à jour un flash, un émetteur ou un récepteur. Commencez sans câble USB. Les noms en chinois et en gras reprennent les boutons de l’application.

## 1. Installer l’application

Téléchargez un seul fichier. Comparez son empreinte SHA-256 avec la ligne du même nom dans `SHA256SUMS` sur la [page de téléchargement](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4). Si les valeurs diffèrent, n’ouvrez pas le fichier.

- [Mac avec puce Apple](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg) — Ouvrez le DMG, glissez LumaFlash dans Applications et lancez-le depuis ce dossier. La signature est locale, sans notarisation Apple.
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe) — Enregistrez puis lancez le fichier EXE. Il ne porte pas de signature d’éditeur. En cas de blocage, vérifiez la provenance du fichier et vos droits d’installation.
- [Android 8 ou version ultérieure](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) — Ouvrez l’APK signé et suivez les indications. Pour connecter un appareil réel, le téléphone doit prendre en charge le mode hôte USB (OTG).

Installez d’abord la version 2026.12.28.4 manuellement. Ensuite, vérifiez les mises à jour dans **应用更新**. Attendez la fin des opérations avant de relancer l’application ou de confirmer l’installation sur Android.

## 2. Essayer sans matériel

Ouvrez **模拟引闪**. L’émetteur règle la puissance par groupe de flashs. Pour un simple essai, vous pouvez vous arrêter à cette étape.

- Sur ordinateur, cliquez sur **模拟试闪**. Le groupe A se déclenche à 1/16 et le groupe B à 1/32. Réglez B sur **关闭** (arrêt) et recommencez. Seul A doit réagir. Remettez B à 1/32, puis sélectionnez le canal 2 dans **型号与无线设置** du flash B. Cliquez sur **对齐频道和 ID** pour rétablir le canal et l’identifiant de l’émetteur.
- Sur Android, sélectionnez A, touchez **全部跟随主控** pour aligner le canal et le groupe, puis touchez l’éclair de l’émetteur. Touchez un flash, passez-le dans le groupe B et validez avec **应用**. Il ne réagira plus au déclenchement du groupe A. L’éclair d’un flash ne teste que ce flash.

La simulation radio reste possible sans affichage de l’écran de l’appareil. Elle ne garantit ni la puissance lumineuse réelle ni la compatibilité.

## 3. Vérifier le modèle et le code d’appairage

Le micrologiciel est le programme qui fait fonctionner l’appareil. Une mauvaise version peut empêcher le démarrage. Lisez les [précautions](../../DISCLAIMER.md) et conservez le fichier d’origine et la procédure de restauration.

1. Relevez sur le boîtier ou dans le compartiment des piles le modèle complet, la lettre de la monture et la version de la carte électronique. Vérifiez la présence ou l’absence de l’étiquette Version A sur l’AD200 Pro et les repères Z01 ou Z02 sur le X2T. Une suggestion automatique ou un nom de fichier ne suffit pas.
2. Quand l’appairage est actif, l’émetteur et les récepteurs doivent partager la même KEY de quatre caractères. Pour un ensemble entièrement téléchargé en ligne, gardez la valeur publique `D798`. Pour compléter un ensemble existant, reprenez son code (0–9 et A–F). L’application le modifie localement sur les téléchargements complets compatibles. Le canal et l’identifiant radio se règlent séparément.
3. **X3 Pro N** — Le téléchargement et la simulation ne modifient pas l’appareil. Seule l’écriture de la version standard ou de la [version d’essai LumaSync](../X3PRO-LUMASYNC.md) sur l’appareil modifie le micrologiciel de la griffe de connexion à l’appareil photo. Pour le conserver, utilisez **制作增强固件 → 本机制作** sur ordinateur avec un fichier V1.14 compatible et **双芯片 TTL 试用** désactivé. Le relais Bluetooth et la réaction des éclairages réels restent à vérifier.

## 4. Préparer le fichier et simuler l’écriture

Si [**离线固件库**](../OFFLINE_LIBRARY.md) apparaît, vous pouvez préparer le fichier et simuler l’écriture hors ligne, sans fichier de base. La KEY par défaut est `D798`. Sur ordinateur, sélectionnez le modèle puis cliquez sur **获取并校验** sous **使用离线固件**. Sur Android, gardez **默认 KEY · D798** ou personnalisez le code avant de toucher **离线选择设备**. Sans cette bibliothèque, suivez les étapes en ligne ci-dessous.

- Sur ordinateur, ouvrez **刷写固件**. Recherchez par exemple `X2T S Z01`, puis choisissez le modèle et sa variante exacte. Gardez la valeur proposée ou choisissez **自定义 KEY**. Cliquez sur **获取并校验** pour télécharger et vérifier. À l’affichage de **文件校验通过**, cliquez sur **模拟刷写** pour tester le fichier et les étapes.
- Sur Android, ouvrez **刷写固件**. Si nécessaire, touchez **联网 KEY · D798**, saisissez le code et validez avec **使用自定义**. Sous **联网选择设备**, choisissez le modèle et la version, puis **普通版** pour l’usage courant si ce choix apparaît. Vérifiez **文件详情** et touchez **模拟演练** pour voir la progression simulée. Après un changement de KEY, sélectionnez à nouveau le fichier.

Pour utiliser une [archive complète](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1), extrayez le fichier `.bin`, `.dfu` ou `.fri` correspondant et comparez son empreinte SHA-256 avec celle du [catalogue](https://github.com/VailElla/LumaFlash/tree/firmware). Choisissez **已有完整固件 → 选择完整固件并校验** sur ordinateur ou **导入本机文件** sur Android. L’importation conserve la KEY. La création locale et le [paquet de modifications fourni](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) utilisent `6B21`. Ce paquet exige le fichier de base exact, une version améliorée précise pour l’iT32 standard et les cinq variantes V100. N’écrivez jamais directement un ZIP, un manifeste ou un fichier `.lfp`.

## 5. Connecter et mettre à jour l’appareil

1. Assurez une alimentation stable, fermez les autres logiciels de mise à jour et activez le mode de mise à jour selon la notice. Le mode de déclenchement USB du X3 ne convient pas. Branchez un seul appareil avec un câble de données et autorisez l’accès USB sur Android.
2. Cliquez sur **检查设备连接**. Les appareils G1, G2 et anciens G3 peuvent signaler uniquement le mode de mise à jour. En cas de doute ou d’écart avec les étiquettes, arrêtez-vous ici et ne passez pas à l’écriture. Recommencez le contrôle après reconnexion, changement de fichier ou deux minutes sur ordinateur.
3. **Sur Android uniquement.** Les appareils G1, G2 et anciens G3 exigent une vérification manuelle. Si **已核实机身型号、卡口、硬件版本与当前固件一致** apparaît sur l’écran de connexion, vérifiez le modèle, la monture et la version de la carte électronique. Cochez cette case pour continuer uniquement si tout correspond au micrologiciel.
4. Cliquez sur **核对并写入真机** pour ouvrir la fenêtre de confirmation. Vérifiez à nouveau l’appareil et le fichier. En cas de doute ou de différence, cliquez sur **取消**. Si tout correspond, cochez la case de cette fenêtre sur ordinateur uniquement. Sur les deux plateformes, lancez l’écriture avec **确认写入真机**. Ne coupez pas l’alimentation, ne débranchez rien et laissez l’application ouverte jusqu’à la fin.
5. Redémarrez selon la notice et vérifiez la version et les fonctions. Si l’état est inconnu, maintenez la connexion. En cas d’interruption confirmée, consultez la procédure de restauration.

[Mise à jour de l’application](../APP_UPDATES.md) · [Guide détaillé en chinois](../USAGE.zh-CN.md) · [Compilation](../FIRMWARE.md)

> [!IMPORTANT]
> Notre temps de maintenance est limité. **Nous traitons uniquement les signalements de bugs et ne répondons pas aux questions d’utilisation.** Pour savoir comment utiliser LumaFlash, consultez la documentation ou demandez à un assistant IA. Merci de votre compréhension.

- [Guide de développement](../DEVELOPMENT.zh-CN.md) · [Fonctions et préréglages](../FEATURES.md) · [Déclenchement et exposition](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Licence du code [GPL-3.0-or-later](../../LICENSE) · [Contributions](../../NOTICE) · [Droits et contact](../../LEGAL.md)
