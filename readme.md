# 麻将 Copilot / Mahjong Copilot

麻将 AI 助手，基于 mjai (Mortal模型) 实现的机器人。会对游戏对局的每一步进行指导。现支持雀魂三人、四人麻将。

## 雀魂网页资源下载优化

本分支基于 [latorc/MahjongCopilot](https://github.com/latorc/MahjongCopilot) v0.6.0。改动针对打开雀魂时加载的网页、贴图和游戏资源包。帮助窗口里的程序更新仍使用原版下载器。要使用这些改动，请运行本仓库的源码，见下方[启动步骤](#instructions)。原版 exe 不会自动获得这些改动。

在 **设置 → 游戏下载** 中勾选或取消选项，点击 **保存**，完全退出并重启程序。四项默认开启。

| 选项 | 行为 |
| --- | --- |
| 优先使用 Edge | Windows 优先启动系统 Edge。启用浏览器插件、Edge 启动失败或使用其他系统时，使用 Playwright Chromium。 |
| 静态资源直连 | 上游代理留空时，[列表中的雀魂资源域名](common/utils.py) 直接连接。配置 HTTP 上游代理时保留该线路，对这些域名的 HTTPS 流量只转发、不解密。对局网关仍使用原有代理。 |
| 流式转发下载内容 | 经过本地代理的普通 HTTP 响应边收边发，保留原有 WebSocket 连接处理。 |
| 记录慢请求和下载错误 | 在「打开日志文件」中搜索 `Slow download`、`HTTP error` 或 `Network failure`。新诊断仅记录主机名、状态码、首字节和总耗时。慢请求阈值为 2 秒。 |

Edge 使用独立的 `browser_data_edge`，Chromium 继续使用原来的 `browser_data`。首次切换可能需要重新登录和下载资源。两个浏览器均请求 2 GB 磁盘缓存和 512 MB 媒体缓存，实际用量由浏览器决定。保留 HTTPS 证书校验，请勿将个人浏览器目录、设置文件、日志或证书私钥提交到仓库。

若要比较速度，可在同一浏览器下只切换「静态资源直连」，对比未缓存的同一资源。日志中的 `direct_assets=True` 表示已启用指定域名直连。仅关闭「优先使用 Edge」即可回到原 Chromium 配置目录。沿用原版「自动代理雀魂 Windows 客户端」的 SOCKS5 模式时，原有上游代理设置仍不生效。

实现参考了 [MahjongCopilot-Edge](https://github.com/atlantisgq/MahjongCopilot-Edge) 的域名分流和 [MahjongCopilotPlus](https://github.com/btlstar/MahjongCopilotPlus) 的流式转发方案。安装依赖后可运行 `python -m unittest discover -s tests -v` 做本地测试，无需登录雀魂。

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

### Windows 启动步骤 / Windows quick start

使用 Python 3.11 x64 和命令提示符。已下载本仓库 ZIP 的用户，解压后在 `main.py` 所在文件夹打开命令提示符，从第三行开始运行。

```batch
git clone https://github.com/NiuYihan1999/MahjongCopilot.git
cd MahjongCopilot
py -3.11 -m venv venv
CALL venv\Scripts\activate.bat
python -m pip install -r requirements.txt "numpy<2"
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
