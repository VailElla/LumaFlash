# LumaFlash 完整增强固件

**26.12.29.2** · 40 个型号 · 127 个版本 · 默认配对 KEY D798

[整包与分类下载](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.29.2) · [构建源码](https://github.com/VailElla/LumaFlash/tree/c3ab977588b55bbc11dccb43f9b975ede5e91f4f) · [风险说明](https://github.com/VailElla/LumaFlash/blob/main/DISCLAIMER.md)

想安装 LumaFlash？[下载 Windows、macOS 或 Android 应用](https://github.com/VailElla/LumaFlash/releases/latest)。以下文件用于更新闪光灯、引闪器和接收器。

1. 依次打开分类、型号、版本。核对机身标签、卡口、板号和基版，尤其注意 AD200 Pro、X2T 和 X1R。
2. 打开 .bin、.dfu 或 .fri 文件，选择 Download raw file。整包用户先解压。比对 info.json 中的 SHA-256 和文件大小，或在解压目录运行 shasum -a 256 -c SHA256SUMS。
3. 备份回退固件并确保供电稳定。在 LumaFlash 中选择本地固件，核实设备、版本和协议，再确认写入。请勿写入 ZIP、JSON 或其他卡口的文件。软件回放不能确认实机兼容性。

**X3 Pro** 各卡口目录内另有 LumaSync 联动试用版，二选一即可。蓝牙转发与实灯响应仍待实测。**刷入 X3 Pro N 任一版本都会改写热靴固件**，两者均基于 1,939,048 字节的 V1.14。若需保留热靴，请改用桌面向导的本地制作并关闭双芯片 TTL。

本项目由社区维护，与设备制造商无隶属关系。仅在有权使用的设备上操作。

## 机顶闪 · 15 个型号 · 63 个版本

- [AD360II](./%E6%9C%BA%E9%A1%B6%E9%97%AA/AD360II/)（2）
- [Lux Master](./%E6%9C%BA%E9%A1%B6%E9%97%AA/Lux%20Master/)（1）
- [TT350](./%E6%9C%BA%E9%A1%B6%E9%97%AA/TT350/)（6）
- [TT685](./%E6%9C%BA%E9%A1%B6%E9%97%AA/TT685/)（5）
- [V1](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V1/)（6）
- [V100](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V100/)（5）
- [V1Pro](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V1Pro/)（5）
- [V1mid](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V1mid/)（3）
- [V350](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V350/)（5）
- [V480](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V480/)（5）
- [V860II](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V860II/)（6）
- [V860III](./%E6%9C%BA%E9%A1%B6%E9%97%AA/V860III/)（5）
- [iT30Pro](./%E6%9C%BA%E9%A1%B6%E9%97%AA/iT30Pro/)（6）
- [iT32](./%E6%9C%BA%E9%A1%B6%E9%97%AA/iT32/)（2）
- [iT32R](./%E6%9C%BA%E9%A1%B6%E9%97%AA/iT32R/)（1）

## 独立闪光灯 · 16 个型号 · 18 个版本

- [AD100 Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD100%20Pro/)（1）
- [AD100 Pro II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD100%20Pro%20II/)（1）
- [AD1200 Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD1200%20Pro/)（1）
- [AD200](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD200/)（1）
- [AD200 Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD200%20Pro/)（2）
- [AD200 Pro II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD200%20Pro%20II/)（1）
- [AD300 Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD300%20Pro/)（1）
- [AD300Pro II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD300Pro%20II/)（1）
- [AD400 Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD400%20Pro/)（1）
- [AD400Pro II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD400Pro%20II/)（1）
- [AD600/AD600B](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD600%EF%BC%8FAD600B/)（1）
- [AD600BM II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD600BM%20II/)（1）
- [AD600M / AD600BM](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD600M%20%EF%BC%8F%20AD600BM/)（2）
- [AD600Pro](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD600Pro/)（1）
- [AD600Pro II](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/AD600Pro%20II/)（1）
- [P2400](./%E7%8B%AC%E7%AB%8B%E9%97%AA%E5%85%89%E7%81%AF/P2400/)（1）

## 引闪器 · 6 个型号 · 38 个版本

- [X1T](./%E5%BC%95%E9%97%AA%E5%99%A8/X1T/)（5）
- [X2T](./%E5%BC%95%E9%97%AA%E5%99%A8/X2T/)（10）
- [X3](./%E5%BC%95%E9%97%AA%E5%99%A8/X3/)（6）
- [X3 Pro](./%E5%BC%95%E9%97%AA%E5%99%A8/X3%20Pro/)（5）
- [XPro](./%E5%BC%95%E9%97%AA%E5%99%A8/XPro/)（6）
- [XProII](./%E5%BC%95%E9%97%AA%E5%99%A8/XProII/)（6）

## 接收器 · 3 个型号 · 8 个版本

- [X1R](./%E6%8E%A5%E6%94%B6%E5%99%A8/X1R/)（6）
- [XR](./%E6%8E%A5%E6%94%B6%E5%99%A8/XR/)（1）
- [XRS](./%E6%8E%A5%E6%94%B6%E5%99%A8/XRS/)（1）
