<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <strong>Русский</strong> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> Время на поддержку проекта ограничено. **Мы рассматриваем только сообщения об ошибках и не отвечаем на вопросы об использовании LumaFlash.** Если нужна помощь, обратитесь к документации или спросите у ИИ-ассистента. Спасибо за понимание.

LumaFlash помогает собирать и проверять прошивки для вспышек, радиосинхронизаторов и приёмников. Проект охватывает **125 аппаратных конфигураций** и три протокола обновления.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Скачать приложения**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) · [Обновления прошивок](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## Выбор прошивки

1. Сверьте модель, тип крепления, ревизию платы и версию базовой прошивки с манифестом. У одной модели может быть несколько ревизий платы.
2. Версии для [компьютера](../../flasher/ONLINE.md) и [Android](../../android_flasher/README.md) загружают полный образ с ключом сопряжения `D798`. Оба варианта X3 Pro N обновляют прошивку горячего башмака. Чтобы сохранить её, соберите образ на компьютере, отключив TTL на двух чипах.
3. Для работы без сети загрузите [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) и соответствующий файл `.zip.sha256`. Проверьте контрольную сумму архива перед распаковкой. Файл `SHA256SUMS` охватывает манифест и все 125 файлов изменений. Для сборки одного образа следуйте [инструкции](../PUBLIC_RELEASE.md).

> [Перед записью](../../DISCLAIMER.md) проверьте маркировку устройства, особенно у AD200 Pro и X2T. При ручном выборе можно проигнорировать предупреждение о несовпадении модели. Программная проверка не гарантирует совместимость с конкретным устройством.

## Как попробовать Studio без оборудования

Выполните следующую команду в корне проекта с помощью Python 3.12 и откройте `http://127.0.0.1:18780/?view=practice` в браузере. Для демонстрации не нужны USB-устройства и файлы прошивок.

```sh
python studio/server.py --port 18780
```

## Сборка из исходного кода

В комплект не входят базовые прошивки и готовые к записи образы. Для пяти вариантов V100 и стандартного iT32 требуется отдельный базовый файл. Полная сборка описана в [руководстве](../FIRMWARE.md). Общий профиль использует открытое значение сопряжения `6B21`. Задать другое значение можно в [командной строке](../../keypatch/README.md).

- [Разработка](../DEVELOPMENT.zh-CN.md) · [Функции и предустановки](../FEATURES.md) · [Синхронизация и экспозиция](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Лицензия на исходный код [GPL-3.0-or-later](../../LICENSE) · [Участники](../../NOTICE) · [Права и контакты](../../LEGAL.md)
