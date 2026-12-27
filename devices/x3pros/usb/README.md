# X3 Pro 运行期 USB 引闪

C、N、S、F、O 在高级构建中可选「USB 引闪（实验）」。默认关闭。使用能传数据的线接入 USB 主机，在正常发射模式下开机。运行期 HID 与更新模式、模块串口分别处理。不要将蓝牙编程帧直接发给 HID。

- 64 字节报告采用 `5A A5 CMD A B C XOR SEQ`，其余字节填 0。校验为命令和三个参数的异或。命令 1 试闪，A 至少为 2 时再发一次。命令 2 用无线地址 0–15 或 80、属性和值发 A9。命令 3 用 A 发 D5。命令 4 选择频道索引 0–31 和 ID 0–99。命令 5 回应 0x85、协议版本 2 和序号。
- 采用现有 TX2、TX4、频道及 ID 入口，保留低档、OD 和所选发送方式。忙碌、配对、扫描期间丢弃命令，避免在恢复后迟发。收到握手应答只证明 USB 收发正常。实际亮度、光量、引闪延时、主机兼容性、供电和布线仍需实测。
- 主循环每轮先执行既有界面任务，最多读 8 个 FIFO 状态，不接管中断和 DMA。电源或时钟未就绪即返回。引导时清除旧状态。配置与程序在 0x081DA000–0x081DBFFF 内逐字节检查空闲，两处调用保留各自的旧入口。SRAM 0x20183400–0x2018343F 与预设、电量、拍摄和编程状态分开。保留设置区、热靴程序和固件长度。
- U5 的寄存器约定参见 [CMSIS 定义](https://github.com/STMicroelectronics/cmsis-device-u5/blob/main/Include/stm32u5a9xx.h)、[PHY 参考钟](https://github.com/STMicroelectronics/stm32u5xx-hal-driver/blob/main/Inc/stm32u5xx_hal.h)、[收发器供电](https://github.com/STMicroelectronics/stm32u5xx-hal-driver/blob/main/Src/stm32u5xx_hal_pwr_ex.c)和 [USB 驱动](https://github.com/STMicroelectronics/stm32u5xx-hal-driver/blob/main/Src/stm32u5xx_ll_usb.c)。模拟按启动程序推定的 16 MHz HSE 和内置 HS PHY 全速模式运行，并未测量板上晶振。
- 用 Arm GNU 14.2.1 运行 `python devices/x3pros/usb/rebuild.py` 核对生成程序。有登记输入时运行 `python keypatch/verify_x3pro_usb.py -v`，按应用实际入口核对端点枚举、断开、挂起、异常长度、热重启、串口隔离和接收灯输出。
