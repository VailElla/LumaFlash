<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <strong>日本語</strong> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> メンテナンスに充てられる時間が限られているため、**不具合の報告にのみ対応し、使い方に関するご質問にはお答えしていません。** 操作に迷った場合は、ドキュメントをご覧いただくか、AI にご相談ください。ご理解のほどよろしくお願いいたします。

LumaFlash は、ストロボ、ワイヤレストリガー、受信機のファームウェアをビルドし、検証するツールです。3 種類の更新プロトコルと **125 通りのハードウェア構成**に対応します。

**G1** × 20 · **G2** × 19 · **G3** × 86

[**アプリをダウンロード**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.3) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.3/LumaFlash-2026.12.28.3-Android.apk) · [ファームウェア更新パッケージ](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## ファームウェアの選び方

1. マニフェストで機種、マウント、基板のリビジョン、ベースとなるファームウェアのバージョンを確認します。同一機種でも基板が異なる場合があります。
2. [デスクトップ版](../../flasher/ONLINE.md)と [Android 版](../../android_flasher/README.md)では、ペアリングキー `D798` の完全なイメージをダウンロードできます。X3 Pro N はどちらの配布版もシューのファームウェアを書き換えます。維持するには、PC でデュアルチップ TTL をオフにしてローカルで作成してください。
3. オフラインで使う場合は [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) と対応する `.zip.sha256` を入手し、ハッシュ値を照合してから展開します。中の `SHA256SUMS` でマニフェストと全 125 件の差分を検証できます。個別の生成方法は[オフライン手順](../PUBLIC_RELEASE.md)をご覧ください。

> [書き込む前に](../../DISCLAIMER.md)本体のハードウェア表記を確認してください。特に AD200 Pro と X2T では注意が必要です。手動選択では機種の警告を無視できるため、オフライン検証だけでは実機との互換性を判断できません。

## 機器を接続せずに Studio を試す

プロジェクトのルートで Python 3.12 を使って次のコマンドを実行し、ブラウザーで `http://127.0.0.1:18780/?view=practice` を開きます。デモには USB 機器もファームウェアも不要です。

```sh
python studio/server.py --port 18780
```

## ソースからビルドする

配布物にはベースファームウェアも書き込み用イメージも含まれません。V100 の 5 構成と標準版 iT32 には、別途指定のベースファイルが必要です。すべてを再ビルドするには[ビルドガイド](../FIRMWARE.md)に沿ってツールと入力ファイルを用意します。共通版のペアリング値は公開値 `6B21` です。独自の値には [CLI](../../keypatch/README.md) を使用します。

- [開発ガイド](../DEVELOPMENT.zh-CN.md) · [機能とプリセット](../FEATURES.md) · [発光と露出](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

ソースのライセンス [GPL-3.0-or-later](../../LICENSE) · [クレジット](../../NOTICE) · [権利と連絡先](../../LEGAL.md)
