<h1 align="center">LumaFlash</h1>

<p align="center">
<a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <strong>한국어</strong><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

LumaFlash는 플래시, 무선 동조기, 수신기용 펌웨어를 빌드하고 검증합니다. 세 가지 업데이트 프로토콜에 걸쳐 **125개 하드웨어 구성**을 지원합니다.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**최신 버전 다운로드**](https://github.com/VailElla/LumaFlash/releases/latest) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/latest/download/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/latest/download/SHA256SUMS)

## 펌웨어 선택

1. 매니페스트에서 모델, 마운트, 기판 리비전, 기반 펌웨어 버전을 확인하세요. 같은 모델에도 여러 하드웨어 버전이 있을 수 있습니다.
2. [데스크톱 도구](flasher/ONLINE.md)와 [Android 앱](android_flasher/README.md)은 같은 목록을 검색합니다. 선택한 파일은 검증 후 캐시에 저장되어 오프라인에서도 불러올 수 있습니다.
3. 직접 다운로드하려면 `LumaFlash-<version>.zip`과 해당 `.zip.sha256` 파일을 받으세요. ZIP의 해시를 확인한 뒤 압축을 풉니다. 내부의 `SHA256SUMS`로 매니페스트와 이미지 125개를 모두 검증할 수 있습니다.

> [펌웨어를 쓰기 전](DISCLAIMER.md)에 본체의 하드웨어 표시를 확인하세요. 특히 AD200 Pro와 X2T는 주의가 필요합니다. 수동 선택 시 모델 경고를 무시할 수 있습니다. 오프라인 검증만으로는 실제 기기와의 호환성을 확인할 수 없습니다.

## 기기 없이 Studio 사용해 보기

프로젝트 루트에서 Python 3.12로 다음 명령을 실행한 후 브라우저에서 `http://127.0.0.1:18780/?mock=1`을 여세요. 데모에는 USB 기기나 펌웨어 파일이 필요하지 않습니다.

```sh
python studio/server.py --port 18780
```

## 소스에서 빌드하기

[빌드 안내서](docs/FIRMWARE.md)에 따라 도구 모음과 사용 권한이 있는 입력 파일을 준비하세요. ZIP에는 타사 펌웨어를 수정한 이미지가 들어 있으며 수정 전 입력 파일은 제외됩니다. 공통 빌드는 공개 페어링 값 `6B21`을 사용합니다. 직접 값을 지정하려면 [CLI](keypatch/README.md)를 사용하세요.

- [개발 안내서](docs/DEVELOPMENT.zh-CN.md) · [기능과 프리셋](docs/FEATURES.md) · [동조와 노출](docs/SHOOT.md)
- [Studio](studio/README.md) · [BLE](ble_bridge/README.md) · [Android](android_flasher/README.md)

소스 라이선스 [GPL-3.0-or-later](LICENSE) · [기여자](NOTICE) · [권리 및 연락처](LEGAL.md)
