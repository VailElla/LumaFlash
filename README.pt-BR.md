<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <strong>Português</strong>
</p>

O LumaFlash permite compilar e verificar firmware para flashes, disparadores de rádio e receptores. O projeto abrange **125 configurações de hardware** e três protocolos de atualização.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Baixar a versão mais recente**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Como escolher uma imagem

1. Confira no manifesto o modelo, a montagem, a revisão da placa e a versão do firmware de base. Um mesmo modelo pode ter várias revisões de hardware.
2. A [ferramenta para computador](flasher/ONLINE.md) e o [aplicativo para Android](android_flasher/README.md) usam o mesmo catálogo. Ambos verificam o arquivo escolhido e o armazenam em cache para uso offline.
3. Para baixar manualmente, escolha `LumaFlash-<version>.zip` e o arquivo `.zip.sha256` correspondente. Confira o hash do ZIP antes de extrair os arquivos. O `SHA256SUMS` incluído permite verificar o manifesto e as 125 imagens.

> [Antes de gravar](DISCLAIMER.md), confira a identificação da placa no aparelho, especialmente no AD200 Pro e no X2T. A seleção manual permite ignorar um aviso de modelo. A verificação offline não garante a compatibilidade com seu aparelho.

## Teste o Studio sem conectar equipamentos

Na raiz do projeto, execute o comando abaixo com o Python 3.12 e abra `http://127.0.0.1:18780/?mock=1` no navegador. A demonstração funciona sem dispositivos USB nem arquivos de firmware.

```sh
python studio/server.py --port 18780
```

## Compilação a partir do código-fonte

Siga o [guia de compilação](docs/FIRMWARE.md) para preparar as ferramentas e os arquivos que você tem autorização para usar. O ZIP inclui imagens modificadas com base em firmware de terceiros. Os arquivos de entrada sem alterações ficam de fora. A compilação padrão usa o valor público de pareamento `6B21`. Para definir outro valor, use a [linha de comando](keypatch/README.md).

- [Guia de desenvolvimento](docs/DEVELOPMENT.zh-CN.md) · [Recursos e predefinições](docs/FEATURES.md) · [Disparo e exposição](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Licença do código [GPL-3.0-or-later](LICENSE) · [Créditos](NOTICE) · [Direitos e contato](LEGAL.md)
