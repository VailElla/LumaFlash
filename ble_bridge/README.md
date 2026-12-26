# X3 Pro 五品牌常亮灯桥接与灯光编程

这个目录负责把 X3 Pro 的快门脉冲和时间轴事件转换为五品牌灯具报文。机内的 16 步引擎随「独立常亮灯管理」安装，构建选项 `led_mgr` 默认关闭。未安装引擎时，原有造型灯功能仍可单独使用。已安装引擎的冷启动状态为停止播放、闪光同步模式关闭。

## 离线预览

在仓库根目录使用 Python 3.10+ 执行以下命令。编译和仿真只需标准库，不打开串口或蓝牙。

```sh
python ble_bridge/gateway.py --simulate
python ble_bridge/gateway.py --simulate --hold-waits
python ble_bridge/gateway.py --simulate --program ble_bridge/examples/split_cct.json
python ble_bridge/gateway.py compile ble_bridge/examples/sample_timeline_16step.json --out frames.hex
```

- [16 步示例](examples/sample_timeline_16step.json) 编译为 22 帧。默认仿真在等待步骤注入虚拟快门，播放两轮，共产生 86 条 BA（含渐变采样）、6 条 B8 和 1 条 B9。`--hold-waits` 停在第 14 步（索引 13）。
- [双色温示例](examples/split_cct.json) 只装入两步并查询状态，不自动播放或试闪。5 条下行帧对应 1 条模拟 B9，没有 B8 或 BA。
- `compile` 每行写一个完整的十六进制帧。仿真先将这些帧拆成字节流重新解析，再按虚拟时钟生成事件，交给与实机网关共用的 `GatewaySession`。预览按每个 5 ms 节拍收到一条下行命令建模，B9 显示查询当刻的 C 版冷启动状态。等待步骤的虚拟快门在应用该步 20 ms 后到达，`--hold-waits` 只关闭虚拟快门，仍处理程序中显式的 B2 试闪。

## 五品牌路由

| 品牌 | `brands` 名称和掩码 | 灯具方向 | 状态与限制 |
|---|---|---|---|
| Godox | `godox_mesh` · `02` | Mesh Proxy `1828/2ADD` 或 AD `2A`，支持 CCT、HSI、FX 和 V3 `F7` 单闪 | PC 监听 `2ADE`，按响应操作码接收，允许乱序及重复分片，丢弃自身命令 |
| 智云 Zhiyun | `zhiyun_zybl` · `04` | ZYBL `FEE9`，CCT `1002`、亮度 `1001`、HSI 与原生 FX | PC 按流重组、校验 CRC 和消息类型。切换色彩模式或重连后重新发送所需色温 |
| 斯丹德 Sidande | `sidande_sis` · `08`，`sidande_nor` · `10` | SIS `A002/C304` 使用 5 或 13 字节载荷，Nor_Photo 使用 6 字节 XOR 帧 | SIS 按设备区分普通与 FS/LCP，自定义流光仅发给 LCP。PC 支持两种通知格式 |
| 爱图仕 Amaran | `amaran_mesh` · `20` | 独立 Mesh 网络，Telink `26`，Proxy 或 AD `2A` | PC 校验来源及状态标志。当前配置支持开关、亮度、CCT、HSI，FX 回退到 CCT |
| 影器 INKEE 金乌 | `inkee_gc` · `40` | 公司 ID `004E`，AD `FF`，非零亮度的 CCT 脉冲按序先发色温再发亮度 | 仅广播。扫描到控制报文不代表灯具确认，Bleak 网关无法发送 ADV。参见 [GC150 免拆实验](../research/x3pro_gc150/README.md) |

表中掩码均为十六进制。`godox_24g` 的 `01` 保留给机内 2.4 GHz 路径，`all_ble` 为 `7E`，`all` 为 `7F`。未指定步骤品牌时继承 B0 的掩码，整份程序省略 `global_config` 时沿用 `all_ble`。PC 与协处理器按品牌分配给连接的灯具，Mesh 目的地址由网络配置指定。逐灯组绑定属于 CORE 外挂工程。

## 串口与编程协议

USART2 使用 115200 8N1。普通帧为 `F0 CMD LEN PAYLOAD CRC8`，多字节数值按小端序。CRC-8/MAXIM-DOW 覆盖从 `F0` 到载荷末尾。扩展帧载荷最多 16 字节，整帧最多 20 字节。接收端按方向区分数据与两字节 `F0 CMD` ACK。ACK 仅表示收帧，无法证明程序已提交或灯已执行。

| CMD | 方向 | `LEN` | 载荷布局 | 功能说明 |
|---|---|---|---|---|
| `0xB0` | Host → U5 | `2..4` | `[enable:1][brand_mask:1]([sync_mode:1]([fl_mode:1]))` | 全局使能 (`bit0`=时间轴, `bit1`=闪光同步, `bit2`=UART推送, `bit3`=LED_ONLY静音氙气) 与目标品牌掩码 |
| `0xB1` | Host → U5 | `6` | `[brand_mask:1][ch_grp:1][power_on:1][dim:1][cct:1][mode:1]` | 实时常亮灯控制（掩码 `bit0` 走原生 2.4G，`enable&4` 启用时上报 `0xBA step=0xFF`） |
| `0xB2` | Host → U5 | `6` | `[hue:u16le][sat:1][fx_grp:1][fx_sub:1][single_flash_trig:1]` | 实时 HSI/FX 参数更新，或 `single_flash_trig!=0` 请求单次闪光同步 (`0xB8`) |
| `0xB3` | Host → U5 | `12..14` | `[step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1][hue:u16le][sat:1][dur_ticks:u16le][flags:1]([fx_grp:1]([fx_sub:1]))` | 写 16 步时间轴条目（`dur_ticks = ms / 5`，`flags: bit0=fade, bit1=wait_trig`） |
| `0xB4` | Host → U5 | `1..4` | `[op:1]([preset_id:1]([loop_cnt:1]([total_steps:1])))` | 时间轴控制 `0=STOP, 1=PLAY, 2=PAUSE, 3=LOAD_PRESET_STOP, 4=LOAD_PRESET_PLAY` |
| `0xB5` | Host → U5 | `7..8` | `[pulse_ticks:u16le][peak_dim:1][peak_cct:1][base_dim:1][base_cct:1][flags:1]([sync_gid:1])` | 闪光同步参数配置（`pulse_ticks = ms / 5`） |
| `0xB6` | Host → U5 | `0..1` | `([query_type:1])` | 查询状态 → 触发 STM32U5 回报 `0xF0 0xB9` 遥测帧 |
| `0xB8` | U5 → Host | `9` | `[fire_cmd:1][phase:1][brand_mask:1][gid:1][dim:1][cct:1][pulse_ticks:u16le][mode:1]` | 快门同步脉冲异步推送（`phase=1` 峰值上升沿，`phase=0` 脉宽到期基线回暗） |
| `0xB9` | U5 → Host | `12` | `[ver_code:1][enable:1][brand_mask:1][sync_mode:1][tl_state:1][preset_id:1][cur_step:1][total_steps:1][fl_mode:1][focus_grp:1][fire_count:1][tx_seq:1]` | STM32U5 扩展引擎遥测状态回复 |
| `0xBA` | U5 → Host | `12` | `[step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1][hue:u16le][sat:1][fx_grp:1][fx_sub:1][flags:1]` | 时间轴步进 (`step_idx=0..15`) 或实时控灯 (`step_idx=0xFF`) 五品牌控灯事件 |
| `0xBB` | 组属性镜像 | `4` | `[gid][prop_key][prop_val][flags]` | A9 单组或全组属性，或 D5 全局短命令。D8 为常亮，C3 为闪光 |
| `0xBC` | CORE 双向 | `4/5/7/8` | `[op][gid][slot][policy]([mask]([mesh_dst:u16le]([flags])))` | 绑定槽 0..7。QUERY 请求可查全部槽，带扩展字段的 QUERY 是回复，解码后保留省略字段 |
| `0xBD` | Host → U5 | `4/8/11/16` | `[tag][data…]` | [v1 独立色温](examples/split_cct.md) 的实时控制、逐步暂存、提交和脉冲配置 |

- 可寻址组为 `00..0F` 和全组 `50`。`FF` 表示未绑定，未知组不扩大为全组。BD 只写单组。亮度和饱和度取 0..100，色相取 0..360，常亮色温 1800..10000 K 按百 K 编码。独立闪光色温可填 0 保持原值或指定整百 K。B8/BA 对外携带 D8，独立 C3 通过 2.4 GHz 发送。
- 时间轴按索引 0..N−1 依次写入 1..16 步。U5 步长及脉宽为 1..65535 个 5 ms 节拍。`loop_count` 为 1..254 轮或 255 无限循环，仿真对无限循环仅预览一轮。PAUSE 只冻结当前程序，忽略附带的预设、步数和轮数。普通 PLAY 从有效暂停点继续，光标越界时停止。停止或关闭时间轴使能会清除光标。
- `wait_shutter_trigger` 先应用当前步，再等待触发。它优先于 `fade`。同组、同掩码、同为 CCT 或同为 HSI、起止亮度非零且新步至少 400 ms 时，渐变按四个等分点更新，色相走短弧。其余步骤直接切到目标值。
- 快门上升沿保存该次脉冲的组、品牌、时长及回落参数，回落前暂停时间轴。BD 暂存期间相邻命令间隔达到 2 秒或收到 C1 重新握手时失效，需从开始帧重新上传。普通 B3 写入不提供整组事务保证，中断后应先停止，再从第 0 步重传。

## 重复包、回传和连接恢复

`GatewaySession` 与 `x3p_filter_uplink` 在校验帧后，按命令字比较**上一次接受的完整载荷**。B8 在 20 ms 内、BA 在 5 ms 内、B9/BB/BC 在 100 ms 内丢弃相同副本。相反的脉冲边沿、不同组、不同步骤或新遥测序号可立即通过。B6 的 ACK 清除上一条 B9，BC 查询请求每次都处理，槽回复不会再触发查询。B8 与 BA 没有事务 ID，因此窗口是防抖约定，无法判定窗口外的迟到重发。

PC 网关和协处理器按每条 X3 链路记录上报，按每盏灯的连接代次记录投递。只向帧首 `F0` 到达时已就绪且仍在线的连接写入。灯具重连后收到完整副本可以接收一次，其他灯不会重发。Mesh 副本复用同一批网络序号，智云色温缓存按灯隔离。PC 串口在独立线程逐字节记时，BLE 通知按回调到达时间记时。操作系统或模块已合并且丢失时间信息的帧，无法还原原始间隔。

| 路径 | 处理方式 |
|---|---|
| `gateway.py` + `live_gateway.py` | 同一灯具串行写，不同灯具并发。启动时扫描一次，对已发现的地址重连。断开后丢弃半帧、旧回调和待发送的剩余上传帧，不自动重发已开始的试闪或程序。灯具通知按连接去重，只显示状态，不回写控制通道 |
| [ESP32-C3 / S3 协处理器](esp32_coprocessor/README.md) | `FEC7` 每次只接收一个完整、合法的下行帧。B8/BA 经 `bridge_dispatch.c` 生成报文。最多 4 个 GATT 灯具连接，优先用 Mesh Proxy，无可用 Proxy 时尝试广播。各广播品牌只保留最近一批待发报文。重连时旧任务不能写入新连接 |
| [CORE-ESP32-C3 外挂](core_esp32c3_dongle/README.md) | 独立的绑定与本地控制工程。连接 X3 时由 U5 执行程序，B8/BA 驱动灯具。脱机时由本地引擎处理支持的命令。BB/BC 在本地处理，BD 需转发给支持它的 U5 |

两套 Mesh 的网络参数与序号各自独立。断连不会重置序号，同一 IV 的 24 位序列耗尽后停止该网络发送。`TriBrandConfig` 和 `x3p_bridge_init` 内为测试网络，真实使用需配置已获授权的网络、目标地址及有效的序号和 IV 状态。示例没有跨进程或断电的序号持久化。

## 实机入口与验证边界

扫描与实时网关使用可选依赖 `bleak`，串口方式还需 `pyserial`。以下命令会访问硬件。`run` 不带 `--program` 时只监听并转发，附加 `--program 文件名` 会下发程序。16 步示例开启了自动播放和手动试闪，首次联调可选只装入的双色温示例。

```sh
python ble_bridge/gateway.py scan --timeout 6
python ble_bridge/gateway.py run --serial /dev/ttyUSB0
python ble_bridge/gateway.py run --x3pro-ble "设备地址或UUID"
```

离线回归需要主机 C 编译器和仓库 `requirements-firmware.txt` 的依赖。将 `riscv32-esp-elf-gcc` 与 `xtensa-esp32s3-elf-gcc` 放到 PATH。五版登记底包按 `devices/<机型>/firmware/<文件名>` 存放，LED 验证器支持 `GODOX_DATA_DIR`、仓库内登记路径或 `.local/inputs`，并校验 SHA-256。

```sh
python keypatch/verify_x3pro_led_prog.py --engine-only
python keypatch/verify_x3pro_led_prog.py --no-output
python keypatch/verify_x3pro_split_program.py -v
python ble_bridge/tests/test_e2e.py -v
```

`--engine-only` 验证五版新生成的指令，不需要底包。`--no-output` 验证登记底包、补丁叠加和容器，不写镜像。单独的双色温测试需要能在其登记位置找到底包，才能覆盖完整接收路径。核对所有测试的跳过项及两套编译器是否可用。

端到端套件包含捕获向量、逐字段边界、分片恢复、断连及回传、跨五版的 Unicorn 串口输出，以及宿主 C99 与 Python 实际生成的灯具报文逐字节对拍。16 步示例逐条比较五版的事件时间和 93 条上行帧，仅统一 B9 机型字节。交叉编译检查纯 C99 模块，协处理器入口与 CORE 的 `app_main.c`、`ble_engine.c` 使用 NimBLE/ESP-IDF 接口桩。macOS / Linux 还在宿主机执行 [GATT 与广播回退用例](tests/peer_delivery.c)及 [CORE 计时和分组投递用例](tests/dongle_runtime.c)。完整 IDF 链接、原装模块透传、灯具配网和状态通知、无线延迟及短脉冲是否可见仍需实机验证。
