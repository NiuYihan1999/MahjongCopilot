# 麻将 Copilot / Mahjong Copilot

麻将 AI 助手，基于 mjai (Mortal模型) 实现的机器人。会对游戏对局的每一步进行指导。现支持雀魂三人、四人麻将。

## Windows x64 便携版

本分支基于 [latorc/MahjongCopilot](https://github.com/latorc/MahjongCopilot) v0.6.0，从 v0.7.0 开始使用自己的 [GitHub Releases](https://github.com/NiuYihan1999/MahjongCopilot/releases)。

1. 退出旧版。在发布页下载 `MahjongCopilot-windows-x64.zip`，全部解压到一个新的可写目录，例如 `D:\MahjongCopilot`。保留 `_internal` 等子目录。无需安装程序、Python、系统服务或管理员权限。
2. 从旧目录复制自己的 `models` 文件夹和 `settings.json` 到新 EXE 旁。同一台电脑可按需复制 `chrome_ext` 及兼容 Python 3.11 x64 的 `libriichi3p`。首次从原版迁移时，建议让新版自动创建浏览器配置目录，再登录游戏。请保留旧版以便回退。不要用旧版的 EXE、`version` 或 `_internal` 覆盖新包。
3. 双击 `MahjongCopilot.exe`。使用本地模型时，请确认设置中的文件名与 `models` 中的文件一致。发行包包含程序运行环境和备用浏览器，模型权重、三麻扩展、在线账号及个人数据由使用者提供。

### 从 v0.7.0、v0.7.1 或 v0.7.2 升级

这三版的内置更新器只会下载完整包。想节省流量，请在 [v0.7.3 发布页](https://github.com/NiuYihan1999/MahjongCopilot/releases/tag/v0.7.3) 找到与当前版本匹配的 `MahjongCopilot-patch-from-v当前版本.zip`。例如原来是 v0.7.2，就选 `MahjongCopilot-patch-from-v0.7.2.zip`。关闭程序及其游戏浏览器，备份原目录，将补丁内容直接解压到原 EXE 所在目录并覆盖，再双击原位置的 EXE。补丁只适用于对应版本的完整便携目录。没有匹配的补丁、原程序文件有缺失或已自行修改时，请使用完整包。

### 从 v0.7.3 开始在软件内增量更新

1. 打开软件后自动检查，也可点 **帮助 → 检查更新**。发现新版时，程序先读取发布页的文件清单，在本地比对程序文件的大小和 SHA-256。窗口会显示预计下载量、更新文件数和本地复用文件数。个人模型、游戏登录数据和设置不参与比对。
2. 点击 **下载增量更新**。程序只请求新版 ZIP 中新增、缺失或内容不同的文件所占的压缩数据，跨版本升级也可用。服务器或代理不支持分段请求时，更新会停止并提示，不会自动改下整包。如果某次发布未提供清单，窗口会明确标出 **下载完整包**。
3. 保持程序开启。文件会在同目录的 `.updates` 内组装成完整的新版本，并逐一校验。虽然只下载变化的文件，仍需预留约两份完整程序解压后的磁盘空间。结束对局后点击 **更新并重启** 并确认。

程序只替换 `MahjongCopilot.exe`、`_internal`、`resources`、`liqi_proto`、`proxinject`、`LICENSE`、`version`。文件被占用等错误会触发回滚。若遇到断电或提示恢复未完成，请保留 `.updates` 下的备份，可以另解压一份发布包，再复制个人数据。便携版不会注册为已安装程序，也不会修改系统证书库。要移动程序，请完全退出后移动整个文件夹。跨 Windows 用户或设备时可能需要重新登录。

## 牌谱下载与 Tampermonkey

从 v0.7.5 起，Copilot 游戏页面右上角常驻 **牌谱** 按钮。点开后，选择 **固定** 可让整个面板保持展开，浏览器也会记住这个设置。再点 **已固定** 可解除固定。点击 **牌谱** 按钮可随时收起或展开面板。

1. 在雀魂中打开牌谱回放。看到「牌谱已就绪」后，在面板中点 **下载天凤 JSON**，也可直接按 **S**。在输入框打字不会触发下载。
2. 保存成功后，点 **打开文件** 即可在同一浏览器的新标签页查看最近一次保存的 JSON。点 **打开文件夹** 可在 Windows 资源管理器中查看所有牌谱。
3. 文件直接保存在 `MahjongCopilot.exe` 旁的 `replays` 文件夹，更新程序时会保留。也可以从 **帮助 → 打开牌谱目录** 进入。v0.7.4 的 Edge 下载记录指向临时文件，之前已经保存的正式文件仍在此目录。新版使用游戏内面板，不再生成一条临时的浏览器下载记录。

程序随包提供 [MahjongCopilot-Replay.user.js](resources/MahjongCopilot-Replay.user.js)，每次打开游戏页时都在页面脚本之前加载，无需刷新。Edge、内置 Chrome 和备用配置均可直接使用。脚本只处理本页打开的回放，支持普通三麻和四麻。部分长牌谱需要从游戏提供的地址读取数据。转换在本机执行，不会提交给第三方分析服务。导出的 JSON 含玩家昵称及牌谱编号，分享前请检查内容。

若还想在 **Tampermonkey** 中管理这份脚本，在 Copilot 的独立配置中完成一次安装即可。

1. 勾选 **设置 → 启用浏览器插件**，保存，关闭并重新打开 Copilot 的游戏浏览器。带星号的备用配置不启用扩展。
2. 点 **帮助 → 安装 Tampermonkey**，在官方商店确认添加。按[扩展说明](https://www.tampermonkey.net/faq.php?ext=dhdg&q=Q209)在扩展详情中开启「允许用户脚本」。
3. 检测到扩展启动后，程序会尝试打开脚本安装页。确认安装即可。如果没有弹出，点 **帮助 → 导入牌谱脚本**。无法访问 GitHub 时，也可以在 Tampermonkey 中新建脚本，用便携目录下 `resources/MahjongCopilot-Replay.user.js` 的全部文本替换模板并保存。

内置脚本与扩展中的同一脚本共用一个运行标记，避免重复下载。只需要导出时，可保留默认设置。转换器与测试样本改编自 [AsaChiri/majsoul-naga](https://github.com/AsaChiri/majsoul-naga/tree/75d815e41855149823d985be86359233a64d869b)，沿用 [MIT 许可](tests/fixtures/LICENSE-AsaChiri)。

## 浏览器窗口

从 v0.7.2 起，首次升级和全新解压均默认启用 **设置 → 启动窗口 → 自动最大化**，效果与点击浏览器右上角的最大化按钮相同，保留地址栏和 Windows 任务栏。也可以在这里选择窗口尺寸，保存后下次打开游戏浏览器时生效。

游戏使用网页实际可见的区域。还原、拖动窗口或切换显示器后，页面随窗口调整。宽屏上左右可能留边，以完整显示 16∶9 画面和底部菜单。更新时无需删除或重新复制浏览器数据。

从 v0.7.3 起，Copilot 启动 Edge 或内置 Chrome 时会省去地址栏下方的自动测试提示条。浏览器仍由 Copilot 控制，仅使用程序自己的配置目录。日常使用的浏览器设置不变。

## 网页与游戏下载

默认使用 **便携网页模式**。浏览器直接按系统网络设置或手动指定的上游代理访问游戏。应用通过自己打开的雀魂页面接收对局事件，无需启动本地代理或安装根证书。使用独立的 Edge 配置目录 `browser_data_edge`，也可使用包内 Chromium 的 `browser_data`。首次更换浏览器时可能需要登录和重新下载网页资源。

**如果浏览器刚打开就退出**，请先关闭同一目录的其他程序实例。从 v0.7.1 起，软件在打开游戏页之前遇到浏览器启动失败，会按顺序尝试可用的浏览器，最后用独立的 `browser_data_recovery` 目录启动内置浏览器，不加载扩展，不删除原有数据。状态栏显示 `Edge`、`Chrome Test` 或 `Chrome Test*`，星号代表备用目录。日志中的 `Browser attempt`、`Browser failed`、`Browser ready` 记录本次选用的浏览器和启动情况。需要手动排查时，完全退出后把对应目录改名备份，再启动验证。正常工作的目录无需改动。

**MITM 服务端口** 在设置中可直接编辑，默认 10999，范围 1000–65535。保存后重启，旧代理模式将使用新端口。便携网页模式会保存端口号，但不会启动本地代理或占用该端口。

在 **设置 → 游戏下载** 修改选项，保存后重启程序。

| 选项 | 行为 |
| --- | --- |
| 便携网页模式 | 默认开启。关闭后进入旧代理模式，仅兼容已有受信任证书的配置。原 Windows 客户端代理功能仅在旧模式下可选。 |
| 优先使用 Edge | 优先使用系统 Edge。启用扩展且存在扩展清单，或 Edge 启动失败时，使用随软件提供的 Chrome for Testing。取消勾选即可固定使用内置浏览器。 |
| 静态资源直连、流式转发 | 仅适用于旧代理模式。指定的静态资源域名可跳过本地代理，配置的上游代理仍然保留。 |
| 记录慢请求和下载错误 | 在日志中搜索 `Slow download`、`HTTP error` 或 `Network failure`，慢请求阈值为 2 秒。 |

两个浏览器均请求 2 GB 磁盘缓存和 512 MB 媒体缓存，实际用量由浏览器决定。请勿分享个人目录，设置、日志和浏览器数据可能包含敏感信息。

## 维护便携版

在本仓库的 `main` 分支将 `version` 提升到新的 `x.y.z` 版本并提交，即可触发 [Windows portable release](https://github.com/NiuYihan1999/MahjongCopilot/actions/workflows/windows-release.yml)。也可在 Actions 中手动运行。工作流会执行单元测试、Windows 更新重启测试、EXE 启动自检和 ZIP 校验，通过后发布 `vX.Y.Z`。本分支只从自己的正式发布页更新，原作者的新版本不会自动合并或发布。旧版设置中的 `update_url` 不再生效。

在 Windows 端自行打包时，用 Python 3.11 x64 虚拟环境安装依赖，运行 `python scripts/build_portable.py`，在 `dist` 取得 ZIP、SHA-256 校验文件和 `MahjongCopilot-windows-x64.manifest.json`。清单记录各文件的路径、大小、SHA-256、ZIP 数据偏移、压缩长度和压缩方法，并绑定完整包的版本、长度和摘要。不要在生成清单后重新压缩 ZIP。发布后工作流会用上一版的副本实测增量下载，并再次比对更新结果。单元测试可用 `python -m unittest discover -s tests -v` 运行，不需要登录雀魂。

旧代理模式的下载优化参考了 [MahjongCopilot-Edge](https://github.com/atlantisgq/MahjongCopilot-Edge) 和 [MahjongCopilotPlus](https://github.com/btlstar/MahjongCopilotPlus)。

---

加入QQ群：1031865144
<br>
Click to <a href="https://discord.gg/7hcZYTFw5r" target="_blank">Join Discord</a>

Mahjong AI Assistant for Majsoul, based on mjai (Mortal model) bot impelementaion. When you are in a Majsoul game, AI will give you step-by-step guidance. Now supports Majsoul 3-person and 4-person game modes.

原版下载与帮助 / Upstream downloads and help
<a href="https://mjcopilot.com/help" target="_blank">帮助信息 Help Info </a> | <a href="https://mjcopilot.com" target="_blank">https://mjcopilot.com</a>

---

![](assets/shot3_lower.png)

特性：

- 对局每一步 AI 指导，可在游戏中覆盖显示
- 自动打牌，自动加入游戏
- 多语言支持
- 支持本地 Mortal 模型和在线模型，支持三麻和四麻

Features:

- Step-by-step AI guidance for the game, with optional in-game overlay.
- Auto play & auto joining next game
- Multi-language support
- Supports Mortal local models and online models, 3p and 4p mahjong modes.

<a id="instructions"></a>

## 使用方法 / Instructions

### 开发

1. 克隆 repo
2. 安装 Python 虚拟环境。Python 版本推荐 3.11.
3. 安装 requirements.txt 中的依赖。
4. 安装 Playwright + Chromium
5. 主程序入口: main.py

### To Develope

1. Clone the repo
2. Install Python virtual environment. Python version 3.11 recommended.
3. Install dependencies from requirements.txt
4. Install Playwright + Chromium
5. Main entry: main.py

### Windows 源码启动步骤 / Windows development

使用 Python 3.11 x64 和命令提示符。已下载本仓库 ZIP 的用户，解压后在 `main.py` 所在文件夹打开命令提示符，从第三行开始运行。

```batch
git clone https://github.com/NiuYihan1999/MahjongCopilot.git
cd MahjongCopilot
py -3.11 -m venv venv
CALL venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python -m playwright install chromium
python main.py
```

后续启动可在同一目录运行 `venv\Scripts\python.exe main.py`。要使用原版的模型和配置，可在退出程序后将自己的 `models` 和 `settings.json` 复制到这个独立目录，保留原目录以便回退。

### 配置模型
本程序支持几种模型来源。其中，本地模型（Local）是基于 Akagi 兼容的 Mortal 模型。要获取 Akagi 的模型，请参见 <a href="https://github.com/shinkuan/Akagi" target="_blank"> Akagi Github </a> 的说明。
### Model Configuration
This program supports different types of AI models. The 'Local' Model type uses Mortal models compatible with Akagi. To acquire Akagi's models, please refer to <a href="https://github.com/shinkuan/Akagi" target="_blank"> Akagi Github </a>.


## 截图 / Screenshots

界面 / GUI

![](assets/shot1.png)
![](assets/settings.png)

游戏中覆盖显示 (HUD）/ In-game Overlay (HUD)

![](assets/shot2.png)

![](assets/shot3.png)

## 设计 / Design

![](assets/design_struct.png)

  
目录说明 Description for folders：
* gui: tkinter GUI 相关类 / tkinter GUI related classes
* game: 雀魂游戏相关类 / classes related to Majsoul game
* bot: AI 模型和机器人实现 / implementations for AI models and bots 
* common: 共同使用的支持代码 commonly used supporting code
* libriichi & libriichi3p: 编译完成的 libriichi 库文件 / For compiled libriichi libraries

## 鸣谢 / Credit

- 基于 Mortal 模型和 MJAI 协议
  Based on Mortal Model an MJAI protocol
  
  Mortal: https://github.com/Equim-chan/Mortal
- 设计和功能实现基于 Akagi
  Design and implementation based on Akagi
  
  Akagi: https://github.com/shinkuan/Akagi
- 参考 Reference
  Mahjong Soul API: https://github.com/MahjongRepository/mahjong_soul_api
- MJAI协议参考 / MJAI Protocol Reference
  
  MJAI: https://mjai.app

## 许可 / License
本项目使用 GNU GPL v3 许可协议。  
协议全文请见 [LICENSE](LICENSE)
