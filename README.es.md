<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash permite compilar y verificar firmware para flashes, disparadores de radio y receptores. Abarca **125 configuraciones de hardware** y tres protocolos de actualización.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Descargar la última versión**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Elegir una imagen

1. Comprueba el modelo, la montura, la revisión de la placa y la versión del firmware de base en el manifiesto. Un mismo modelo puede tener varias placas.
2. El [programa de escritorio](flasher/ONLINE.md) y la [aplicación para Android](android_flasher/README.md) consultan el mismo catálogo. Ambos verifican el archivo elegido y lo guardan en caché para usarlo sin conexión.
3. Para descargarlo manualmente, selecciona `LumaFlash-<version>.zip` y el archivo `.zip.sha256` correspondiente. Comprueba el hash del ZIP antes de extraerlo. El archivo `SHA256SUMS` incluye el manifiesto y las 125 imágenes.

> [Antes de instalar el firmware](DISCLAIMER.md), comprueba la identificación de la placa en el equipo, sobre todo en los AD200 Pro y X2T. La selección manual permite ignorar el aviso de modelo. La verificación sin conexión no garantiza la compatibilidad con tu unidad.

## Probar Studio sin conectar equipos

Ejecuta el siguiente comando con Python 3.12 desde la raíz del proyecto y abre `http://127.0.0.1:18780/?mock=1` en el navegador. La demostración funciona sin dispositivos USB ni archivos de firmware.

```sh
python studio/server.py --port 18780
```

## Compilar desde el código fuente

Sigue la [guía de compilación](docs/FIRMWARE.md) para preparar las herramientas y los archivos que tengas derecho a usar. El ZIP contiene imágenes modificadas a partir de firmware de terceros y excluye los archivos de entrada sin modificar. La compilación común usa el valor de emparejamiento público `6B21`. Para elegir otro, usa la [línea de comandos](keypatch/README.md).

- [Guía de desarrollo](docs/DEVELOPMENT.zh-CN.md) · [Funciones y ajustes preestablecidos](docs/FEATURES.md) · [Disparo y exposición](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Licencia del código [GPL-3.0-or-later](LICENSE) · [Créditos](NOTICE) · [Derechos y contacto](LEGAL.md)
