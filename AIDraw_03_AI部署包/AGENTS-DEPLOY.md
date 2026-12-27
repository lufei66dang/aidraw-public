# AIDraw 开源版 · AI 部署作业手册（AGENTS-DEPLOY.md）

> **读者是 AI 助手**（Claude / GPT / Qoder / 通义 / Cursor 等任意能执行命令的助手）。
> **任务**：把一台 Windows 机器从「什么都没装」推进到「AIDraw 出第一张图」，或在已有环境上只做「接通」。
> **性质**：这是可逐条执行的 SOP，不是宣传文案。每一阶段都有【目的】【命令】【成功判据】【失败处置】，判据不成立**不要跳到下一阶段**。
> 版本：1.0（2026-12-27）。人类用户请看同目录 `快速上手.md`。

---

## 0. AI 执行须知（先读完这一段再动手）

### 0.1 第一件事永远是跑自检

```powershell
# PowerShell（在本文件夹目录下执行）
python .\doctor.py
```
```cmd
:: cmd
cd /d "本文件夹路径"
python doctor.py
```

自检脚本是**只读**的：不写文件、不删文件、不下载、不改注册表、不启动进程。它可以安全重复运行。
拿到报告后再决定从哪个阶段开始。**不要跳过自检直接开始装东西**——十次里有八次「装不上」其实是「早就装好了但路径不对」。

判定入口：

| 自检结果 | 你应该做的 |
|---|---|
| `[OK] ComfyUI 安装目录` + `[OK] 底模 Illustrious` + 只有 `[致命] ComfyUI 服务未启动` | **跳过阶段 1~3**，直接做阶段 5（接通）→ 启动服务 → 阶段 6（冒烟） |
| 服务 `[OK]`、底模 `[OK]`、但 `[致命] 配置数据 data\*.json` | 只做阶段 4（摆放数据文件）→ 阶段 6 |
| 找不到 ComfyUI 目录 | 从阶段 1 顺序做到阶段 6 |
| 有 ComfyUI 目录但没有 `main.py` | 阶段 2（补齐源码），**不要删除目录里已有的东西** |
| 显卡读不到 / 显存 <6GB | 先按表 R-05 处理，再决定是否继续；CPU 出图一张十几分钟，要如实告诉用户 |

退出码约定：**0** 全通过 / **1** 有警告（可继续，但要把建议念给用户）/ **2** 有致命项（必须先修）。
需要机器可读时用 `python .\doctor.py --json`（stdout 是纯 JSON，可直接 `json.load`）。

### 0.2 每一步都要留下「客观证据」再往下走

不许用「应该没问题了」收尾。每阶段结束时，用下面三类硬证据之一确认：

1. **HTTP 状态**：`curl.exe --noproxy "*" -o NUL -s -w "%{http_code}\n" http://127.0.0.1:8188/system_stats` → 必须是 `200`。
2. **文件体积**：`Get-Item` / `dir` 看到的字节数。底模 **6,938,040,674 字节**（≈6.94GB）才是完整；差一个数量级就是半截。
3. **进程存在**：`netstat -ano | findstr ":8188"` 有 `LISTENING` 行，且 `tasklist /FI "PID eq <pid>"` 是 python。

### 0.3 必须先征求用户同意的动作（一条都不能漏）

以下动作**先说明「要花多久 / 占多少空间 / 装到哪里」，得到用户明确同意后再执行**：

| 动作 | 量级 | 说明 |
|---|---|---|
| 下载底模 Illustrious XL v2.0 | **6.94 GB** | 慢网 30~120 分钟，必须提前问 |
| 下载 LoRA | 45~255 MB / 个 | 可选项，逐个问 |
| 安装 Python / Git / 显卡驱动 | 数十 MB~GB | 会改系统环境 |
| `pip install -r requirements.txt`（含 torch） | **约 5 GB 磁盘 + 数分钟** | 会往 ComfyUI 目录写 venv |
| `git clone ComfyUI` | 约 100~200 MB | |
| 改系统代理 / 防火墙例外 / 杀软白名单 | — | 属系统设置，必须用户点头 |
| 启动 ComfyUI 服务 | 占 ~7GB 显存 | 会让其它 GPU 程序变慢，先说明 |

`download_models.py` 默认**只打印计划**，必须 `--yes` 才真下载——这是刻意设计，不要绕过它自己写 `curl -O` 拉大文件。

### 0.4 明确禁止做的事（红线）

1. **不要重复下载**：先 `python download_models.py --list` 看本机状态，显示「已在位，体积一致」就跳过。
2. **不要覆盖 / 删除用户已有的 ComfyUI**：目录里已有 `main.py` 或已有模型时，改走「复用现有安装」路线。要动已有文件，只能**改名保留**（加 `.旧档` 后缀），不能删。
3. **不要擅自删除任何东西**：包括 `.part`、报错日志、看起来没用的模型文件。需要清理时列清单让用户决定。
4. **不要静默改系统设置**：代理、PATH、注册表、防火墙、 hosts，都要先说后做。
5. **不要为了「跑通」改程序源码或伪造配置**：接口不通是环境问题，按判定表处置。
6. **不要下载清单外的"随便一个底模"**：程序预设是按 Illustrious XL 调的，换底模=风格全跑偏。
7. **不要用 `curl http://127.0.0.1:8188` 的失败结论判断 ComfyUI 坏了**：先加 `--noproxy "*"` 排除代理误判（见 0.5）。
8. **不要让 AI 自己判断 sha256「差不多就行」**：哈希不一致就是不一致，见 R-07。

### 0.5 命令书写约定（照抄即可，别自己发明）

| 约定 | 原因 |
|---|---|
| PowerShell 里访问本机服务一律写 `curl.exe` | PowerShell 5.1 的 `curl` 是 `Invoke-WebRequest` 别名，参数不兼容，报错信息具有误导性 |
| 访问 `127.0.0.1` 一律加 `--noproxy "*"` | 机器若开了系统代理且例外里没有 `127.0.0.1`，请求会被代理拦下，表现成「ComfyUI 连不上」的假故障 |
| PowerShell 5.1 不支持 `&&` | 用 `;` 分隔；或换 PowerShell 7 / cmd |
| 含空格或中文的路径必须加引号 | `cd /d "D:\AIDraw\01_程序本体"`（把 `D:\AIDraw` 换成程序实际所在目录） |
| `.ps1` 执行被策略拦时 | 用 `powershell -NoProfile -ExecutionPolicy Bypass -File 脚本.ps1`，**不要**全局改执行策略 |
| 长命令写 cmd 时用 `chcp 65001` | 避免中文输出乱码 |
| 本手册里所有 `<尖括号>` 都要替换成真实值 | 直接粘贴执行会报错 |

---

## 1. 本部署包里有什么

| 文件 | 作用 | AI 该怎么用 |
|---|---|---|
| `doctor.py` | 环境自检（只读，标准库单文件） | 每做完一个阶段重跑一次，对比退出码和条目变化 |
| `install_comfyui.ps1` | 装 ComfyUI（镜像回退 + venv + pip） | 先 `-WhatIf` 干跑给用户看计划，同意后再真跑 |
| `download_models.py` | 下模型（断点续传 + sha256 + 换镜像） | 先 `--list`，再 `--only X` 看计划，用户同意后 `--yes` |
| `模型清单.json` | 上面的数据源（含官方直链、体积、sha256、落地目录） | 需要增删模型时改它，不要改脚本 |
| `冒烟测试_workflow.json` | 最小出图工作流 | 阶段 6 直接 POST 给 `/prompt` |
| `快速上手.md` | 给人看的一页 | 交付时贴给用户 |
| `自检输出_本机实测.txt` | 参考机上 doctor 的真实输出 | 对照用户的报告，判断哪些条目属正常差异 |
| `交付说明.md` | 开发侧的验收记录（**不是操作文档**） | 参考机实测数据与未验证清单可查，部署时不必照它做 |

**接口契约**（核对用，写程序的人与装环境的人都按这份）：

| 项 | 值 |
|---|---|
| 提交出图 | `POST http://127.0.0.1:8188/prompt`，body `{"prompt": <工作流图>}` |
| 轮询结果 | `GET /history/{prompt_id}` |
| 取图 | `GET /view?filename=...&subfolder=...&type=output` |
| 释放显存 | `POST /free`（可试，失败不影响主流程） |
| 存活探测 | `GET /system_stats`（200 即服务可用） |
| 程序自启方式 | `subprocess.Popen([<ComfyUI目录>\venv\Scripts\python.exe, "main.py", "--port", "8188"], cwd=<ComfyUI目录>)` |
| 配置优先级 | 环境变量 `AIDRAW_COMFY_DIR` / `AIDRAW_SERVER` > 程序目录 `settings.json` > 自动探测（`D:\ComfyUI`、`C:\ComfyUI`、`%USERPROFILE%\ComfyUI`、`%LOCALAPPDATA%\Programs\ComfyUI`、程序目录旁 `ComfyUI`，取第一个含 `main.py` 的）> 界面无提示不崩 |
| 数据文件 | 程序目录 `data\presets.json`、`character_loras.json`、`style_loras.json`、`preset_groups.json` |
| 出图落盘 | 程序目录 `出图\` |
| LoRA 删除 | 程序移到程序目录 `_lora归档\`，不硬删 |

---

## 2. 阶段 0 · 环境体检（必做）

**目的**：确定从哪个阶段开始，避免重复劳动。

```powershell
python .\doctor.py                      # 人读
python .\doctor.py --json               # 机读，便于你判断分支
python .\doctor.py --report 报告.txt     # 需要留档时（只允许写进本目录）
```
```cmd
python doctor.py
python doctor.py --skip-net            :: 离线/内网环境，跳过外网探测
```

**成功判据**：脚本能跑完并给出结论（哪怕全是红字也算成功，那是它在告诉你环境缺什么）。

**看这几项就够决策**：

| 自检条目 | 通过意味着 | 不通过意味着 |
|---|---|---|
| `ComfyUI 安装目录` | 阶段 2 可跳过 | 需要装 ComfyUI（阶段 2） |
| `ComfyUI 启动用 Python` | 有 venv，启动命令可直接抄 | 需要建 venv（阶段 2 后半） |
| `底模 Illustrious` | 阶段 3 可跳过 | 必须下模型（阶段 3，需用户同意） |
| `ComfyUI 服务 /system_stats` | 服务活着 | 见 R-01 / R-03，先启动服务 |
| `配置数据 data\*.json` | 数据就位 | 做阶段 4 |
| `显卡 / 显存` | 显存 ≥8GB 理想 | 6~8GB 要收着跑，<6GB 见 R-06 |
| `外网连通性` | 镜像可用 | 按 R-09 / R-11 换源 |

---

## 3. 阶段 1 · 装 Python（自检说缺才做）

**判据先给**：`python --version` 输出 `Python 3.10 ~ 3.13` 即可跳过本阶段。ComfyUI 的 `pyproject.toml` 写的是 `requires-python >= 3.10`。

```powershell
# 方式 A（推荐，Win10/11 自带 winget）——需要用户同意安装软件
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
# 装完必须重开 PowerShell，否则 PATH 不刷新
python --version
```
```cmd
:: cmd 同一套命令
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
python --version
```

**成功判据**（两条都要满足）：
1. `python --version` → `Python 3.12.x`；
2. `python -c "import tkinter, ssl, sqlite3; print('OK')"` → `OK`。
   `tkinter` 缺失 = 装的是无 GUI 的精简版（公司常见），重装卸勾选 *tcl/tk and IDLE*；`sqlite3` 缺失会让新版 ComfyUI 起不来。

**踩坑提示**：`where python` 若第一条指向 `...\WindowsApps\python.exe`，那是微软商店的占位启动器，一跑就弹商店。处置：设置 → 应用 → 应用执行别名，关掉 `python.exe`/`python3.exe` 别名，或始终用完整路径 `py -3.12`。

---

## 4. 阶段 2 · 装 ComfyUI

**先决检查（30 秒，能省掉整场事故）**：

```powershell
Test-Path "D:\ComfyUI\main.py"        # True = 已经装过，别重装
Get-ChildItem "D:\ComfyUI" -ErrorAction SilentlyContinue | Measure-Object | Select-Object Count
```
```cmd
if exist "D:\ComfyUI\main.py" (echo 已装好，勿重装) else (echo 目录空缺，可以装)
```

**首选：跑包内脚本**（它会自己处理目录已存在、GitHub 不通、pip 镜像不通这三种情况）：

```powershell
# 第一步：干跑，把计划打印给用户看（不写任何文件）
powershell -NoProfile -ExecutionPolicy Bypass -File .\install_comfyui.ps1 -WhatIf
# 第二步：用户同意后再真装（约 5~15 分钟，含 2~3GB torch）
powershell -NoProfile -ExecutionPolicy Bypass -File .\install_comfyui.ps1 -TargetDir "D:\ComfyUI"
```
```cmd
powershell -NoProfile -ExecutionPolicy Bypass -File install_comfyui.ps1 -WhatIf
```

脚本行为（已在本机实测）：目标目录已有 `main.py` → 立即停止且不改任何东西；目录存在但非空且无 `main.py` → 停止并把选择权交回用户；git 源不通 → 依次换 `gh-proxy.com`、`gitclone.com`；pip 镜像按 阿里 → 清华 → 官方 逐个探活。

**手动路线（脚本被策略拦死时）**：

```cmd
:: cmd，逐行执行
cd /d D:\
git clone --depth 1 https://github.com/Comfy-Org/ComfyUI.git ComfyUI
cd /d D:\ComfyUI
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -U pip -i https://mirrors.aliyun.com/pypi/simple/
venv\Scripts\python.exe -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu126
venv\Scripts\python.exe -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

```powershell
# PowerShell 版（注意用 ; 而不是 &&）
cd D:\ ; git clone --depth 1 https://github.com/Comfy-Org/ComfyUI.git ComfyUI
cd D:\ComfyUI ; py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -U pip -i https://mirrors.aliyun.com/pypi/simple/
.\venv\Scripts\python.exe -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu126
.\venv\Scripts\python.exe -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

> 仓库地址说明：`comfyanonymous/ComfyUI` 已 **301 重定向到 `Comfy-Org/ComfyUI`**（实测 api.github.com）。两个都能 clone，但脚本和文档统一用后者。

**成功判据（全部满足才算装好）**：

| 检查 | 命令 | 期望 |
|---|---|---|
| 源码到位 | `Test-Path D:\ComfyUI\main.py` 和 `Test-Path D:\ComfyUI\requirements.txt` | 都是 `True` |
| venv 可用 | `D:\ComfyUI\venv\Scripts\python.exe --version` | 打印 `Python 3.1x` |
| 依赖装齐 | `venv\Scripts\python.exe -c "import torch;print(torch.__version__, torch.cuda.is_available())"` | 版本 + `True`（`False` 见 R-05） |
| 版本号 | `Get-Content D:\ComfyUI\comfyui_version.py` | 有 `__version__ = "0.xx.0"` |

**启动服务**（这一步要让机器多占约 7GB 显存，先跟用户说）：

```powershell
cd D:\ComfyUI
.\venv\Scripts\python.exe main.py --port 8188 --listen 127.0.0.1
# 显存紧张（<8GB 或同时开着别的 GPU 程序）时：
.\venv\Scripts\python.exe main.py --port 8188 --listen 127.0.0.1 --lowvram
```
```cmd
cd /d D:\ComfyUI
venv\Scripts\python.exe main.py --port 8188 --listen 127.0.0.1
```

**服务起来的客观证据**（**新开一个终端窗口**执行，因为原窗口被占用）：

```powershell
curl.exe --noproxy "*" -o NUL -s -w "HTTP %{http_code}`n" http://127.0.0.1:8188/system_stats
netstat -ano | Select-String ":8188" | Select-String "LISTENING"
```
```cmd
curl --noproxy "*" -o NUL -s -w "HTTP %%{http_code}\n" http://127.0.0.1:8188/system_stats
netstat -ano | findstr ":8188" | findstr "LISTENING"
```

看到 `HTTP 200` + 一行 `LISTENING ... <PID>` 即成功。浏览器打开 `http://127.0.0.1:8188` 能看到节点编辑器也算。

---

## 5. 阶段 3 · 下载底模 Illustrious XL v2.0

**先查有没有**：

```powershell
Get-ChildItem "D:\ComfyUI\models\checkpoints" | Select-Object Name, Length
```
```cmd
dir "D:\ComfyUI\models\checkpoints"
```

已有 `Illustrious-XL-v2.0.safetensors` 且大小 **≈6,938,040,674 字节** → 跳过本阶段。
只有几 KB / 几 MB / 几 GB 但明显不等于该值 → 是半截文件，走 R-07。

**用包内下载器**（默认只打印计划）：

```powershell
python .\download_models.py --list                        # 看清单 + 本机现状
python .\download_models.py --only Illustrious-XL-v2.0            # 演练：只打印这一项的计划
# ↓ 用户同意下载 6.94GB 之后才执行这一行
python .\download_models.py --only Illustrious-XL-v2.0 --yes
```
```cmd
python download_models.py --list
python download_models.py --only Illustrious-XL-v2.0 --yes
```

脚本会：优先走 `hf-mirror.com`（实测国内可用），断点续传（`.part` + `Range`），下完算 sha256 与清单基准比对，**不一致就保留 `.part` 并换下一个镜像，绝不把坏文件改名成正式模型**。

**成功判据**：

1. 文件在 `D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors`；
2. 字节数 == `6938040674`；
3. `python .\download_models.py --only Illustrious-XL-v2.0 --check-only` 输出 `[一致]`。

基准值（已在本机实测复核）：

```
sha256 = c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331
size   = 6,938,040,674 bytes (6.94 GB)
官方源 = https://huggingface.co/OnomaAIResearch/Illustrious-XL-v2.0
```

**不想用脚本时的手动命令**（只在用户同意后执行）：

```powershell
curl.exe -L -o "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors.part" `
  "https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors"
# 校验通过后改名
Rename-Item "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors.part" "Illustrious-XL-v2.0.safetensors"
(Get-FileHash "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors" -Algorithm SHA256).Hash.ToLower()
```
```cmd
:: cmd 续传用 -C -
curl -L -C - -o "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors.part" "https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors"
certutil -hashfile "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors" SHA256
```

---

## 6. 阶段 4 · 摆放 LoRA 与导入预设数据

### 6.1 LoRA

开源版可选 LoRA 已在 `模型清单.json` 里（含官方直链、体积、sha256、落地目录、触发词）：

```powershell
python .\download_models.py --list
python .\download_models.py --only AddMicroDetails --yes    # 画质·细节增强（必选，228MB）
python .\download_models.py --only 748cm --yes              # 风格·动漫画风（必选，255MB）
python .\download_models.py --all --list                    # 看可选项（Stabilizer 等）
```

**关键坑（必须知道）**：程序里的角色/风格列表是**按文件名**引用 LoRA 的。镜像仓库的文件名可能与 `data\style_loras.json` 里的 `file` 不一致——`download_models.py` 会按清单里的 `落地文件名` 自动改名保存。若你手工下载了别的名字，要么改名成 data 里引用的名字，要么在程序里重新导入这条风格。**不要拿哈希不同的同名文件顶替**（会静默改变画风）。

判据：文件出现在 `D:\ComfyUI\models\loras\`，体积与清单一致，`--check-only` 报 `[一致]`。

### 6.2 预设数据（data\ 四个 json）

程序读 `程序目录\data\` 下的 `presets.json`（顶层 `presets` 数组）、`character_loras.json`（`loras`）、`style_loras.json`（`styles`）、`preset_groups.json`（`groups`）。发布包里已经带着这个 `data\` 目录，正常情况**整目录复制即可**，不需要你生成内容。

```powershell
# 只读校验四个文件能否解析、各有多少条（不写盘）
python -c "import json,glob,os; d=r'<程序目录>\data'; [print(f, len(json.load(open(os.path.join(d,f),encoding='utf-8')).get({'presets.json':'presets','character_loras.json':'loras','style_loras.json':'styles','preset_groups.json':'groups'}[f], []))) for f in ['presets.json','character_loras.json','style_loras.json','preset_groups.json']]"
```
```cmd
python -X utf8 doctor.py
```
> 偷懒办法：把 `data\` 放好后重跑 `doctor.py`，看 `[OK] 配置数据 data\*.json` 那行的条数。**这一版（v1.1.1）出厂数据的正确条数是：预设 268 / 角色 LoRA 4 / 风格 LoRA 13 / 预设组 4**（四个 json 的名字必须是 `presets.json` / `character_loras.json` / `style_loras.json` / `preset_groups.json`，少一个就是没拷全）。doctor 打出的条数比这少 → `data\` 没拷全；**四个文件全是 0 条 = 拷成了空模板，属于装错，不是正常状态**。

坏 json 的处置：先**复制**一份坏文件留档（不要移动、不要删），再用文本编辑器修 BOM/逗号问题；改完 `python -m json.load`… 正确说法是 `python -c "import json;json.load(open(r'<路径>',encoding='utf-8'))"` 无异常才算修好。

---

## 7. 阶段 5 · 接通 AIDraw

### 7.1 程序目录就位

发布形态：一个文件夹，内含 `app.py`（或打包好的 `AIDraw.exe`）、`data\`、`启动程序.bat`。出图落在同目录 `出图\`，删除的 LoRA 进 `_lora归档\`。

```powershell
Get-ChildItem "<程序目录>" | Select-Object Name, Length
```

### 7.2 让程序知道 ComfyUI 在哪（优先级从高到低，任选一种）

```powershell
# 1) 环境变量（当前窗口临时生效，最适合排查）
$env:AIDRAW_COMFY_DIR = "D:\ComfyUI"
$env:AIDRAW_SERVER    = "http://127.0.0.1:8188"
```
```cmd
:: 1') cmd 版
set "AIDRAW_COMFY_DIR=D:\ComfyUI"
set "AIDRAW_SERVER=http://127.0.0.1:8188"
```
```json
// 2) 程序目录 settings.json（持久，优先级仅次于环境变量）
{ "comfy_dir": "D:\\ComfyUI", "server": "http://127.0.0.1:8188" }
```
```powershell
# 3) 自动探测顺序（什么都不配时程序自己找，取第一个含 main.py 的）
#    D:\ComfyUI → C:\ComfyUI → %USERPROFILE%\ComfyUI → %LOCALAPPDATA%\Programs\ComfyUI → 程序目录旁 ComfyUI
```

**成功判据**：`python doctor.py` 里 `ComfyUI 安装目录` 的「来源」变成你指定的那一条，且服务条目 `[OK]`。

### 7.3 启动方式选择

- **推荐**：先手动把 ComfyUI 跑着（阶段 2 末尾的命令），再开 AIDraw——这样 ComfyUI 的报错能直接看见，别把日志吞掉。
- 程序自带的「启动 ComfyUI」按钮走的是 `subprocess.Popen([venv\Scripts\python.exe, "main.py", "--port", "8188"], cwd=<COMFY_DIR>)`，它**要求 `<COMFY_DIR>\venv\Scripts\python.exe` 存在**；用 `python_embeded` 整合包的机器要把路径配好，否则点了没反应（→ R-15）。
- 8GB 显存机型首次加载底模约 15 秒，这期间 `/system_stats` 可能已 200 但出图很慢，属正常。

---

## 8. 阶段 6 · 冒烟测试（出第一张图）

**前置**：`doctor.py` 里服务条目 `[OK]`；底模条目 `[OK]`。

**A. 走程序界面（用户视角，必做一次）**
1. 启动 `启动程序.bat` 或 `AIDraw.exe`；
2. 选任意预设（建议「动作·常规」或「场景·背景」里的干净项），分辨率 832×1216，步数 25；
3. 点出图 → 等待；
4. **判据**：程序目录 `出图\` 里出现新 PNG，文件体积 >300KB（几 KB 的是纯色/报错图）。

**B. 绕开界面直接打 API（AI 自查用，证明「问题不在程序」）**

```powershell
# 1) 服务活着
curl.exe --noproxy "*" -o NUL -s -w "HTTP %{http_code}`n" http://127.0.0.1:8188/system_stats
# 2) 底模被 ComfyUI 认到了（这一步能提前抓出「模型放错目录」）
curl.exe --noproxy "*" -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | Select-String "Illustrious"
# 3) 提交冒烟工作流（文件在本目录）
$body = Get-Content -Raw -Encoding UTF8 ".\冒烟测试_workflow.json"
$payload = @{ prompt = ($body | ConvertFrom-Json) } | ConvertTo-Json -Depth 20
$r = Invoke-RestMethod -Uri "http://127.0.0.1:8188/prompt" -Method Post -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -ContentType "application/json"
$pid2 = $r.prompt_id
"prompt_id = $pid2"
```
```cmd
:: cmd 下用 curl 发文件（注意 workflow.json 要能被 curl 读取）
curl --noproxy "*" -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | findstr Illustrious
```

```powershell
# 4) 轮询结果（最多等 120 秒；8GB 显存单张 1024 级约 20~40 秒）
for ($i=0; $i -lt 24; $i++) {
  Start-Sleep -Seconds 5
  $h = Invoke-RestMethod "http://127.0.0.1:8188/history/$pid2" -ErrorAction SilentlyContinue
  if ($h.$pid2) { $h.$pid2.outputs.PSObject.Properties | ForEach-Object { $_.Value.images | ForEach-Object { "出图: $($_.filename) ($($_.subfolder) type=$($_.type))" } }; break }
}
```

**成功判据（按强弱排序）**：
1. `POST /prompt` 返回里有 `prompt_id`（没有 → 报错体在 `node_errors`，看 §9 R-16）；
2. `/history/<id>` 在 120 秒内出现该 id，且 `outputs` 里有 `images[].filename`；
3. `GET /view?filename=<该文件名>&subfolder=<subfolder>&type=output` 返回 200 且体积 >300KB；
4. 界面路线：`出图\` 目录出现同一个文件。

**判据不成立的读法**：`/history` 一直空 → 队列没在跑（服务是别人占的端口，R-02）；有 `status: failed` → 看 `messages` 里的异常文字，OOM 走 R-06，节点找不到走 R-16。

---

## 9. 阶段 7 · 故障判定表（症状 → 原因 → 验证命令 → 处置）

> 验证命令默认在 PowerShell 里跑；PowerShell 里必须写 `curl.exe`，cmd 里写 `curl`。

| 编号 | 症状 | 可能原因 | 验证命令 | 处置 |
|---|---|---|---|---|
| **R-01** | 连不上 `127.0.0.1:8188`，报 *Connection refused / 无法连接* | ComfyUI 进程根本没启动（最常见，不是故障） | `netstat -ano \| findstr ":8188"`（**无输出**=没人监听） | 按阶段 2 末尾启动；启动窗口里若有红字，那句才是真因 |
| **R-02** | 端口有人监听但接口不通 / 打开 8188 是别的东西 | 另一个程序占了 8188（SD WebUI、另一个 ComfyUI、代理软件） | `netstat -ano \| findstr ":8188" \| findstr LISTENING` 取 PID → `tasklist /FI "PID eq <PID>"` | 让用户确认后关掉那个程序，或 ComfyUI 改 `--port 8189` 并同步 `AIDRAW_SERVER` |
| **R-03** | 浏览器能开 8188，命令行/程序连不上；或「刚装完好使现在不好使」 | 系统代理劫持了 localhost（代理例外没写 127.0.0.1） | `curl.exe --noproxy "*" -s -o NUL -w "%{http_code}" http://127.0.0.1:8188/system_stats` 与不带 `--noproxy` 对比；`python doctor.py` 的「代理设置」条目 | 加 `--noproxy "*"` 即通 → 在系统代理「例外」里加 `127.0.0.1;localhost`（属系统设置，先征同意）。程序侧无需改代码（它本来就直连） |
| **R-04** | 程序连的是 8188，但 ComfyUI 实际起在别的端口/别的机器 | `AIDRAW_SERVER` / `settings.json` 写错，或环境变量没生效 | `echo $env:AIDRAW_SERVER`（cmd：`echo %AIDRAW_SERVER%`）；`python doctor.py --server http://127.0.0.1:<真实端口>` | 三处对齐：真实启动端口 = `AIDRAW_SERVER` = 界面显示。改了环境变量要**重开**终端/程序 |
| **R-05** | `torch.cuda.is_available()` 返回 `False` / 找不到 nvidia-smi | 驱动没装好，或装的是 CPU 版 torch | `nvidia-smi`；`D:\ComfyUI\venv\Scripts\python.exe -c "import torch;print(torch.__version__, torch.cuda.is_available())"` | 版本号带 `+cpu` → 重装 GPU 版：`pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu126 --force-reinstall`（占空间，先同意）。驱动问题让用户装官方驱动后重启 |
| **R-06** | 出图报 *CUDA out of memory* / *Allocation failed* | 显存不足（SDXL 底模 8GB 是刚好够用）；或别的程序占着显存（`nvidia-smi` 看已用） | `nvidia-smi --query-compute-apps=pid,used_memory --format=csv` | 1) 关掉浏览器硬件加速/其它生图程序；2) ComfyUI 加 `--lowvram`；3) 分辨率降到 832×1216 以内、batch=1；4) 出图前调 `POST /free`。别去改模型文件 |
| **R-07** | 底模在列表里但选了就崩 / *HeaderTooLarge* / *file not found* | 模型没下完（体积不对）、或名字与 `data` 引用不一致 | `Get-Item "D:\ComfyUI\models\checkpoints\Illustrious-XL-v2.0.safetensors" \| Select Length`（应为 6938040674）；`python download_models.py --only Illustrious-XL-v2.0 --check-only` | 体积不对 → `--only Illustrious-XL-v2.0 --yes` 续传重下（保留 `.part`，别手删）；哈希不对 → 把它改名 `.坏档` 保留（**不删**）再重下 |
| **R-08** | 模型下载中途断 / 特别慢 / 403 | 网络抖动、镜像限流、civitai 需登录 | `python download_models.py --list` 看镜像顺序；`curl.exe -I https://hf-mirror.com/...` 看是否 302 | 重跑同一条 `--yes` 命令即可**断点续传**（Range）；hf-mirror 慢就换 `--dest` 到别的盘或让用户开代理；civitai 403/401 → 登录后在账号设置生成 API Key，`--civitai-token <key>` |
| **R-09** | `git clone` 失败 / *Could not resolve host: github.com* | GitHub 直连不稳（实测时有时无）；`api.github.com` 反而通 | `curl.exe -sI https://github.com -o NUL -w "%{http_code}"`；`curl.exe -sI https://api.github.com -o NUL -w "%{http_code}"`；`git ls-remote --tags https://github.com/Comfy-Org/ComfyUI.git` | 走镜像：`git clone --depth 1 https://gh-proxy.com/https://github.com/Comfy-Org/ComfyUI.git D:\ComfyUI`（实测 gh-proxy 可用；gitclone.com 实测 502，装上就好，别写死）。或让用户浏览器下 zip 解压 |
| **R-10** | `python` 不是命令 / 版本太老 | 没装 Python，或 PATH 没配 | `python --version`；`py -0` 列出已装版本 | 走阶段 1；有 `py` 启动器就用 `py -3.12` 代替 `python`（不改 PATH 也能干活） |
| **R-11** | pip 装依赖超时 / *SSLError* / 找不到包 | 默认源慢或被中间设备干扰；镜像不通（实测清华在这台机器上不通） | `python doctor.py` 的「外网连通性」条目；`pip config list` | 换镜像：`-i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com`（阿里实测可用）。torch 单独走 `--index-url https://download.pytorch.org/whl/cu126`（实测可用） |
| **R-12** | 程序打不开 / 出图目录乱 / 路径报错 | 路径含中文或空格且命令没加引号；或整包放在只读介质/压缩软件临时目录里 | `Get-ChildItem "D:\AIDraw\01_程序本体" \| Select Name`（带引号能否列出；路径换成程序实际所在目录） | 命令一律加引号；把整个程序文件夹移到 `D:\AIDraw\` 这类**无中文无空格**路径再试（移动前先问用户）。别在 OneDrive 同步目录里跑，会被占用 |
| **R-13** | 启动报 *ModuleNotFoundError: tkinterdnd2* / 窗口打不开 | 源码形态运行时缺拖拽组件（打包形态通常已内置） | `python -c "import tkinterdnd2"` | 装一下：`python -m pip install tkinterdnd2 -i https://mirrors.aliyun.com/pypi/simple/`。它只影响拖拽导入，不装也能出图（程序里已做降级） |
| **R-14** | exe 双击没反应 / 下载被删 / 秒退 | 杀软（Defender、360）拦截 PyInstaller 产物；防火墙拦本机端口 | 看 `%TEMP%\` 有无解压报错；事件查看器 → 应用程序日志；`Get-MpThreatDetection` 需管理员 | **不要自己关杀软**。向用户说明后由用户把程序目录加入白名单；或改用源码形态 `python app.py` 验证是否为打包问题 |
| **R-15** | 点程序里「启动 ComfyUI」毫无反应 | 该功能靠 `<COMFY_DIR>\venv\Scripts\python.exe`，整合包用的是 `python_embeded\python.exe`，路径不存在 | `Test-Path "D:\ComfyUI\venv\Scripts\python.exe"`；`Test-Path "D:\ComfyUI\python_embeded\python.exe"` | 只有 `python_embeded` → 用批处理手动启动（阶段 2 的启动命令，换成该 python），别去改别人机器上的目录结构 |
| **R-16** | `POST /prompt` 返回 400 / 有 `node_errors` | 工作流里的节点名/输入名与本机 ComfyUI 版本不符（自定义节点缺失） | 看响应体 `node_errors`；`curl.exe --noproxy "*" -s http://127.0.0.1:8188/object_info` 确认节点是否存在 | 用本包 `冒烟测试_workflow.json`（只用官方内置节点）复现一次：能出图说明是预设/自定义节点问题，不能出图说明环境本身有问题 |

---

## 10. 完成定义（全部打勾才算装完）

```
[ ] python doctor.py 退出码 0（或仅剩用户确认可以忽略的警告）
[ ] curl.exe --noproxy "*" -o NUL -s -w "%{http_code}" http://127.0.0.1:8188/system_stats  → 200
[ ] /object_info/CheckpointLoaderSimple 里能看到 Illustrious-XL-v2.0.safetensors
[ ] 底模 sha256 == c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331（或用户自愿用其它底模并知悉风格差异）
[ ] data\ 四个 json 可解析，条数 = **预设 268 / 角色 4 / 风格 13 / 预设组 4**（全 0 条说明拷成了空模板，要重拷）
[ ] 用界面出过 1 张图，程序目录 出图\ 里有 >300KB 的 PNG
[ ] 用户知道：怎么再启动（哪个窗口/哪个脚本）、日志在哪、显存不够时加 --lowvram
[ ] 交付前把本次真实执行过的命令与输出贴在对话里（不要只说"已完成"）
```

---

## 11. 附录 A · 参考机基线（2026-12-27 实测，用于对比"正常长什么样"）

| 项 | 值 |
|---|---|
| 系统 | Windows 10 10.0.19045 |
| GPU | RTX 4060 Ti，`nvidia-smi` 读数 8188 MiB，驱动 617.14 |
| ComfyUI | `D:\ComfyUI`，`comfyui_version.py` = **0.44.0**，venv Python 3.13.1，torch **2.14.1+cu126** |
| 底模 | `Illustrious-XL-v2.0.safetensors` 6,938,040,674 B（sha256 与 HF 官方 LFS oid 一致） |
| LoRA | `D:\ComfyUI\models\loras` 共 43 个权重文件，合计约 6.4GB |
| 数据 | 本机为开发者自用库（条数不作发布参考）；发布包的数据量见《发布说明》 |
| ComfyUI 上游 | 最新 release **v0.50.0**（2026-12-23） |
| 服务未启动时 | `curl --noproxy "*" http://127.0.0.1:8188/system_stats` → exit 7 拒绝连接，`netstat` 无 8188 监听（doctor.py 据此判定「没启动」而不是「网络坏了」，2 秒内出结论） |

## 12. 附录 B · 网络实测（同一台机器，2026-12-27）

| 站点 | 实测 | 部署时怎么用 |
|---|---|---|
| `hf-mirror.com` | ✅ 可用 | **模型下载首选** |
| `huggingface.co` | ❌ 连不上 | 有代理时才作为候选 |
| `github.com` | ⚠ 时通时不通 | clone 失败立刻换镜像，别反复重试 |
| `api.github.com` | ✅ 可用 | 查版本/tag、release 用它 |
| `gh-proxy.com` | ✅ 可用 | clone 首选镜像 |
| `gitclone.com` | ❌ 502 | 备用，别指望 |
| `civitai.com` | ❌ 连不上（API 也是） | 需要代理 + 账号 token |
| `mirrors.aliyun.com`（pip） | ✅ 可用 | **pip 首选** |
| `pypi.tuna.tsinghua.edu.cn` | ❌ 连不上 | 与常见建议相反，这台机器实测不通，先探测再用 |
| `mirrors.ustc.edu.cn` | ❌ 403 | 同上 |
| `download.pytorch.org` | ✅ 可用 | torch CUDA 轮子直接用官方源 |

**代理事实（重要）**：需求里说「本机系统代理已开启，对 localhost 没有 bypass」。本机实测是 `ProxyEnable=0`、无 `ProxyServer`，只有会话级 `NO_PROXY` 变量；也就是说**当前这台机器没有开系统代理**。
所以：**不要照着文档假定用户开了代理，也不要假定没开**——跑 `doctor.py`，看「代理设置」那条报告的实际值；`--noproxy "*"` 这条习惯无论如何都要保留（它不会有副作用）。

## 13. 附录 C · 本手册里没验证的部分（诚实清单）

- `install_comfyui.ps1` 的**真实安装过程**（clone / venv / pip）没有在参考机上跑过——参考机已装好 ComfyUI，按任务要求不能覆盖。已验证的是：脚本能被 PowerShell 完整解析（0 语法错误）、`-WhatIf` 干跑逐条打印计划且确实不落盘、目标目录已有 `main.py` 时按预期停止。
- `download_models.py` 的**真实下载与断点续传**未跑（不能占用户带宽/磁盘）。已验证：`--list`、`--only X` 只打印计划、路径推导、状态判定、参数解析。
- 阶段 6 的 `POST /prompt` 全流程未在参考机上执行（ComfyUI 当时没启动）。工作流的节点名/输入名已用本机 ComfyUI 的节点表校验（见 `交付说明.md`）。
- 非 NVIDIA 显卡（AMD/纯 CPU/Intel Arc）、Windows 11、以及「整合包 `python_embeded` 形态」的实际表现属于推断+官方文档，未在本机验证。
- R-14（杀软拦截）没有真实样本，只是标准处置流程。
