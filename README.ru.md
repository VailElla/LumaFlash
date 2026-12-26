<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <strong>Русский</strong> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash помогает собирать и проверять прошивки для вспышек, радиосинхронизаторов и приёмников. Проект охватывает **125 аппаратных конфигураций** и три протокола обновления.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**Скачать последнюю версию**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## Выбор прошивки

1. Сверьте модель, тип крепления, ревизию платы и версию базовой прошивки с манифестом. У одной модели может быть несколько ревизий платы.
2. [Настольная программа](flasher/ONLINE.md) и [приложение для Android](android_flasher/README.md) используют общий каталог. Оба клиента проверяют выбранный файл и сохраняют его в кеше для работы без сети.
3. Для ручной загрузки выберите `LumaFlash-<version>.zip` и соответствующий файл `.zip.sha256`. Проверьте контрольную сумму ZIP перед распаковкой. Внутри архива файл `SHA256SUMS` содержит контрольные суммы манифеста и всех 125 образов.

> [Перед записью](DISCLAIMER.md) проверьте маркировку устройства, особенно у AD200 Pro и X2T. При ручном выборе можно проигнорировать предупреждение о несовпадении модели. Программная проверка не гарантирует совместимость с конкретным устройством.

## Как попробовать Studio без оборудования

Выполните следующую команду в корне проекта с помощью Python 3.12 и откройте `http://127.0.0.1:18780/?mock=1` в браузере. Для демонстрации не нужны USB-устройства и файлы прошивок.

```sh
python studio/server.py --port 18780
```

## Сборка из исходного кода

По [руководству по сборке](docs/FIRMWARE.md) подготовьте инструменты и входные файлы, которые вы вправе использовать. В ZIP входят изменённые образы на основе сторонних прошивок. Неизменённые исходные файлы в архив не входят. В общей сборке используется открытое значение сопряжения `6B21`. Задать своё значение можно в [командной строке](keypatch/README.md).

- [Разработка](docs/DEVELOPMENT.zh-CN.md) · [Функции и предустановки](docs/FEATURES.md) · [Синхронизация и экспозиция](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

Лицензия на исходный код [GPL-3.0-or-later](LICENSE) · [Участники](NOTICE) · [Права и контакты](LEGAL.md)
