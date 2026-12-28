# 应用内匿名 Bug 反馈方案（待决定）

**尚未上线。** 本文供维护者评估，未开通反馈服务。建议先保留现状，等到确有免登录反馈需求、有人负责清理和处理滥用时，再试行纯文字版。反馈只用于定位 Bug，不提供使用答疑，也不承诺回复或修复时间。

## 用户会看到什么

桌面 Studio 和 Android 刷写器可以在帮助页提供「报告 Bug」。用户主动打开表单，填写复现步骤、预期结果和实际结果，按需补充应用版本、系统大版本、设备型号和错误码。发送前可逐项修改、删除或取消。不要为了复现问题要求用户再次刷写。

提交前展示完整预览和以下提示，用户确认后才联网发送。

> 无需登录。Cloudflare 会处理连接信息（包括 IP 地址），并将你确认的内容转交 GitHub，保存在仅授权维护者可见的私有仓库。请勿填写姓名、联系方式、序列号、配对 KEY 或本机路径。我们无法通过此表单回复你。

这里的「匿名」指无需提供身份或注册账号。服务商可能保留网络和安全记录，正文也可能暴露身份。界面应列出实际保存期限和删除申请方式，避免承诺无法追踪。默认不采集日志、设备标识、固件文件或截图，不做后台上报。

## 一次提交如何处理

1. 客户端生成一次性随机提交编号，通过 HTTPS 将编号和预览中的字段交给 Cloudflare Worker。编号只用于本次请求及其重试，不能跨报告跟踪用户。
2. Worker 校验请求、限流、去重，再调用 GitHub 的[新建 Issue 接口](https://docs.github.com/en/rest/issues/issues#create-an-issue)。目标固定为**单独的私有仓库**，仅开放给处理反馈的人。当前 LumaFlash 仓库的 Issues 公开可见，不能作为自动转发或失败回退目标。
3. GitHub 返回 `201` 后，客户端才显示「已收到」，并将随机提交编号作为回执。私有 Issue 内保留该编号，供核对和查重。回执不含私库链接或 Issue 编号，也不授予查询权限。需要公开跟踪时，由维护者另写脱敏复现步骤。
4. 限流时提示稍后重试，网络中断时保留本地草稿供用户复制。若 GitHub 可能已建单但响应丢失，显示「提交结果未确认」，沿用原编号核对，禁止自动重复创建。绝不把原始上游错误、令牌或私库信息返回客户端。

## 谁需要账号，免费额度够不够

用户不需要 GitHub 或 Cloudflare 账号。维护者需要 Cloudflare 账号运行 Worker，以及可管理私有仓库的 GitHub 账号并开启 Issues。小规模文字试用可从免费计划开始。以下按 2026-12-28 查阅的官方说明估算，启用时需复核各自的账号用量和条款。

| 服务 | 免费范围与限制 | 对方案的影响 |
| --- | --- | --- |
| [Workers Free](https://developers.cloudflare.com/workers/platform/limits/) | 账号每天 10 万次请求，UTC 零点重置，每次 HTTP 请求 10 毫秒 CPU 时间 | 无效请求、重试和同账号其他服务也会消耗额度。额度耗尽时暂停接收。 |
| [GitHub Free](https://docs.github.com/en/get-started/learning-about-github/githubs-plans) 与 [REST API](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) | 可使用私有仓库。普通个人令牌通常共用每小时 5,000 次请求，创建内容一般还受每分钟 80 次、每小时 500 次的限制，部分接口更低 | 不能把请求额度当作建单额度。预留维护者日常操作余量，遇到限流遵守上游等待时间。 |
| [Turnstile Free](https://developers.cloudflare.com/turnstile/plans/)（可选） | 最多 20 个组件，验证次数不限 | 可提高自动滥用成本，需额外验证页面、网络访问和客户端适配。 |

例如每天收到 50 份有效报告，每份只发一次请求、建一张单，基础用量约为 50 次 Worker 请求和 50 次 GitHub 写入。集中提交、攻击流量和额外存储需单独评估。先定人工能处理的上限，超限暂停，勿自动切换到付费方案。

## 上线前要解决的风险

- **凭据与权限**。试用可选仅限反馈仓库、带有效期的细粒度个人令牌，授予 Issues 读写权限。Issue 显示令牌所属账号，权限也允许修改已有 Issue。长期可改用只安装到该仓库的 GitHub App，以机器人身份和短期安装令牌操作，代价是维护私钥和令牌刷新。凭据只存 [Worker Secrets](https://developers.cloudflare.com/workers/configuration/secrets/)，不写进客户端、仓库或日志。明确轮换和紧急撤销负责人。
- **公开入口**。客户端内置口令和跨域限制挡不住直接请求。只接收限定字段的 JSON，建议请求体上限 16 KiB，限制各字段长度和类型。标题由服务端生成，正文按纯文本转义，禁止提及、外链图片、任意标签和指派。关闭反馈仓库中不必要的自动化与通知转发。
- **限流与去重**。建议试行全局每小时 10 单、每天 50 单。可用短期、定时换密钥的 IP 摘要辅助识别突发请求，避免长期保存或仅凭共享 IP 封禁。Cloudflare 的[边缘限流](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)按位置近似计数。若要严格执行总额，可用单个 [SQLite Durable Object](https://developers.cloudflare.com/durable-objects/platform/pricing/) 原子预扣名额、保存编号及提交状态 24 小时，另计请求和读写额度。计数不可用时暂停接收。必要时增加 Turnstile，在[服务端验证](https://developers.cloudflare.com/turnstile/get-started/server-side-validation/)一次性令牌，并核对来源主机和动作。
- **保存与删除**。检查默认启用的 [Workers Logs](https://developers.cloudflare.com/workers/observability/logs/workers-logs/)，关闭不必要的采集，仅统计数量、错误类别和延迟。建议每周清理，原始反馈最多保留 90 天，需要长期跟踪的只保留脱敏摘要。关闭 Issue 并不会删除正文，需由有权限的人[删除 Issue](https://docs.github.com/en/issues/tracking-your-work-with-issues/administering-issues/deleting-an-issue)，同时处理副本。上线前确定私下受理删除请求的渠道和回执核验方式，不能仅凭公开编号删除。

## 截图与部署取舍

**首版只收文字。** 截图有助于定位字形、布局和弹窗问题，也可能包含桌面通知、序列号和照片位置。以后如开放，建议仅允许用户手动选一张图，先裁剪、遮挡、清除元数据并再次预览。服务端还需验证真实格式、大小和像素上限，评估安全解码与重编码的 CPU 开销。

图片可放在独立私有 R2 存储桶，禁用公开访问。Issue 只记录随机对象标识，维护者通过身份验证后查看。建议 7 天自动删除，建单失败时清理孤立文件。[R2 标准存储免费层](https://developers.cloudflare.com/r2/pricing/)每月含 10 GB·月存储、100 万次 A 类和 1,000 万次 B 类操作。是否接受开通计费、超额费用和额外访问控制，应单独决定。

| 选择 | 成本与条件 |
| --- | --- |
| 维持现状 | 无需新增服务。使用现有公开 GitHub Issues 需登录，提交者须先去除敏感信息。 |
| 小范围试用 | 可先用 [workers.dev](https://developers.cloudflare.com/workers/configuration/routing/workers-dev/) 免配自有域名。用虚构数据验证私库权限、重复提交、限流、断网、日志和清理，实测目标地区及两端的可达性。 |
| 长期运行 | 评估自有域名、DNS 和续费成本，指定值守人，监测剩余额度和失败率。异常时关闭入口、撤销凭据并处理留存数据。反馈服务不可用时，刷写、模拟和更新仍应正常工作。 |

决定试用前需确认谁负责处理报告、可接受的日上限与费用、保存和删除规则，以及是否确实需要截图。以上均为备选设计，不涉及部署或客户端改动。
