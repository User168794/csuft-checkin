# The Spider · 平安打卡桌面版

> 基于 The Spider 架构精简重构的 **中南林业科技大学「平安打卡」专项桌面端**（Windows / Python + PySide6，对应总览见 [仓库主 README](../README.md)）。  
> 移除了与打卡无关的功能模块，仅保留 **平安打卡、内置抓包取 openid、CAS 三合一保活与加密备份**，所有运行数据与凭据均只在本地加密保存。

## 核心特性

1. **三合一认证与自动续期**
   - **微信抓包取 `openid`（推荐）**：内置 `mitmproxy` 轻量抓包引擎，一键自动信任用户级 Root 证书并切入本地代理；你在电脑端微信打开「中南林学工」小程序并进入一次平安打卡页面后，自动捕获你的 28 位 `openid`、立即关闭代理、恢复原始系统代理并自动清理临时抓包目录。走 `grant_type=wxapp` 可签发约 **18.56 天** 的 `access_token` 并支持无感无限重签。
   - **CAS 短信免密（`rememberMe=true`）**：签发 **7 天持久化 `TGC`**，后台每 2 小时自动换票顺延会话至约 14 天。
   - **CAS 学号密码直登（`rememberMe=on`）**：实时获取 `/cas/jwt/publicKey` 执行 RSA PKCS#1 v1.5 加密登录；可选以 Windows DPAPI 本地加密保存密码，过期自动重登。
2. **准点自动打卡 + 校时 + 复核**
   - 支持联网校准北京时间，避免本机系统时间偏差错过打卡窗口。
   - 自动班次 `21:00 / 21:10 / 21:25` 打卡、`22:31~23:59` 窗口补跑、`22:35` 自动查询复核提醒。
   - 严格还原客户端坐标取整与 `FlySource` 请求签名算法，支持最多 **20 个账号** 按顺序打卡。
3. **本地安全与隐私设计**
   - **Windows DPAPI (`CryptProtectData`) 加密存储**：账号 `openid`、`TGC`、密码、`JWT` 保存在 `%APPDATA%\TheSpiderCheckin\state.dat`（含 `.bak` 原子写回滚）。
   - **AES-GCM 密码保护备份**：支持导出 / 导入 `.spiderbak` 跨机迁移文件（PBKDF2-HMAC-SHA256 120,000 次迭代）。
   - **运行日志与诊断自动脱敏**：`logs/` 及诊断 JSON 自动掩码手机号、邮箱、`openid` 与长 Token。
   - **崩溃安全代理恢复**：若抓包期间意外断电或强制结束进程，下次启动自动依据备份还原原有 Windows 系统代理。

## 目录结构

```text
desktop/
├── app.py                  # 主入口（含 --mitm-worker 子进程模式与单实例保护）
├── build.py                # PyInstaller 单文件 .exe 打包脚本
├── requirements.txt        # 运行依赖
├── requirements-build.txt  # 打包依赖
├── config/settings.py      # 本地配置管理
├── core/
│   ├── constants.py        # 域名、校门基准坐标与调度窗口常量
│   ├── timesync.py         # HTTP Date 北京时间校准
│   ├── store.py            # DPAPI 状态存储与 AES-GCM 加密备份
│   ├── auth.py             # wxapp / CAS 短信 / CAS 密码登录与换票
│   ├── checkin.py          # FlySource 签名、随机校园内坐标与打卡提交
│   └── scheduler.py        # 后台定时打卡、补跑、复核与续期调度器
├── netcap/
│   ├── addon_save.py       # 仅过滤 school 域名并脱敏提取 openid 的 mitmproxy 插件
│   ├── certs.py            # mitmproxy CA 生成与当前用户 Root 证书导入
│   ├── system_proxy.py     # Windows 系统代理备份、切换与崩溃恢复
│   ├── proxy.py            # mitmproxy 子进程管理
│   └── recorder.py         # 一键抓包会话生命周期封装
├── ui/                     # PySide6 简笔画风四页主界面与系统托盘
└── tests/                  # 离线单元测试
```

## 从源码运行与打包

```powershell
# 1. 安装依赖
pip install -r requirements-build.txt

# 2. 运行离线单元测试
python -X utf8 -m unittest discover -s tests -v

# 3. 直接启动源码版
python -X utf8 app.py

# 4. 打包为单文件可执行程序（产物位于 dist/TheSpiderCheckin.exe）
python -X utf8 build.py
```

## 免责与隐私说明

- 本工具仅向原校方服务接口发送与官方小程序/网页端一致的请求，不包含任何第三方服务器或遥测回传。
- `mitmproxy` 根证书仅用于本地临时抓包识别你自己的微信小程序 `openid`，仅作用于当前 Windows 用户的受信任根证书存储，且抓包默认只记录学院域名事件，捕获完成即停止代理并清除临时抓包文件。
