<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <strong>한국어</strong><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <a href="README.pt-BR.md">Português</a>
</p>

> [!IMPORTANT]
> 유지보수에 쓸 수 있는 시간이 한정되어 있어 **버그 신고만 처리하며 사용법 문의에는 답변드리지 않습니다.** 사용법이 궁금하시면 관련 문서를 찾아보시거나 AI에 문의해 주세요. 양해해 주셔서 감사합니다.

LumaFlash는 플래시, 무선 동조기, 수신기용 펌웨어를 빌드하고 검증합니다. 세 가지 업데이트 프로토콜에 걸쳐 **125개 하드웨어 구성**을 지원합니다.

**G1** × 20 · **G2** × 19 · **G3** × 86

[**앱 다운로드**](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.3) · [Android](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.3/LumaFlash-2026.12.28.3-Android.apk) · [펌웨어 업데이트 패키지](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1) · [manifest.json](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/manifest.json) · [SHA256SUMS](https://github.com/VailElla/LumaFlash/releases/download/fw-26.12.28.1/SHA256SUMS)

## 펌웨어 선택

1. 매니페스트에서 모델, 마운트, 기판 리비전, 기반 펌웨어 버전을 확인하세요. 같은 모델에도 여러 하드웨어 버전이 있을 수 있습니다.
2. [데스크톱](../../flasher/ONLINE.md)과 [Android 앱](../../android_flasher/README.md)에서 페어링 키가 `D798`인 전체 이미지를 다운로드할 수 있습니다. X3 Pro N의 두 버전 모두 핫슈 펌웨어를 변경합니다. 기존 펌웨어를 유지하려면 컴퓨터에서 듀얼 칩 TTL을 끄고 직접 빌드하세요.
3. 오프라인에서는 [`LumaFlash-26.12.28.1.zip`](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1)과 해당 `.zip.sha256` 파일을 받으세요. 해시를 확인한 뒤 압축을 풉니다. 내부의 `SHA256SUMS`로 매니페스트와 변경 파일 125개를 확인할 수 있습니다. 개별 이미지 생성 방법은 [오프라인 안내서](../PUBLIC_RELEASE.md)를 참조하세요.

> [펌웨어를 쓰기 전](../../DISCLAIMER.md)에 본체의 하드웨어 표시를 확인하세요. 특히 AD200 Pro와 X2T는 주의가 필요합니다. 수동 선택 시 모델 경고를 무시할 수 있습니다. 오프라인 검증만으로는 실제 기기와의 호환성을 확인할 수 없습니다.

## 기기 없이 Studio 사용해 보기

프로젝트 루트에서 Python 3.12로 다음 명령을 실행한 후 브라우저에서 `http://127.0.0.1:18780/?view=practice`을 여세요. 데모에는 USB 기기나 펌웨어 파일이 필요하지 않습니다.

```sh
python studio/server.py --port 18780
```

## 소스에서 빌드하기

배포 파일에는 기반 펌웨어나 바로 기록할 수 있는 이미지가 없습니다. V100의 5가지 구성과 일반 iT32는 지정된 별도의 기반 파일이 필요합니다. 전체 빌드는 [빌드 안내서](../FIRMWARE.md)에 따라 도구와 입력 파일을 준비하세요. 공통 설정은 공개 페어링 값 `6B21`을 사용합니다. 직접 값을 지정하려면 [CLI](../../keypatch/README.md)를 사용하세요.

- [개발 안내서](../DEVELOPMENT.zh-CN.md) · [기능과 프리셋](../FEATURES.md) · [동조와 노출](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

소스 라이선스 [GPL-3.0-or-later](../../LICENSE) · [기여자](../../NOTICE) · [권리 및 연락처](../../LEGAL.md)
