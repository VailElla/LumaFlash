# studio HTTP API 契约

可视化密钥工坊（`studio/server.py`）对前端（`studio/static/`）暴露的本地 HTTP JSON API。

- 仅监听 `127.0.0.1`，无需鉴权（本机工具）。
- 所有响应均为 UTF-8 JSON，除非明确标注为二进制下载。
- 成功：`{"ok": true, ...}`；失败：HTTP 4xx/5xx + `{"ok": false, "error": "<原因>"}`。

## 1. 设备

### 离线固件库

`GET /api/library` 返回 `enabled`，已启用时另含当前固件版本 `current`、镜像数 `images`、候选版本 `version`、传输字节数 `size`、重试等待秒数 `retrySeconds` 和状态 `state`。状态为 `idle`、`checking`、`downloading`、`verifying`、`ready`、`current`、`upgrade` 或 `failed`。源码快照可从本机通过 `GET /api/library/source` 下载为 ZIP。

`POST /api/library/check` 在后台检查并验证增量包。`POST /api/library/activate` 复核已下载版本后在设备空闲时切换。两者均需回环地址、当前本机 Origin 和请求头 `X-LumaFlash-App: update`。设备忙或指针变化返回 409。已有选择令牌绑定原来准备的字节。

`POST /api/guide/prepare` 的 `mode=full` 优先使用内置或已启用的完整固件库。`id` 指定硬件。X3 Pro 标准固件包含 LumaSync，`panel` 只为旧分包保留。`pairingProfile` 表示明确选择的配对来源：完整固件用 `full-default` 或 `custom`（后者单独携带四位十六进制的 `pairingKey`）；本机制作及更新包用 `local-package`；完整文件导入用 `file-as-is`，保留原文件内容。该选择与准备令牌绑定，并由另存、演练、连接及刷写请求原样带回。自定义值只留在本机，准备操作不触发设备连接。

### `GET /api/health`

```json
{"ok": true, "version": "9.1.2-r3", "python": "3.12.13", "devices": 125}
```

### `GET /api/devices`

```json
{
  "ok": true,
  "devices": [
    {
      "id": "x3c",
      "name": "Godox X3-C",
      "kind": "trigger",            // trigger | flash
      "model": "X3-C",
      "firmware_version": "V1.38",
      "notes": "……",
      "base": "0x08004800",
      "out_name": "X3_C_v1.38_app_key{key:04X}.bin",
      "original_sha256": "45fdd952……",
      "firmware": {
        "present": true,
        "path": "devices/x3c/firmware/X3_C_app.bin",
        "size": 1021468,
        "sha256": "45fdd952……",
        "matches": true
      },
      "features": {"verify": true, "container": true}
    }
  ],
  "key_rules": {
    "width": 4,
    "forbidden": ["0x0000", "0xFFFF", "0xAAAA", "0x5555", "0x8000"],
    "public_sync_values": ["0xC35C", "……"],
    "note": "密钥必须是 16 位值，且不能等于原版 ID 能产生的同步字或保留值。"
  }
}
```

## 2. 密钥

三个接口返回同一种 `key` 对象：

```json
{
  "ok": true,
  "key": {"hex": "0xD789", "decimal": 55177, "sync1": "0xD7", "sync0": "0x89"}
}
```

- `POST /api/key/validate` — body `{"text": "D789" | "0xD789" | "55177"}`
- `POST /api/key/random` — body `{}`
- `POST /api/key/derive` — body `{"passphrase": "我的口令"}`（同一口令总是派生出同一密钥）

校验失败示例：`{"ok": false, "error": "key 0xFFFF 是保留/危险同步字"}`（HTTP 400）。
可附带 `"suggest": "0xD789"` 表示推荐的备用值。

## 3. 原版固件上传

### `POST /api/firmware/upload?device=x3c`

请求体：原始文件字节（`Content-Type: application/octet-stream`）。
请求头：`X-Filename: X3_C_app.bin`（可选，仅用于记录）。

成功：

```json
{"ok": true, "device": "x3c", "path": "devices/x3c/firmware/X3_C_app.bin",
 "size": 1021468, "sha256": "45fdd952……", "matches": true}
```

sha256 与原版不符（HTTP 400）：

```json
{"ok": false, "error": "固件 sha256 与原版不匹配，已拒绝保存",
 "expected": "45fdd952……", "actual": "……"}
```

## 4. 生成 / 导出

### `POST /api/generate`

```json
{"key": "0xD789", "devices": ["ad100", "x3c"], "verify": true, "container": false}
```

| 字段 | 说明 |
|---|---|
| `key` | 同 validate 的文本（十六进制 / 十进制 / 口令） |
| `devices` | 要生成的设备 id 数组，至少 1 个 |
| `verify` | 是否执行离线验证（Unicorn 调用级 + 静态检查），默认 `true` |
| `container` | 是否额外打包 G3 V2.0 备用容器，默认 `false`。仅对 G3 裸 `.bin` 生效，已含容器的镜像及 G1 `.fri`、G2 `.dfu` 保留原格式 |
| `options` | 按所选设备 ID 分组的 JSON 对象。每个值也是对象，例如 `{"x3pros":{"min_power":"stock"}}`。参数错误返回 HTTP 400 |
| `auto_fetch` | 缺少原版文件时是否自动拉取，默认 `true` |

选择离线验证后，校验失败或没有校验结果都会中止导出。备用容器和主文件保留相同的选项标识与 AR 指纹。

成功（HTTP 200）：

```json
{
  "ok": true,
  "build": {
    "id": "20261107-214500_D789",
    "studio_version": "9.1.2-r3",
    "created": "2026-11-07T21:45:00+08:00",
    "key": {"hex": "0xD789", "decimal": 55177, "sync1": "0xD7", "sync0": "0x89"},
    "verify": true,
    "container": false,
    "files": [
      {
        "device": "x3c",
        "name": "Godox X3-C",
        "filename": "X3_C_v1.38_app_keyD789.bin",
        "size": 1021468,
        "sha256": "……",
        "original_sha256": "45fdd952……",
        "patch_count": 15,
        "patch_log": [
          {"addr": "0x080118B0", "offset": 73872, "before": "10 b5 0a 4c",
           "after": "dc f0 a6 bb", "desc": "send_short 注入"}
        ],
        "verify_results": [{"ok": true, "msg": "SYNC1=0xD7 SYNC0=0x98"}],
        "warnings": [],
        "download": "/api/builds/20261107-214500_D789/X3_C_v1.38_app_keyD789.bin"
      }
    ],
    "zip": "/api/builds/20261107-214500_D789/all.zip"
  }
}
```

失败（HTTP 400/500）：`{"ok": false, "error": "……", "failed_device": "ad200"}`。
单个设备失败时整次生成失败，但已成功项会放在 `partial` 字段里（用于排查）。

### `GET /api/builds`

最近 20 次生成记录（新→旧）：

```json
{"ok": true, "builds": [
  {"id": "20261107-214500_D789", "created": "……",
   "key": "0xD789", "files": [
     {"device": "x3c", "filename": "X3_C_v1.38_app_keyD789.bin", "size": 1021468, "sha256": "……"}
   ]}
]}
```

### `GET /api/builds/{id}`

返回该次生成的 `manifest.json`。

### `GET /api/builds/{id}/{filename}`

下载单个固件（`Content-Disposition: attachment`）。

### `GET /api/builds/{id}/all.zip`

把该次生成的所有文件打包成 zip 下载。

### `GET /api/x3-usb/list` 与 `GET /api/x3-usb/download/{model}`

列表中的 `available` 表示已有 USB 引闪固件缓存。即使为 `false`，仍可请求 `download` 地址。首次下载时，服务器校验原版文件的 SHA-256，生成完整固件后返回 200。并发请求复用同一份成品。原版文件校验不符时返回 400，型号不支持或原版文件和缓存均缺失时返回 404。缓存会核对补丁内容和还原后的原版 SHA-256。有效缓存无需原版文件，损坏的缓存视为缺失，有原版文件时自动重新生成。

### 模拟设备的输入与电源

`POST /api/guide/practice-live` 以 `session`、`node` 和 `generation` 定位当前设备。以下操作仅作用于模拟器。

返回的 `node.directModelingCct` 表示当前设备、固件和角色能通过 `led_control` 设置造型灯色温。独立灯具、单组造型灯的菜单预览以各自的 `actions` 为准。`node.modelingCctRanges` 按当前可用入口列出以 K 为单位的 `min`、`max`、`step`：`direct` 对应直接设置，`head` 对应单组造型灯预览，`light` 对应独立灯具预览。范围按模拟设置值计算。`node.modelingDimRanges` 使用相同的入口键，范围以百分比表示。直接设置接受 0%；造型灯预览从 10% 起，独立灯具预览从 1% 起。

- `op: "attach"` 创建或替换整台模拟设备，默认只使用本地已校验的输入、缓存或指定的 `imageToken`。更换机型或固件会开启新的计数。
- `op: "reload"` 需要当前 `generation`。已绑定固件时只重启屏幕，保留无线节点和计数。协议模型可传入相同型号与固件版本的 `config` 重新检查本地文件。载入成功后更新 `generation` 并保留试闪、收发计数，失败时原设备和编号继续有效。
- 仅当用户为当前设备点「联网加载画面」时传递 `config.download: true`。该权限只用于本次请求，不能与 `imageToken` 同时使用。若 `display_limit` 非空，当前型号缺少独立屏幕资源，不支持重载或联网加载画面。已取得画面时，`displayNote` 可说明部分状态不刷新的限制。
- `op: "power"` 需要布尔字段 `on`。电源切换会返回新的 `node.generation`。旧请求失效，关机时 `powered` 为假且 `displayExecution` 为 `off`。关机后可开机或移除设备。
- `op: "input"` 的 `input.key` 为 `left` 或 `right` 时，`input.repeat` 可取整数 1–6。每格分别执行，最后一次返回画面。按键和触摸不能重复批送。
- `op: "action"` 的 `test_flash` 为单灯试闪，`test_fire` 为主控测试键，`shutter_fire` 为模拟快门。只根据本次 `result.flashes` 的设备增量显示闪光，接收器独立标记收信。
- 高级工具以 `POST /api/sim/nodes/{node_id}/action` 的 `set_powered` 操作和 `params.on` 调整模拟电源，`panel_input` 使用相同的转盘步进规则。

## 5. 静态资源

| 路径 | 内容 |
|---|---|
| `GET /`、`GET /?view=practice` | `static/home.html`，刷写向导与模拟引闪 |
| `GET /advanced`、`GET /?mock=1` | `static/index.html`，高级工作台与演示模式 |
| `GET /static/*` | `static/` 下的静态文件 |
| `GET /favicon.svg` | 图标 |

## 6. 安全约定

- 桌面窗口用 `POST /api/app/open-external` 请求系统默认浏览器打开链接。请求须来自当前服务的 `127.0.0.1` 同源页面，携带 `X-LumaFlash-App: open-external`。JSON 字段 `url` 只接受 `https://github.com/VailElla/LumaFlash` 和它的 `/issues` 页面。无窗口模式禁用此接口。系统无法打开浏览器时返回 503。
- `build id` 只允许 `[0-9A-Za-z_.-]`，文件名只允许 basename，禁止 `..` 穿越。
- 原版固件只保存在各设备目录的 `firmware/` 下（`.gitignore` 已忽略）。
- 源码运行时，批量生成物保存在 `studio/builds/`，X3 USB 引闪固件缓存保存在 `keypatch/out/usb_trigger/`。两处均由 Git 忽略。
- 后端不持久化密钥；密钥只出现在本次生成目录的 `manifest.json` 与文件名中（本机）。
