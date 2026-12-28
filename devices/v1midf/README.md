# V1mid F · V1.00

适用于 [Godox V1mid F V1.00](https://www.godox.com/Downloads/Godox_Firmware_V1midF_V1.00.zip) 中的 `V1midF_V1.00.bin`，G3 V2.0 容器。输入 SHA-256 为 `1edf59064f0da03bc9d4c0bd01582059cabdf48e95413be58e32c61f904564d6`。请保留对应原件以便回退。S、F、N 三种卡口的固件不能互换。

[目标定义](../../keypatch/devices/v1midf.py) 使用独立的主控地址和长度。热靴部件保留原始字节。支持四组外灯加本机、手动与 TTL、四个混合预设、接收组 A–F 和 0–9、单触点及造型灯选项。标准 TTL 与线性 TTL 的发射和接收设置分开保存。

在本地提供匹配输入后，运行 `keypatch/verify_compact_sync.py`、`keypatch/verify_touch_groups.py`、`keypatch/verify_compact_panel.py` 和 `keypatch/verify_compact_scenes.py` 回放同步、分组、触屏与掉电恢复。离线测试不证明相机独立测光路数、出光量、热保护或真机升级效果。
