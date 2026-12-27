# AIDraw · 本地 AI 绘图工作台（开源版 v1.1.1）

Windows 上的 ComfyUI 出图客户端：**提示词、预设、LoRA、出图全流程都在你自己电脑上跑，不联网、不上传任何东西**。
唯一访问的地址是本机 `127.0.0.1:8188`（你自己的 ComfyUI）。

这是**开源发布**：完整源码 + 打包好的 exe + 268 条预设提示词库 + 给 AI 助手读的装机手册，使用和修改都不设门槛（见文末「许可」）。
**仓库里没有任何模型权重**（`.safetensors` 命中 0 个，整个仓库约 31 MB 全是程序与文本）——软件归软件，模型归模型。

```bash
git clone --branch v1.1.1 https://github.com/lufei66dang/aidraw-public.git
```

## 你该走哪条路

**A. 电脑上有 AI 助手（Qoder / WorkBuddy / Claude Code / Cursor 都算）—— 推荐，最省事**
把这个仓库地址丢给它，说一句：**「按仓库里的说明帮我装好并出一张图」**。
它会自己读 [`AGENTS.md`](AGENTS.md) 和 `AIDraw_03_AI部署包\AGENTS-DEPLOY.md`，把 ComfyUI、底模、程序一步步配好。

**B. 自己动手**
1. 先装好 ComfyUI（没有的话照 [`AIDraw_03_AI部署包\快速上手.md`](AIDraw_03_AI部署包/快速上手.md) 第一节，两条命令）。
2. 下载底模 `Illustrious-XL-v2.0.safetensors`（6.46 GiB，直链和校验值在 `AIDraw_01_程序本体\LoRA与模型_下载清单.md` 第 1 节）。
3. 把 `AIDraw_01_程序本体\` 整个文件夹放到一个**不含中文和空格**的路径（例：`D:\AIDraw\`），双击 `AIDraw.exe`。
4. 手册：[`AIDraw_01_程序本体\使用说明.md`](AIDraw_01_程序本体/使用说明.md)。

**只想下载不想用 git**：仓库页面上方 `Code → Download ZIP`，或直接开
`https://github.com/lufei66dang/aidraw-public/archive/refs/tags/v1.1.1.zip`（想跟最新版把 `tags/v1.1.1` 换成 `heads/main`）

## 仓库里有什么

| 路径 | 说明 |
| --- | --- |
| `AIDraw_01_程序本体\` | **成品本体**。双击 `AIDraw.exe` 就能用，不需要装 Python |
| ├ `app.py` | 同一份程序的源码（5284 行 / 308,793 字节，md5 `3cefcb0d9a15555d42ea690e1dd27f39`）——界面和逻辑都在这一里 |
| ├ `data\` | 出厂数据：268 条预设 / 13 组、4 个预设组配方、13 条风格 LoRA 档案、4 条角色 LoRA 档案 |
| ├ `LoRA与模型_下载清单.md` | 底模必下（带实测直链 + sha256）；LoRA 全部可选，附档案清单 |
| ├ `使用说明.md` | 用户手册：装机前置、首运顺序、五个页面、互斥规则、改数据格式、常见问题、隐私 |
| ├ `启动程序.bat` / `打包EXE.bat` | 有 exe 开 exe、没 exe 用 Python 跑源码；想自己重新打包用后者 |
| └ `brand\AIDraw.ico` | 程序图标 |
| `AIDraw_03_AI部署包\` | **给 AI 助手读的装机包**：分阶段 SOP `AGENTS-DEPLOY.md`、只读体检 `doctor.py`、下载脚本 `download_models.py`、`install_comfyui.ps1`、冒烟测试 workflow、`模型清单.json` |
| `AGENTS.md` | 给「打开这个仓库的 AI 助手」的执行入口（硬规则 + 卡住怎么办） |

## 装完怎么确认通了

1. ComfyUI 在跑：`curl --noproxy '*' http://127.0.0.1:8188/system_stats` 有 JSON 返回。
2. 双击 `AIDraw.exe`，首屏灰字出现 `本地 ComfyUI：<目录> · 图片只存在你自己电脑 · 版本 v1.1.1`。
3. 第 1 页 `预设组` 选「标准美」→ 点 `生成`。**一个 LoRA 都不挂也能出图**；`出图\` 里出现 `图_<种子>.png` 就算成功。
4. 可选自检（只读、不改任何东西）：`cd AIDraw_03_AI部署包 && python -X utf8 doctor.py --app-dir "..\AIDraw_01_程序本体"`，
   `[OK] 配置数据` 那行应打印 **presets 268 / character 4 / style 13 / groups 4**。

## 硬件与体积

| 项 | 值 |
| --- | --- |
| 系统 | Windows 10 / 11（macOS、Linux 未验证，别按跨平台预期装） |
| 显存 | 建议 ≥ 6 GB；8 GB 实测 768×1024 / steps 28 / cfg 6 / 挂 2 条 LoRA ≈ **18 秒一张**（RTX 4060 Ti） |
| 底模 | `Illustrious-XL-v2.0.safetensors` 6.46 GiB（必下，仓库里没有） |
| 程序 | `AIDraw.exe` 32,112,199 B，md5 `bfc5da9da4ac5222454c1f5dde90668b` |
| 依赖 | 只有 `Pillow` + `tkinterdnd2`（`requirements.txt`），Python 3.10+ |

## 三件要提前知道的事

- **仓库里没有模型和 LoRA 权重**（软件与模型分开发）。`data\*.json` 只是名单，把文件放进 `ComfyUI\models\loras` 才生效，详见下载清单。
- **角色档案是第三方 IP 的训练产物**（芙宁娜 / 甘雨 / 卡芙卡 / 初音未来），本仓库只登记名单、不分发权重，能不能下、许可条款由使用者自己核对。
- 程序**不需要账号、不联网**，装在你自己的目录里；删掉整个文件夹就是完全卸载（`出图\` 里是你自己的成品，删之前自己备份）。

## 许可

- **代码与部署包**（`app.py`、`AIDraw.exe`、`AIDraw_03_AI部署包\`）：**MIT**，全文见根目录 [`LICENSE`](LICENSE)。用、改、再发布都行，不需要署名以外的任何条件。
- **预设提示词库**（`data\` 下那 4 个 json）：同样按 MIT 放行，随便改随便搬。
- **模型不在此列**：底模 Illustrious-XL v2.0 是 CreativeML OpenRAIL-M，各条 LoRA 听各自作者的条款；本仓库不复制或分发任何权重。
- 想改界面或加预设：`app.py` 是单文件（Tkinter，无框架依赖），改完跑同目录 `打包EXE.bat` 就能重新出 exe。

有问题、有想法、报 bug：直接开 Issue → **https://github.com/lufei66dang/aidraw-public/issues**
附上「版本号 v1.1.1 + `doctor.py` 打印的 `[FAIL]` 行」定位最快。

