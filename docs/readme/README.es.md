<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> El tiempo que podemos dedicar al mantenimiento es limitado. **Solo atendemos informes de errores y no respondemos consultas sobre el uso de LumaFlash.** Si tienes dudas, consulta la documentación o pregunta a un asistente de IA. Gracias por tu comprensión.

LumaFlash permite compilar y verificar firmware para flashes, disparadores de radio y receptores. Abarca **125 configuraciones de hardware** y tres protocolos de actualización.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Descargar aplicaciones**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) · [Actualizaciones de firmware](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## Elegir una imagen

1. Comprueba el modelo, la montura, la revisión de la placa y la versión del firmware de base en el manifiesto. Un mismo modelo puede tener varias placas.
2. Las aplicaciones de [escritorio](../../flasher/ONLINE.md) y [Android](../../android_flasher/README.md) descargan la imagen completa con la clave de emparejamiento `D798`. Ambas versiones del X3 Pro N actualizan la zapata. Para conservar su firmware, genera la imagen en el ordenador con el TTL de doble chip desactivado.
3. Para trabajar sin conexión, descarga [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) y su archivo `.zip.sha256`. Comprueba el hash del ZIP antes de extraerlo. El archivo `SHA256SUMS` cubre el manifiesto y los 125 archivos de cambios. Consulta la [guía sin conexión](../PUBLIC_RELEASE.md) para generar una imagen.

> [Antes de instalar el firmware](../../DISCLAIMER.md), comprueba la identificación de la placa en el equipo, sobre todo en los AD200 Pro y X2T. La selección manual permite ignorar el aviso de modelo. La verificación sin conexión no garantiza la compatibilidad con tu unidad.

## Probar Studio sin conectar equipos

Ejecuta el siguiente comando con Python 3.12 desde la raíz del proyecto y abre `http://127.0.0.1:18780/?view=practice` en el navegador. La demostración funciona sin dispositivos USB ni archivos de firmware.

```sh
python studio/server.py --port 18780
```

## Compilar desde el código fuente

El paquete no incluye firmware de base ni imágenes listas para instalar. Las cinco variantes V100 y el iT32 estándar necesitan una base específica adicional. Para recompilar todo, sigue la [guía de compilación](../FIRMWARE.md). El perfil común usa el valor de emparejamiento público `6B21`. Para cambiarlo, usa la [línea de comandos](../../keypatch/README.md).

- [Guía de desarrollo](../DEVELOPMENT.zh-CN.md) · [Funciones y ajustes preestablecidos](../FEATURES.md) · [Disparo y exposición](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Licencia del código [GPL-3.0-or-later](../../LICENSE) · [Créditos](../../NOTICE) · [Derechos y contacto](../../LEGAL.md)
