<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <strong>Português</strong>
</p>

> [!IMPORTANT]
> Nosso tempo para manutenção é limitado. **Só tratamos de relatos de bugs e não respondemos a dúvidas de uso.** Para saber como usar o LumaFlash, consulte a documentação ou pergunte a um assistente de IA. Agradecemos a compreensão.

O LumaFlash permite compilar e verificar firmware para flashes, disparadores de rádio e receptores. O projeto abrange **125 configurações de hardware** e três protocolos de atualização.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Baixar aplicativos**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.3) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.3/LumaFlash-2026.12.28.3-Android.apk) · [Atualizações de firmware](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## Como escolher uma imagem

1. Confira no manifesto o modelo, a montagem, a revisão da placa e a versão do firmware de base. Um mesmo modelo pode ter várias revisões de hardware.
2. Os aplicativos para [computador](../../flasher/ONLINE.md) e [Android](../../android_flasher/README.md) baixam a imagem completa com a chave de pareamento `D798`. As duas versões do X3 Pro N alteram o firmware da sapata. Para preservá-lo, gere a imagem no computador com o TTL de chip duplo desativado.
3. Para trabalhar offline, baixe [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) e o arquivo `.zip.sha256` correspondente. Verifique o hash do ZIP antes de extrair o conteúdo. O `SHA256SUMS` abrange o manifesto e os 125 arquivos de alterações. Veja como gerar uma imagem no [guia offline](../PUBLIC_RELEASE.md).

> [Antes de gravar](../../DISCLAIMER.md), confira a identificação da placa no aparelho, especialmente no AD200 Pro e no X2T. A seleção manual permite ignorar um aviso de modelo. A verificação offline não garante a compatibilidade com seu aparelho.

## Teste o Studio sem conectar equipamentos

Na raiz do projeto, execute o comando abaixo com o Python 3.12 e abra `http://127.0.0.1:18780/?view=practice` no navegador. A demonstração funciona sem dispositivos USB nem arquivos de firmware.

```sh
python studio/server.py --port 18780
```

## Compilação a partir do código-fonte

O pacote não inclui firmware de base nem imagens prontas para gravação. As cinco variantes V100 e o iT32 padrão exigem uma base específica à parte. Para recompilar tudo, siga o [guia de compilação](../FIRMWARE.md). O perfil padrão usa o valor público de pareamento `6B21`. Para escolher outro valor, use a [linha de comando](../../keypatch/README.md).

- [Guia de desenvolvimento](../DEVELOPMENT.zh-CN.md) · [Recursos e predefinições](../FEATURES.md) · [Disparo e exposição](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Licença do código [GPL-3.0-or-later](../../LICENSE) · [Créditos](../../NOTICE) · [Direitos e contato](../../LEGAL.md)
