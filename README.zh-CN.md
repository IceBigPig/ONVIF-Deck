<div align="center">

<img src="docs/images/logo.png" width="112" alt="ONVIF Deck 图标">

# ONVIF Deck

**面向 macOS、Windows 与 Linux 的轻量级 ONVIF 摄像头发现、多镜头码流诊断与自愈式多路 RTSP 预览工作台。**

[![CI](https://github.com/IceBigPig/ONVIF-Deck/actions/workflows/ci.yml/badge.svg)](https://github.com/IceBigPig/ONVIF-Deck/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/IceBigPig/ONVIF-Deck?color=14b8a6&label=Release)](https://github.com/IceBigPig/ONVIF-Deck/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10--3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Qt](https://img.shields.io/badge/UI-PySide6%20%2F%20Qt6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![Platforms](https://img.shields.io/badge/Platform-macOS%20%7C%20Windows%20%7C%20Linux-0f172a)](https://github.com/IceBigPig/ONVIF-Deck/releases)
[![License](https://img.shields.io/github/license/IceBigPig/ONVIF-Deck)](LICENSE)

[English](README.md) · **简体中文**

</div>

![ONVIF Deck 多路实时预览工作区](docs/images/preview.png)

> 仓库内所有截图均使用 RFC 5737 文档专用地址（`192.0.2.x`）与合成测试画面，不包含任何真实摄像头、序列号、账号密码或私人场景。

## 为什么选择 ONVIF Deck

调试局域网 IP 摄像头时，往往要在老旧浏览器插件、笨重的厂商 VMS 客户端和反复拼接 RTSP 地址的终端命令之间来回切换。**ONVIF Deck** 将整条链路收拢到一个干净、响应迅速的桌面工作台中：

- **零插件跨平台即用**：基于 PySide6 与内置 FFmpeg，无需配置浏览器插件或安装庞大录像服务。
- **多传感器 / 多镜头清晰透明**：按 `VideoSourceToken` 独立分组，杜绝双目/枪球一体机“长焦低分主码流被误判为广角子码流”的常见问题。
- **断流自愈的实时监看墙**：内置 `TCP → UDP` 自动回退、无新帧看门狗、指数退避自动重连与自适应解码预算，适合长时间稳定值守调试。
- **操作系统级凭据隔离**：密码仅写入系统钥匙串 / 凭据管理器，界面内 RTSP 地址始终脱敏，一键复制时自动完成 URL 编码并附带凭据。

## 核心特性

### 1. 局域网发现与深度协议诊断
- **全网卡 WS-Discovery**：自动枚举全部活动 IPv4 网卡并发出组播探测，配套实时进度条；支持随时停止扫描与重扫自动重试异常设备。
- **带预校验的手动添加**：提供独立弹窗，输入 `IP`、`IP:端口` 或完整 URL 时实时预览规范化 `Device Service URL`，并支持同时录入备注名与专用账号。
- **智能去重与兼容合并**：基于规范化服务地址合并手动添加与组播发现结果，避免同一设备重复出现。
- **严密认证与 Media2/Media1 回退**：每次 `401` 挑战重试重新生成随机 WS-Security Nonce，杜绝重放拒收；支持 HTTP `Date` 响应头时钟偏移自动补偿；当 Media2 读取异常或无法获取任何有效 RTSP URI 时自动回退至 Media1。

### 2. 多镜头与主子码流智能分级
- **视频源隔离分级**：仅在同一个 `VideoSourceToken` 内排序像素、码率与帧率，准确识别主码流、子码流与辅助码流。
- **镜头语意提示**：结合 Profile / Source / Encoder 名称自动提示广角、长焦、全景、近景与热成像通道。
- **通道锁定切换**：双击聚焦或切换 `1 / 4 / 9` 分屏时，优先保留当前镜头通道，不会从通道 2 跳回通道 1。

### 3. 自愈式多路 RTSP 实时监看墙
- **全铺满暗色监看画布**：支持单画面、四分屏与九分屏，移除多余留白，直接通过 `QPainter` 等比绘制画面，避免主线程高频图像缩放卡顿。
- **自适应解码预算**：单画面 / 聚焦模式上限 `1280px · 25 FPS`，多分屏模式自动切换 `768px · 15 FPS` 并优先子码流，兼顾清晰度与 CPU 占用。
- **异常自恢复**：`TCP → UDP`（`461 Unsupported Transport`）自动回退、10 秒连接超时检测、8 秒无新帧看门狗、`2s / 4s / 8s` 指数退避自动重连，并提供画面内“重试连接”按钮。
- **完整监看操控**：支持一键填入空闲画面、重连全部异常、分屏间拖拽互换位置、暂停/继续、单路截图、实时分辨率/FPS 读数与右键快捷菜单。
- **工作现场自动恢复**：手动添加的摄像头与上次的预览墙布局（画面位置 + 码流选择）会被记住，下次启动后设备一就绪即自动回到原位。
- **防账号锁定**：RTSP 认证失败时不再自动反复重连，避免触发摄像头“多次密码错误锁定账号”，并提示前往凭据管理更新。

### 4. 预览即控：PTZ 云台控制面板
- **与监看墙一体**：单击任意画面即设为“当前画面”（青色描边）；支持 ONVIF PTZ 的设备会在画面标题栏显示摇杆按钮、在设备卡片显示“云台”徽标，右侧面板自动绑定到该画面的设备与码流 Profile。
- **按住即转的八向圆盘**：按住扇区持续转动（ONVIF `ContinuousMove`），拖动到相邻扇区即时换向，松开立即停止；中心按钮一键回原点。变倍 `+ / −`、近/远对焦（Imaging 服务）同样“按住生效、松开停止”，并提供 10 档速度调节。
- **预置位管理**：列出、双击转到、以自定义名称保存当前位置、删除预置位。
- **键盘与安全**：方向键转动、`+ / −` 变倍、`Home` 回原点；转动指令在后台线程合并发送，停止指令保证送达，窗口失焦、收起面板或切换画面时自动停止，避免云台“跑飞”。

### 5. 系统级凭据安全与工程化交付
- **统一双栏凭据工作区**：左侧直观列出“全局默认账号”与全部摄像头（标明“继承默认”/“专用凭据”），右侧一键保存、测试连接或“恢复使用默认账号”。
- **保存即自动重试**：更新默认或专用凭据后，读取失败的设备会自动重新读取，预览墙中失败/超时的画面也会使用新凭据重连。
- **有序并发读取**：大量设备同时上线时最多并行读取 4 台，其余排队，避免瞬间占满网络与线程。
- **结构化运行日志**：上限 2,000 条的分级着色日志，支持“全部 / 错误与警告 / 发现与认证 / 实时预览”筛选芯片、关键字搜索、一键复制与导出 `.log`。
- **克制且清晰的动效反馈**：侧边栏滑动高亮条与实时计数角标、脉冲状态点、连接旋转指示器、自动消失浮动提示 Toast 与内联 `✓` 复制反馈。

## 下载与快速上手

### 预编译安装包（v1.3.0）

| 平台 | 文件 | 说明 |
| :--- | :--- | :--- |
| macOS (Apple Silicon) | [`ONVIF-Deck-v1.3.0-macOS-arm64.dmg`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-macOS-arm64.dmg) | 推荐，支持 M1–M4+，拖入“应用程序”安装 |
| macOS (Apple Silicon) | [`ONVIF-Deck-v1.3.0-macOS-arm64.zip`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-macOS-arm64.zip) | 免安装压缩包 |
| Windows (x64) | [`ONVIF-Deck-v1.3.0-Windows-x64.zip`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-Windows-x64.zip) | 解压后运行 `ONVIF-Deck\ONVIF-Deck.exe` |
| Linux (x64) | [`ONVIF-Deck-v1.3.0-Linux-x64.tar.gz`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-Linux-x64.tar.gz) | 解压后运行 `./ONVIF-Deck/ONVIF-Deck` |
| 校验和 | [`SHA256SUMS.txt`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/SHA256SUMS.txt) | 完整发布清单见 [v1.3.0 版本说明](docs/releases/v1.3.0.md) |

> **macOS 首次启动提示**：二进制构建使用临时签名（ad-hoc signature），暂未经过 Apple 公证。若首次打开被拦截，请按住 `Control` 点击应用 → 选择“打开” → 再次确认“打开”（通常仅需一次）。Windows 若弹出 SmartScreen 提示，可核对 `SHA256SUMS.txt` 后继续运行。

### 从源码运行

环境要求：Python `3.10–3.13`，桌面环境（macOS / Windows / Linux），优先调用系统 FFmpeg，未安装时自动使用内置 `imageio-ffmpeg`。

```bash
git clone https://github.com/IceBigPig/ONVIF-Deck.git
cd ONVIF-Deck

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e .
onvif-deck
```

## 工作区界面预览

### 设备发现与码流诊断
左侧支持实时搜索与状态筛选（全部 / 在线 / 待处理 / 多通道），右侧清晰呈现协议版本（Media2 / Media1）、设备字段与各通道码流芯片；点击“复制 RTSP”即可获取带凭据的可播放地址。

![设备发现与码流诊断](docs/images/discovery.png)

### 统一双栏凭据管理
左栏一目了然区分“全局默认账号”与“专用凭据”设备，右栏支持直接测试连接或一键恢复默认账号。

![统一双栏凭据管理](docs/images/credentials.png)

### 结构化运行日志
分级着色输出扫描、认证、协议回退与重连事件，支持分类筛选、搜索、复制及导出 `.log`。

![结构化运行日志](docs/images/logs.png)

## 交互手势与快捷键

| 操作 / 快捷键 | 作用 |
| :--- | :--- |
| `Ctrl / Cmd + 1` ~ `4` | 快速切换“设备发现 / 实时预览 / 凭据管理 / 运行日志” |
| `Ctrl / Cmd + R` | 发现页：重新扫描局域网；预览页：重连所有异常画面 |
| `Ctrl / Cmd + F` | 聚焦当前页面搜索框（发现页 / 日志页） |
| `Esc` | 退出单路聚焦模式，恢复原分屏布局 |
| `Ctrl / Cmd + C` | 复制当前选中文本、设备完整报告或含凭据 RTSP URL |
| 双击设备卡片 | 直接将摄像头加入空闲预览位 |
| 拖拽设备卡片 → 预览位 | 将摄像头指定投放到目标分屏窗口 |
| 拖拽预览位标题栏 → 另一预览位 | 互换或移动两个预览画面的位置 |
| 双击预览画面 | 锁定当前镜头通道并切换至主码流聚焦 / 恢复分屏 |
| 右键设备卡片 | 加入预览、重新读取、复制设备信息 / IP 地址、从列表移除 |
| 单击预览画面 | 设为当前画面，并将云台面板绑定到该画面 |
| `←` `→` `↑` `↓`（按住） | 云台转动（实时预览页，且未在输入框中输入时） |
| `+` / `−`（按住） | 云台变倍放大 / 缩小 |
| `Home` | 云台回到原点 |

## 协议说明、安全机制与边界

- **凭据存储**：macOS 使用“钥匙串访问”，Windows 使用“凭据管理器”，Linux 使用 Secret Service / KWallet；普通配置仅记录用户名、标签与绑定关系，绝不落盘明文密码。
- **剪贴板安全**：界面中 RTSP 地址默认脱敏显示；复制操作会按设计写入 URL 编码后的账号密码以便直接粘贴到 VLC / ffplay，使用后请注意及时清理剪贴板，勿粘贴到 Issue 或群聊。
- **网络与组播边界**：WS-Discovery 使用 UDP `239.255.255.250:3702`，访客 Wi-Fi、AP 隔离、VLAN 与防火墙可能拦截扫描，可改用“手动添加摄像头”。
- **写操作与 TLS 说明**：设备发现与码流诊断只调用只读 ONVIF 接口；唯一会改变摄像头状态的是你主动触发的云台操作（转动、保存/删除预置位）。为兼容局域网设备常见的自签名证书，默认跳过摄像头 TLS 证书校验，请勿添加不可信公网 URL。

安全反馈与部署建议请见 [SECURITY.md](SECURITY.md)。

## 开发、测试与演示

```bash
python -m pip install -e ".[dev]"
ruff check src tests scripts
QT_QPA_PLATFORM=offscreen pytest -q
```

启动不访问网络的脱敏演示环境（或重新生成全部文档截图）：

```bash
python scripts/demo.py --page preview
xvfb-run -a -s "-screen 0 1920x1200x24" python scripts/demo.py --capture-dir docs/images
```

跨平台打包与自动化发布流程见 [docs/BUILDING.md](docs/BUILDING.md)，版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 参与贡献与开源许可

欢迎提交 Issue 和 Pull Request，提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，并确保日志与截图中已移除账号密码、公网 IP、序列号及私人画面。

本项目基于 [MIT License](LICENSE) 开源。ONVIF 是 ONVIF, Inc. 的商标，本项目为独立开源项目，与 ONVIF, Inc. 无关联或背书关系。
