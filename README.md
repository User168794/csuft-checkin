# 平安打卡 · csuft-checkin

> 中南林业科技大学学工部「平安打卡」多端自动化客户端仓库：包含 **Android 客户端**（当前代码版本 **v2.21**）与全新精简整合的 **Windows 桌面端**（[`desktop/`](desktop/README.md) · **The Spider 平安打卡专版**）。  
> Android 端仓库仅提供核心源码与技术文档（不提供预编译 APK）；Windows 桌面端在保留三合一保活与内置 `mitmproxy` 抓包提取 `openid` 能力的同时，提供打包好的单文件 `.exe`（见 GitHub Releases）。

个人自用工具，仅供学习交流。**使用须知与免责声明见文末。**

## 🖥️ Windows 桌面端（`desktop/` · The Spider 专版）

从 The Spider 精简整合的独立桌面版（Windows + PySide6），**移除了无关功能模块，仅保留平安打卡与抓包取号**：

- **内置轻量抓包（`mitmproxy`）**：一键安装用户级根证书并开启本地代理，仅监听学校域名自动捕获你的 28 位微信 `openid`（捕获成功立即停止代理并清理临时目录），走 `grant_type=wxapp` 签发 **18.56 天 `access_token` 且支持无限无感重签**。
- **三合一登录方式**：同时支持 **微信抓包 `openid`**、**CAS 短信（`rememberMe=true` 7 天 TGC + 2h 换票）**、**CAS 学号密码直登（RSA 公钥加密）**。
- **本地安全保护**：所有凭据采用 Windows **DPAPI** (`CryptProtectData`) 加密存放于 `%APPDATA%\TheSpiderCheckin\`，运行日志与诊断输出自动脱敏，异常退出下次启动自动恢复系统代理；支持密码加密 `.spiderbak` 备份导入导出。
- 详情与从源码打包见 [desktop/README.md](desktop/README.md)，开箱即用的 `TheSpiderCheckin.exe` 请从本仓库 **Releases** 页面下载。

## ✨ 功能特性

**登录、多账号与续期**
- 🔐 手机号短信登录（学校官方 CAS 免密通道 + `rememberMe=true` 7 天持久会话），只需一次验证码
- 👥 **多账号管理**（最多 20 个）：支持备注、启用/停用、排序调整（`1..N`）、单号重登与删除
- ♻️ **2 小时统一换票 + 死会话去重**：每 2 小时所有启用账号按序统一换票，将 `refresh_token` 的 7 天有效期持续往后顺延；确认 `TGC` 失效（`tgc_dead`）后仅首次提醒一次并停止无效轮询与刷屏，并在打卡令牌到期前 24 小时给出临期提醒
- 🐕 **补换接力与看门狗**：单账号因服务端随机抖动临时换票失败时，由补换链（20 秒单轮预算 + 轮转游标 + 60 秒看门狗）立即接力直至成功；连续失败超 10 分钟提醒，死会话自动停链
- 📊 **有效期可视化**：主页卡片与账号列表直接展示打卡令牌有效期（`MM-dd HH:mm`）与会话失效状态
- 🔒 **加密存储与备份**：本地 TGC 使用 Android Keystore（`AES/GCM/NoPadding`）加密落盘且关闭系统备份（`allowBackup="false"`）；支持设置密码导出/导入加密账号备份（`PBKDF2` + `AES-GCM`）

**自动打卡**
- ⏰ 打卡窗口 21:00–22:30，四班次自动尝试：21:05 / 21:35 / 22:05 / 22:25（精确闹钟调度），启用账号按列表 `1..N` 顺序依次执行
- 🚫 已打卡自动跳过、静默不打扰；每天只允许打卡一次
- 🎯 提交坐标每次现算（两级随机），不是固定坐标

**运行保障**
- 📋 运行日志（诊断）：打开 / 关闭 / 退后台 / 心跳 / 班次触发 / 换票补换 / 结果，全量可查（保留最近 1000 条）
- 💓 后台心跳（每 15 分钟）：万一被系统清理，也能从日志定位"活到几点"
- 🔔 状态栏通知：打卡结果 / 22:35 复核判词 / 会话失效提醒 / 连续换票失败提醒
- ⚡ 免杀引导：电池优化白名单（一键申请）+ 自启动 / 后台高耗电 / 最近任务锁定（本地化引导）

## ⚙️ 工作原理

### 1️⃣ 登录链路（CAS 短信免密）

```text
手机号 ──► 打开 CAS 登录页（取 execution）
       ──► passwordlessTokenSend      发送短信验证码
       ──► 提交短信码（_eventId=submitPasswordlessToken）→ 获得 TGC
       ──► 票据跳转链换票（ST）→ 得到 tgc
       ──► OAuth2 换发 access_token + refresh_token
```

- 这是学校的**官方免密登录通道**，App 内 1:1 复刻 —— 不涉及抓包 / 证书 / 代理
- **7 天持久化 `TGC`**：短信提交体附加 `rememberMe=true`（服务端返回 `Set-Cookie: TGC=...; Max-Age=604800`），避免无属性短会话 Cookie 在后台闲置或断网时快速过期
- 换票跳转链存在服务端随机抖动 → 客户端内置**多轮重试与退避**（登录时约 1 分钟内自愈；自动换票专用 `silentRenewFast` 无 `Thread.sleep` 等待）
- **2 小时统一换票 + 补换接力**：每 2 小时对所有启用账号统一换票；若某账号遇到临时失败，仅将该账号标记为待补换，由补换链按 20 秒单轮预算 + 轮转游标（防慢账号饿死后续账号）+ 0 秒闹钟接力重试，并由 60 秒看门狗在广播被系统中断时兜底；若重出票返回 HTTP 200 或 302 无 ticket 判为死会话，则置 `tgc_dead=true`、清标记停链、**仅首次通知提醒**，后续主轮与保活自动跳过该账号直至重登
- **临期兜底提醒**：当某账号有效 `refresh_token` 距到期不足 24 小时时推送一次提醒（按到期时间戳去重）
- 并发保护：换票写入前通过 `ensureAccount` 二次确认目标账号未被删除或切换，避免写入错位
- 之后每次打卡前也可按需通过 `refresh_token` 或 `silentRenew` 自动换新令牌

### 2️⃣ 打卡链路（三个接口）

| 步骤 | 接口 | 作用 |
| --- | --- | --- |
| ① 查 | `dormSignRecord/getOne` | 今日是否已打卡（已打卡直接跳过） |
| ② 拉 | `dormSignTask/getTaskByIdForApp` | 任务详情（允许半径 `locationAccuracy`、`roomId` 等） |
| ③ 交 | `dormSignRecord/stuSign` | 提交打卡（实时签名 + 坐标 + 日期），失败自动重试 ≤ 4 次 |

提交后立即复查确认，结果写入运行日志与「最近记录」。

### 3️⃣ 坐标策略（两级随机）

```text
宿舍登记点（原点）
  └─ ① 以原点为圆心，300m 圆内均匀随机 → P1
       └─ ② 以 P1 为圆心，500m 圆内均匀随机 → P2（最终提交 P2）
```

- 距登记点最远约 800m；服务端允许半径 = 任务详情 `locationAccuracy`（实测 2000m，余量 2.5×）
- 每次提交**现算**，不存在固定坐标模式

### 4️⃣ 定时调度

- 打卡窗口 21:00–22:30；班次 21:05 / 21:35 / 22:05 / 22:25；22:35 复核（所有启用账号按 `1..N` 顺序遍历）
- `AlarmManager` 精确闹钟 + 开机自动重挂（`BOOT_COMPLETED`）+ 15 分钟心跳 + 60 分钟 CAS 保活 + 2 小时统一换票 + 60 秒补换看门狗
- 「每日自动打卡」「窗口结束后复核」两个开关默认开启；会话保活与换票与自动打卡开关独立，只要存在已登录账号即维持

### 5️⃣ 凭据加密与账号备份

- **本地会话加密**：`SecureStore` 使用 Android Keystore 托管 256 位 `AES/GCM/NoPadding` 密钥（别名 `csuft_checkin_session_v1`）加密存储各账号 TGC；清单声明 `android:allowBackup="false"` 防止系统级明文备份带出应用数据
- **密码加密备份**：`Backup` 支持将当前账号列表及会话状态导出为 JSON 封包，使用用户输入的密码（至少 4 位）经 `PBKDF2WithHmacSHA1`（120,000 次迭代）派生 256 位 AES 密钥，以 `AES/GCM/NoPadding` 加密；导入时同号覆盖、新号追加（上限 20 个账号）

## 🔏 请求签名（FlySource-sign）

每个请求实时计算签名：

```text
inner = md5( 毫秒时间戳 + token )
sign  = md5( 相对路径 + "?sign=" + inner ) + "1." + base64( 毫秒时间戳 )
```

| 请求头 | 值 | 备注 |
| --- | --- | --- |
| `FlySource-Auth` | access_token | **原始值**，不加 `Bearer ` 前缀 |
| `FlySource-sign` | 上式现算 | 每次请求重新计算 |
| `Authorization` | `Basic <客户端级常量>` | 网页客户端级公共凭据（非个人，见 `Secrets.java`） |
| `User-Agent` | 完整浏览器串 | 不完整 UA 会被 WAF 拒绝（实测 400） |

请求体里的 `stuTaskId` 为**字段防篡改值**：

```text
stuTaskId = md5( {"latitude":"…","longitude":"…","locationAccuracy":"…",
                  "signDate":"…","taskId":"…","fileId":""} )
```

> 三个易错点：① 签名用**相对路径**且**剔除 query**；② token 用原始值（不要 bearer 前缀）；③ 时间戳为**毫秒**。

## 🔬 会话生命周期与续期路线实测（技术总结）

针对“能否靠一次登录突破 7 天有效期限制”，对 `cas.csuft.edu.cn` 与 `simp.csuft.edu.cn` 官方接口做了对照实测（以下结论均已脱敏，不含任何个人凭据）：

| 通道 | 凭据 / 接口 | 实测令牌寿命 | 能否顺延 / 续签 | 局限与安全边界 |
| --- | --- | --- | --- | --- |
| **网页 `refresh_token`** | `grant_type=refresh_token` | `access` 1 小时 / `refresh` **固定 7 天** | 每次换发新串，但 **`exp` 一秒不顺延** | 到第 7 天必定失效，单靠它无法跨周 |
| **CAS 短信 + `rememberMe`**（本 App 默认） | `submitPasswordlessToken` + `rememberMe=true` → `grant_type=cas` | `TGC` **7 天**（`Max-Age=604800`）+ `refresh` 7 天 | 每次 `grant_type=cas` 会**顺延新 `refresh` 的 7 天 `exp`** | 重出票不刷新 `TGC` Cookie，约 7~14 天仍需收一次短信 |
| **CAS 密码 + `rememberMe`** | 账号密码表单（`currentMenu=1`, `_eventId=submit`, RSA 公钥 `/cas/jwt/publicKey`, `rememberMe=on`） | `TGC` **7 天**（`Max-Age=604800`） | 常用 IP 下可免短信重登刷新 7 天周期 | CAS 配置 `mfaEnabled=false`、`usedIpDetectorEnabled=true`（15 天常用 IP 静默）；换用陌生 IP 可能触发动态短信二次验证，且需本地保存密码 |
| **微信小程序 `wxapp`** | `GET /api/flySource-base/openApi/getOpenidByJsCode` 取 `openid` → `POST /api/flySource-auth/oauth/token`（`grant_type=wxapp`, `bindState=0`, `Web-Type=wxapp`） | `access_token` **`1,603,999` 秒（约 18.56 天）** / `refresh` 7 天 | 实测仅凭静态 `openid`（不带 `jsCode`）即可再次 `HTTP 200` 签出全新 **18.56 天** `access_token` 与顺延后的 `refresh_token` | **高度敏感**：`openid` 在服务端几乎等价于免密凭据，且首次提取依赖抓包；**严禁写入公开源码或共享给他人** |

补充协议细节（来自公开前端资源与 CAS 配置实测）：
- 学工网页前端（`/api/flySource-auth/oauth/token`）自身只在令牌使用超过 `3000` 秒后调用 `grant_type=refresh_token`，遇到 `401` 直接清空本地态跳回登录页，**没有**自动重走 CAS 换票的逻辑；
- CAS 配置 `userLogin.kickoutEnabled = false`，同账号多端登录默认不互踢；
- 小程序端 `grant_type=wxapp` 请求体字段为：`tenantId=000000&username=&password=&grant_type=wxapp&openid=<个人28位openid>&bindState=0&scope=all`（需带小程序客户端级 `Authorization: Basic <公共凭据>` 与 `Web-Type: wxapp`、`Tenant-Id: 000000`）。

> 本仓库作为**公开开源的零门槛客户端**，默认只保留「CAS 短信 + `rememberMe=true`」主线，不内置个人 `openid`、也不要求用户保存明文密码或安装抓包证书。

## 🚶 走过的路：我们为什么放弃了「小程序抓包逆向」？

本项目**早期的实现方式，正是同校其他软件现在还在用的那条路** —— 抓包 + 小程序逆向：

```text
① 抓包    对「中南林学工」小程序的完整打卡会话抓包（手机代理 + 证书）
② 逆向    解密小程序包体，逐行还原其请求签名拦截器
③ 复刻    得到请求签名算法（FlySource-sign，见上节）与全部业务接口
④ 复用    从抓到的会话里提取 FlySource-Auth 令牌（JWT），交由脚本 / App 打卡
```

早期版本（v1.x）就是这么运行的：令牌内置进 App（自用版）、手动粘贴（分享版），签名算法也正来自这次逆向。它能跑通，但有几个绕不过去的问题：

| # | 问题 | 具体表现 |
| --- | --- | --- |
| 1 | **令牌短命** | JWT 约 10–20 天过期，必须重新抓包采集 |
| 2 | **使用门槛高** | 使用者要装证书、开代理、在微信里走一遍登录流程 —— 对普通同学几乎不可能 |
| 3 | **环境脆弱** | 微信版本更新、小程序加密升级，逆向链路就要返工 |
| 4 | **凭据外流** | 想给同学用，就得把会话令牌交给对方 / 被采集 |
| 5 | **自动采集也不易** | 为此调研过「令牌录制器」（App 内 VpnService 全局抓包 + 本地 MITM 自动取令牌），卡在 Android 证书信任限制与微信加密保护上，做不干净 |

**转折点**：在系统梳理学校的登录方式时发现，CAS 提供**官方短信免密登录**（`passwordlessTokenSend`）—— 「拿令牌」根本不需要抓包，App 内用「手机号 + 短信验证码」就能走完整个 OAuth 流程。

于是 **v2.0 起彻底换轨**：

- ✅ 去掉抓包 / 证书 / 代理 —— 登录走官方标准流程
- ✅ 去掉 10–20 天的令牌重采 —— `refresh_token` 滑动续期
- ✅ 去掉「把令牌交给别人」 —— 凭据只留在本人手机
- 签名算法继续沿用（它属于服务端协议层，与客户端形态无关）

> 一句话：那条老路我们是**走通之后主动放弃的** —— 不是能力问题，而是它的「维护成本 / 使用门槛 / 隐私代价」不适合做成给普通人用的小工具。

## 为什么我们不怕二次认证以及完全 0 门槛自动化？（与同校其他软件相比）

学校账号启用了**短信二次认证**。同校常见的另一条路线（采集微信小程序会话）因此走不通「学号 + 密码」，只能抓包把会话 token 采出来复用：使用者要配合装证书、开代理、被别人采集一次，而且 **token 约 18–20 天过期，需要重新采集**。

我们直接走 **CAS 官方短信登录** —— 「二次认证」在我们这里就是「唯一一次认证」：

| 对比项 | 本项目 | 常见路线（小程序会话采集） |
| --- | --- | --- |
| 登录方式 | 官方短信免密登录（本人一次） | 抓包采集小程序会话 |
| 证书 / 代理 | **不需要** | 需要（临时安装） |
| 长期维护 | **refresh_token 自动续期** | token 约 18–20 天过期需重采 |
| 凭据存放 | **只在本人手机** | 部署方服务器集中保管 |
| 请求出口 | **每台手机独立** | 默认同一服务器 IP |
| 提交坐标 | **两级随机（每次不同）** | 多为固定坐标 |

一句话：**装好 App、收一条本人短信，之后全自动。**

> 两条路线没有绝对好坏：服务器形态也有它的长处（手机不在线也能打卡、便于批量管理）。本项目按「个人自用、隐私优先、免维护」的目标取舍。

## 📱 使用说明

1. 仓库**不分发预编译 APK** —— 请参考下方「从源码构建」自行编译安装
2. 打开 App →「管理账号」→「添加账号」→ 输入手机号、获取并填写短信验证码（仅此一次）；可继续添加多个账号、调整顺序或导入/导出加密备份
3. 保持「每日自动打卡」「窗口结束后复核」两个开关开启
4. 按界面引导完成免杀设置（电池优化白名单 / 自启动 / 后台高耗电 / 最近任务锁定），确保到点能唤醒

## 🔨 从源码构建

依赖：`bash` + JDK（javac，d8 运行需 java）+ Android SDK（默认尝试 `build-tools 36.1.0` / `android-36.1`，缺失时自动回退到本机最新已安装版本，也可用环境变量指定）

```bash
# 机器路径与脚本默认不同时，用环境变量覆盖：
export ANDROID_SDK="C:/Users/<你的用户名>/AppData/Local/Android/Sdk"
# export ANDROID_BT_VERSION="34.0.0"
# export ANDROID_PLATFORM="android-34"
export JAVA_BIN="/d/JAVA/bin"                 # 含 javac 的目录
# export CHECKIN_OUT_DIR="/path/to/output"    # 产物输出目录（默认 = 仓库上一级）

bash build.sh
# 产物：平安打卡-v<版本>.apk（首次构建会自动生成 debug.keystore）
```

流水线为纯手工 `aapt2 compile/link → javac → d8 → zip 注入 classes.dex → zipalign → apksigner`，无需 gradle。

## 📂 目录结构

```text
CheckinApp/
├── AndroidManifest.xml          # minSdk 24 / targetSdk 36 / allowBackup=false
├── build.sh                     # 构建流水线（自动适配本机 SDK 版本）
├── gen_icons.py                 # 启动图标生成脚本
├── res/                         # 布局 / 字符串 / 图标 / 主题
└── src/com/csuft/checkin/
    ├── MainActivity.java        # 主界面：状态卡 / 令牌到期显示 / 多账号管理 / 备份导入导出 / 日志 / 白名单
    ├── Auth.java                # CAS 短信登录（含 rememberMe=true）+ 快速/退避换票 + OAuth 续期 + 并发校验
    ├── Backup.java              # 多账号加密备份（PBKDF2 + AES/GCM）导入与导出
    ├── CheckinCore.java         # 打卡核心：三接口 + 实时签名 + 两级随机坐标
    ├── CheckinScheduler.java    # 精确闹钟班次调度 + 心跳 + 2h 换票/补换/看门狗
    ├── TriggerReceiver.java     # 闹钟 / 开机广播接收 + 多账号按序打卡/复核 + 死会话去重与 24h 临期提醒
    ├── Notify.java              # 通知
    ├── Store.java               # 本地多账号状态、死会话标记与运行日志
    ├── SecureStore.java         # Android Keystore AES/GCM 加密存储 TGC
    └── Secrets.java             # 客户端级公共常量（无个人凭据）
```

## ⚠️ 须知与免责

- 本项目为个人自动化学习交流用途；打卡数据以学校系统为准
- 仓库中不含任何个人凭据（账号 / 令牌 / 学号均不落库、只存于手机本地）
- 任务 ID、登记点坐标等为学校侧公共配置常量
- 请遵守学校相关规定，使用风险自负

## 📄 License

未声明许可证（保留所有权利）。如需他人自由复用，可自行补充 MIT 等许可证。
