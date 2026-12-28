<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

Con LumaFlash puedes practicar el disparo de varios flashes en pantalla o actualizar el programa interno de un flash, disparador o receptor. Empieza sin conectar el USB. Los nombres en chino y en negrita corresponden a los botones de la aplicación.

## 1. Instala la aplicación

Descarga un solo archivo. Compara su huella digital SHA-256 con la del mismo nombre en `SHA256SUMS` de la [página de descarga](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4). Si difieren, no lo abras.

- [Mac con chip de Apple](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg) — Abre el DMG, arrastra LumaFlash a Aplicaciones y ábrelo desde allí. Tiene firma local y carece de notarización de Apple.
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe) — Guarda y ejecuta el EXE. No lleva firma de editor. Si el sistema bloquea la instalación, comprueba el origen y los permisos.
- [Android 8 o posterior](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) — Abre el APK firmado y sigue las indicaciones. Para conectar un equipo real, el móvil debe admitir USB OTG.

Instala 2026.12.28.4 manualmente la primera vez. Después puedes buscar actualizaciones en **应用更新**. Espera a que terminen las operaciones del equipo antes de reiniciar la aplicación o aceptar la instalación en Android.

## 2. Practica sin equipo

Abre **模拟引闪**. El disparador controla la potencia de cada grupo. Si solo quieres practicar, puedes terminar aquí.

- En el ordenador, pulsa **模拟试闪**. El grupo A dispara a 1/16 y el B a 1/32. Pon B en **关闭** (apagado) y repite. Solo debería responder A. Restaura B, cambia su canal a 2 en **型号与无线设置** y prueba otra vez. Pulsa **对齐频道和 ID** para volver a igualar el canal y el ID con los del disparador.
- En Android, elige A, pulsa **全部跟随主控** para igualar el canal y el grupo, y toca el rayo del disparador. Toca un flash, cambia su grupo a B y pulsa **应用**. Ya no responderá al disparar A. El rayo de cada flash solo prueba esa unidad.

Puedes practicar incluso sin ver la pantalla del dispositivo. La simulación no garantiza la potencia real ni la compatibilidad.

## 3. Identifica el modelo y el código de emparejamiento

El firmware es el programa que controla el equipo. Una versión incorrecta puede impedir que se encienda. Lee los [riesgos](../../DISCLAIMER.md) y guarda el firmware original y las instrucciones de recuperación.

1. Busca el modelo completo, la letra de la montura de cámara y la revisión de la placa en la carcasa o el compartimento de la batería. En AD200 Pro comprueba si hay una pegatina Version A. En X2T busca también Z01, Z02 u otra marca. No te guíes solo por una sugerencia o el nombre del archivo.
2. Al activar el emparejamiento, el disparador y los receptores deben compartir la misma KEY de cuatro caracteres. Si descargas todo en línea, conserva el valor público `D798`. Para añadir un equipo a un conjunto existente, usa su código con caracteres de 0–9 y A–F. La aplicación lo aplica localmente a las descargas completas compatibles. El canal y el ID inalámbrico se ajustan aparte.
3. **X3 Pro N** — La descarga y el ensayo no modifican el equipo. El firmware de la zapata que conecta con la cámara solo cambia al grabar en el equipo la versión normal o la [versión de prueba de LumaSync](../X3PRO-LUMASYNC.md). Para conservar su firmware, elige **制作增强固件 → 本机制作** en el ordenador con un archivo V1.14 compatible y **双芯片 TTL 试用** desactivado. Quedan por verificar la transmisión Bluetooth y la respuesta de las luces reales.

## 4. Prepara el archivo y ensaya

Si aparece [**离线固件库**](../OFFLINE_LIBRARY.md), puedes preparar el archivo y ensayar sin conexión ni archivo base. La KEY predeterminada es `D798`. En el ordenador, elige el modelo y pulsa **获取并校验** en **使用离线固件**. En Android, deja **默认 KEY · D798** o personaliza el código antes de pulsar **离线选择设备**. Si no tienes la biblioteca, sigue los pasos en línea que aparecen a continuación.

- Ordenador — En **刷写固件**, busca, por ejemplo, `X2T S Z01`. Elige el modelo y la variante exacta. Conserva el código o elige **自定义 KEY**. Pulsa **获取并校验** para descargar y verificar. Al ver **文件校验通过**, pulsa **模拟刷写** para comprobar el archivo y los pasos.
- Android — Abre **刷写固件**. Si necesitas cambiar la KEY, toca **联网 KEY · D798**, introduce el código y pulsa **使用自定义**. En **联网选择设备** elige modelo y variante. Para uso habitual, elige **普通版** si aparece. Revisa **文件详情** y pulsa **模拟演练** para ver una demostración del progreso. Si cambias la KEY, vuelve a seleccionar el archivo.

Si ya tienes el [ZIP completo](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1), extrae un solo archivo compatible `.bin`, `.dfu` o `.fri` y compara su SHA-256 con el del [catálogo](https://github.com/VailElla/LumaFlash/tree/firmware). Usa **已有完整固件 → 选择完整固件并校验** en el ordenador o **导入本机文件** en Android. La importación conserva la KEY. La creación local y el [paquete de cambios incluido](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) usan `6B21`. El paquete requiere el archivo base exacto, una versión mejorada específica para iT32 estándar y las cinco variantes V100. Nunca escribas directamente un ZIP, un manifiesto ni un `.lfp`.

## 5. Conecta y escribe en el equipo

1. Asegura la alimentación, cierra otros programas de actualización y activa el modo de actualización según el manual. El modo de disparo USB del X3 no sirve. Conecta una sola unidad con un cable de datos y permite el acceso USB en Android.
2. Pulsa **检查设备连接**. G1, G2 y G3 antiguos pueden indicar solo el método de actualización. Si las etiquetas no coinciden o tienes dudas, detente aquí y no pases a la grabación. Repite la comprobación al cambiar de archivo, reconectar o superar los dos minutos en el ordenador.
3. **Solo en Android.** Los equipos G1, G2 y G3 antiguos requieren una comprobación manual. Si aparece **已核实机身型号、卡口、硬件版本与当前固件一致** en la pantalla de conexión, comprueba el modelo, la montura y la revisión de la placa. Marca la casilla para continuar solo si todo coincide con el firmware.
4. Pulsa **核对并写入真机** para abrir el cuadro de confirmación. Vuelve a comprobar el equipo y el archivo. Si algo no coincide o tienes dudas, pulsa **取消**. Si todo coincide, marca la casilla del cuadro de confirmación solo en el ordenador. En ambas plataformas, pulsa **确认写入真机** para empezar. Mantén la alimentación y la conexión, y deja abierta la aplicación hasta el final.
5. Reinicia según las indicaciones y comprueba la versión y las funciones. Si desconoces el estado, mantén la conexión. Si se confirma una interrupción, consulta primero el procedimiento de recuperación.

[Actualizar la aplicación](../APP_UPDATES.md) · [Guía detallada en chino](../USAGE.zh-CN.md) · [Compilación](../FIRMWARE.md)

> [!IMPORTANT]
> El tiempo que podemos dedicar al mantenimiento es limitado. **Solo atendemos informes de errores y no respondemos consultas sobre el uso de LumaFlash.** Si tienes dudas, consulta la documentación o pregunta a un asistente de IA. Gracias por tu comprensión.

- [Guía de desarrollo](../DEVELOPMENT.zh-CN.md) · [Funciones y ajustes preestablecidos](../FEATURES.md) · [Disparo y exposición](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Licencia del código [GPL-3.0-or-later](../../LICENSE) · [Créditos](../../NOTICE) · [Derechos y contacto](../../LEGAL.md)
