# 给打开这个仓库的 AI 助手

**你的任务：把 AIDraw 在这台电脑上装到能出第一张图，然后把成品路径交给用户。**
用户把这个地址发给你，通常只配一句「帮我装好」——那就是这个任务。

## 第 0 步：先把文件拿到手（按顺序试，别死等一条）

1. `git clone https://github.com/lufei66dang/aidraw-public.git`（最完整。整个仓库约 31 MB，网络慢时可能卡住——卡住不等于失败，重试或换第 2 条）
2. 仓库页面上方 `Code → Download ZIP`，或直接下 `https://github.com/lufei66dang/aidraw-public/archive/refs/tags/v1.1.1.zip`
3. 只缺某几个小文件（文档 / 脚本 / json）时，走 API 最稳：
   `https://api.github.com/repos/lufei66dang/aidraw-public/contents/<仓库内路径>?ref=v1.1.1` 返回 base64，解码落盘即可。
   **别指望 `raw.githubusercontent.com`**（国内经常解析到不通的 IP，实测连不上）。
4. `AIDraw.exe` 是 32 MB 的单文件，任何通道断了都要重下并核对：
   md5 `bfc5da9da4ac5222454c1f5dde90668b`（cmd：`certutil -hashfile AIDraw.exe MD5`）
5. 你已经在本地目录里操作（用户把仓库拷过来了）→ 跳过本步。

## 先做判断，别重复装

```bash
curl --noproxy '*' -m 5 http://127.0.0.1:8188/system_stats   # 有 JSON = ComfyUI 已在跑，跳到第 3 步
```

1. **ComfyUI 在不在、跑没跑** → 没装就跑 `AIDraw_03_AI部署包\install_comfyui.ps1`（脚本会自动找已有目录，不会重装）。
2. **底模在不在** → `<ComfyUI>\models\checkpoints\Illustrious-XL-v2.0.safetensors`，
   sha256 应为 `c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331`。
   下载直链在 `AIDraw_01_程序本体\LoRA与模型_下载清单.md` 第 1 节（走 hf-mirror 即可，不需要翻墙）。
3. **放程序** → 把 `AIDraw_01_程序本体\` 整个复制到 `D:\AIDraw\` 这类**无中文无空格**目录（不要原地改仓库里的文件，不要往 `C:\Program Files` 里放）。
4. **认 ComfyUI 目录** → 双击 `AIDraw.exe` 后看首屏灰字。认不出就在程序目录建 `settings.json`：
   `{"comfy_dir": "D:\ComfyUI", "server": "http://127.0.0.1:8188"}`，或设环境变量 `AIDRAW_COMFY_DIR`。
5. **出第一张图** → 预设组选「标准美」，点 `生成`；`出图\` 出现 `图_<种子>.png` 即完成。
   把这张图的完整路径给用户看一眼，比说「装好了」有用。

完整分阶段流程（含每一阶段的验收口径）在 **`AIDraw_03_AI部署包\AGENTS-DEPLOY.md`**，拿不准就按它走。
每完成一个阶段跑一次体检：`cd AIDraw_03_AI部署包 && python -X utf8 doctor.py --app-dir "..\AIDraw_01_程序本体"`。

## 硬规则

- 只允许访问 `127.0.0.1`。这软件不需要联网、不需要账号、不需要任何 API Key。
- **下载 6.5 GB 底模之前先问用户一句**（占盘、耗时），他同意再下；下完必须核对 sha256。
- 除底模和《下载清单》第 2 节那两条 LoRA 外，**不要自己去搜、去下任何模型**——清单以外的东西来源没核实过。
- 不要动用户其它目录，不要覆盖同名文件（`copy` 前先看目标在不在），删除类操作一律先问。
- 报错时把 `doctor.py` 的 `[FAIL]` 行原文给用户，别只说「环境有问题」。

## 常见卡住

| 现象 | 真实原因 | 处置 |
| --- | --- | --- |
| 双击 exe 没反应 / 报 ` tkinterdnd2 ` | 打包时漏了拖拽依赖，或杀软拦了 | 用 `启动程序.bat` 走源码路径先跑起来，再重跑 `打包EXE.bat` |
| 生成按钮点了没动静，提示 ComfyUI 连不上 | ComfyUI 没起，或端口不是 8188 | `curl http://127.0.0.1:8188/system_stats` 复现，再按 AGENTS-DEPLOY 阶段 2 |
| 出图报「以下 LoRA 文件不存在」 | 档案里登记了、`models\loras` 里没有那个文件 | 要么按清单下载并**改名成档案里的文件名**，要么在界面叠加清单里取消勾选 |
| doctor 打出的条数比 268/4/13/4 少 | `data\` 没拷全或拷成了空模板 | 重新复制 `data\` 整个目录，再跑一次 doctor |
| 中文路径 / 带空格路径下命令报错 | PowerShell 对中文目录名和空格敏感 | 命令里路径一律加引号，或把程序挪到纯英文路径 |
