<#
.SYNOPSIS
    AIDraw（本地生图）发售版 —— ComfyUI 一键安装脚本（Windows PowerShell 5.1+）

.DESCRIPTION
    做的事：探测/校验目标目录 → git clone ComfyUI（GitHub 不通自动换镜像）→ 建 venv
    → 探测可用 pip 镜像 → 装 torch(CUDA) 与 requirements → 打印启动方法。

    安全约定（给 AI 看的）：
      1. 目标目录已存在且含 main.py 时【立即停止】，绝不覆盖、绝不删除用户已有 ComfyUI。
      2. 支持 -WhatIf 干跑：所有写盘动作都过 ShouldProcess，干跑只打印计划。
      3. 脚本只在目标目录内写入（含日志），不碰系统目录、不改系统 PATH、不改注册表。
      4. 不会自动启动 ComfyUI，不会自动下载模型（模型用 download_models.py，需 --yes）。

.PARAMETER TargetDir
    ComfyUI 安装位置，默认 D:\ComfyUI。不存在才创建。

.PARAMETER Port
    只影响最后打印的启动命令，默认 8188。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_comfyui.ps1 -WhatIf
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_comfyui.ps1 -TargetDir "D:\ComfyUI"
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install_comfyui.ps1 -SkipClone   # 已 clone 只补依赖
#>
#Requires -Version 5.1
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$TargetDir = 'D:\ComfyUI',
    [int]$Port = 8188,
    [string]$PythonExe = '',
    [string[]]$GitSources = @(
        'https://github.com/Comfy-Org/ComfyUI.git',
        'https://gh-proxy.com/https://github.com/Comfy-Org/ComfyUI.git',
        'https://gitclone.com/github.com/Comfy-Org/ComfyUI.git'
    ),
    [string[]]$PipIndices = @(
        'https://mirrors.aliyun.com/pypi/simple/',
        'https://pypi.tuna.tsinghua.edu.cn/simple/',
        'https://pypi.org/simple/'
    ),
    [string]$TorchCudaIndex = 'https://download.pytorch.org/whl/cu126',
    [switch]$SkipClone,
    [switch]$SkipTorch,
    [switch]$TakeOver
)

$ErrorActionPreference = 'Stop'
$PSC = $PSCmdlet

# 让中文在 UTF-8 环境（AI 代跑、重定向到文件）里不乱码；受限语言模式下静默跳过
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

function Say([string]$m) { Write-Host $m }
function Tip([string]$m) { Write-Host "  · $m" -ForegroundColor DarkGray }
function Good([string]$m) { Write-Host "  [OK] $m" -ForegroundColor Green }
function Bad([string]$m) { Write-Host "  [!] $m" -ForegroundColor Yellow }

function Invoke-Step {
    param([string]$Desc, [scriptblock]$Action)
    if ($PSC.ShouldProcess($TargetDir, $Desc)) {
        Write-Host ">> $Desc" -ForegroundColor Cyan
        & $Action
    }
    else {
        Write-Host "[WhatIf] $Desc" -ForegroundColor Magenta
    }
}

Say "=============================================================================="
Say " AIDraw 发售版 · ComfyUI 安装脚本   $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Say " 目标目录：$TargetDir    端口：$Port    干跑(-WhatIf)：$([bool]$WhatIfPreference)"
Say "=============================================================================="

# ---------------------------------------------------------------- 0. 前置检查
Say "`n[0] 环境前置检查"

$psMode = $ExecutionContext.SessionState.LanguageMode
Tip "PowerShell 语言模式：$psMode（受限模式 ConstrainedLanguage 下本脚本仍可运行）"
if ($psMode -ne 'FullLanguage') { Bad "当前是受限语言模式，若报错请改用 cmd 手动执行 AGENTS-DEPLOY.md 阶段 2 的命令" }

$nvsmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
$hasGpu = $false
if ($nvsmi) {
    try {
        $gpuLine = (& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>$null | Select-Object -First 1)
        if ($gpuLine) { Good "NVIDIA 显卡：$gpuLine"; $hasGpu = $true }
    } catch { Bad "nvidia-smi 执行失败：$($_.Exception.Message)" }
}
if (-not $hasGpu) {
    Bad "没读到 NVIDIA 显卡信息。ComfyUI 仍会装上，但 SDXL 级底模在 CPU 上极慢（一张十几分钟）。"
    Tip "确认要装再继续（Ctrl+C 可中止），或按 AGENTS-DEPLOY.md 阶段 7 表 R-05 处理驱动。"
}

# 目标目录状态判定（红线：绝不覆盖已有安装）
Say "`n[1] 目标目录状态"
$exists = Test-Path -LiteralPath $TargetDir
$hasMain = $exists -and (Test-Path -LiteralPath (Join-Path $TargetDir 'main.py'))
if ($hasMain) {
    Say "  已存在 main.py —— 这台机器已经装过 ComfyUI。"
    if (-not $TakeOver) {
        Bad "脚本停止，不做任何修改。"
        Tip "接下来请直接做：阶段 3 下模型 / 阶段 5 接通 AIDraw / 阶段 6 冒烟测试。"
        Tip "确认要重装依赖（不删文件）可加 -TakeOver；换位置请传一个不存在的 -TargetDir。"
        return
    }
    Bad "-TakeOver：跳过 clone，只重建 venv 与依赖（不会删除模型文件）"
    $SkipClone = $true
}
elseif ($exists) {
    $children = @(Get-ChildItem -LiteralPath $TargetDir -Force -ErrorAction SilentlyContinue)
    if ($children.Count -gt 0) {
        Bad "目录 $TargetDir 已存在且有 $($children.Count) 个条目，但没有 main.py（不是完整的 ComfyUI）。"
        Bad "为保护数据，脚本停止。请换一个空目录（-TargetDir 'D:\ComfyUI2'），或用户自己确认这个目录内容后处理。"
        return
    }
    Good "目录存在且为空，直接使用"
}
else {
    Good "目录不存在，将创建"
}

# Python 探测（需要 3.10 ~ 3.13）
Say "`n[2] 可用的 Python"
function Test-Py([string]$exe, [string[]]$preArgs) {
    if (-not $exe) { return $null }
    try {
        $pre = @($preArgs | Where-Object { $_ })
        $v = if ($pre.Count) { & $exe @pre --version 2>&1 } else { & $exe --version 2>&1 }
        if ($v -match 'Python\s+(\d+)\.(\d+)') {
            $real = ''
            try {
                $real = if ($pre.Count) { & $exe @pre -c 'import sys;print(sys.executable)' 2>&1 } else { & $exe -c 'import sys;print(sys.executable)' 2>&1 }
                $real = [string]($real | Select-Object -First 1)
            } catch { }
            return @{ exe = $exe; pre = $pre; real = $real; major = [int]$Matches[1]; minor = [int]$Matches[2] }
        }
    } catch { }
    return $null
}
$py = $null
if ($PythonExe) { $py = Test-Py $PythonExe @() }
if (-not $py) {
    $cands = @()
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) { foreach ($f in @('-3.12', '-3.11', '-3.13', '-3.10', '-3')) { $cands += , @('py', $f) } }
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) { $cands += , @($pythonCmd.Source, $null) }
    foreach ($c in $cands) {
        $r = Test-Py $c[0] $(if ($c[1]) { @($c[1]) } else { @() })
        if ($r -and $r.major -eq 3 -and $r.minor -ge 10 -and $r.minor -le 13) { $py = $r; break }
    }
}
if ($py) {
    if ($py.real -and (Test-Path -LiteralPath $py.real)) { $PyCmd = $py.real; $PyPre = @() }
    else { $PyCmd = $py.exe; $PyPre = @($py.pre) }
    Good "使用 Python：$(if ($PyPre.Count) { "$PyCmd $($PyPre -join ' ')" } else { $PyCmd })（$($py.major).$($py.minor)）"
}
else {
    Bad "没找到 Python 3.10~3.13。请先按 AGENTS-DEPLOY.md 阶段 1 安装 Python（需要用户同意装软件），再重跑本脚本。"
    Tip "命令行安装方式：winget install -e --id Python.Python.3.12 （装完重开终端）"
    return
}

# git 探测
$git = Get-Command git -ErrorAction SilentlyContinue
if ($git) { Good "git：$(& git --version)" }
else { Bad "没找到 git。将尝试用『下载 zip 解压』代替；装 Git 的方式：winget install -e --id Git.Git（需用户同意）" }

# pip 镜像探测（只读 GET，一个小包的页面）
Say "`n[3] pip 镜像可用性"
$pipIndex = $null
foreach ($u in $PipIndices) {
    $probe = ($u.TrimEnd('/') + '/pip/')
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $probe -TimeoutSec 8 -UserAgent 'AIDraw-installer/1.0'
        if ($r.StatusCode -lt 400) { $pipIndex = $u; Good "可用：$u"; break }
    } catch { Tip "不可用：$u（$($_.Exception.Message.Split("`n")[0])）" }
}
if (-not $pipIndex) {
    Bad "所有 pip 镜像都不通。继续用默认源（可能很慢或失败）；请先让用户检查代理/网络。"
    $pipIndex = ''
}

# ---------------------------------------------------------------- 1. 建目录
Say "`n[4] 创建目录"
Invoke-Step "创建 ComfyUI 目录 $TargetDir" {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}

# ---------------------------------------------------------------- 2. 取源码
Say "`n[5] 获取 ComfyUI 源码"
if ($SkipClone) {
    Tip "跳过 clone（-SkipClone 或已存在完整安装）"
}
elseif ($git) {
    $cloned = $false
    foreach ($src in $GitSources) {
        if (-not $PSC.ShouldProcess($TargetDir, "git clone $src")) { Write-Host "[WhatIf] git clone $src" -ForegroundColor Magenta; $cloned = $true; break }
        Write-Host ">> git clone --depth 1 $src" -ForegroundColor Cyan
        & git clone --depth 1 $src $TargetDir 2>&1 | ForEach-Object { "   $_" }
        if (Test-Path -LiteralPath (Join-Path $TargetDir 'main.py')) { Good "clone 成功：$src"; $cloned = $true; break }
        Bad "该源失败，换下一个镜像"
    }
    if (-not $cloned) {
        Bad "所有 git 源都失败。手动办法（任选）："
        Tip "1) 浏览器下载 https://github.com/Comfy-Org/ComfyUI/archive/refs/heads/master.zip 解压到 $TargetDir"
        Tip "2) 走代理：git clone https://gh-proxy.com/https://github.com/Comfy-Org/ComfyUI.git $TargetDir"
        Tip "3) 用官方整合包（含 python_embeded）：见 AGENTS-DEPLOY.md 阶段 2 表 R-09"
        return
    }
}
else {
    $zipUrl = 'https://gh-proxy.com/https://github.com/Comfy-Org/ComfyUI/archive/refs/heads/master.zip'
    $zipPath = Join-Path $env:TEMP 'comfyui_src.zip'
    if ($PSC.ShouldProcess($TargetDir, "下载源码 zip 并解压（$zipUrl）")) {
        Write-Host ">> 下载 $zipUrl" -ForegroundColor Cyan
        Invoke-WebRequest -UseBasicParsing -Uri $zipUrl -OutFile $zipPath -TimeoutSec 600
        Expand-Archive -LiteralPath $zipPath -DestinationPath $env:TEMP -Force
        $inner = Get-ChildItem -Path (Join-Path $env:TEMP 'ComfyUI-master') -ErrorAction SilentlyContinue
        if (-not $inner) { Bad "解压后找不到 ComfyUI-master 目录"; return }
        Copy-Item -Path (Join-Path $env:TEMP 'ComfyUI-master\*') -Destination $TargetDir -Recurse -Force
        Good "已解压复制到 $TargetDir"
    }
    else { Write-Host "[WhatIf] 下载并解压源码 zip 到 $TargetDir" -ForegroundColor Magenta }
}

if (-not $WhatIfPreference -and -not (Test-Path -LiteralPath (Join-Path $TargetDir 'requirements.txt'))) {
    Bad "$TargetDir 里没有 requirements.txt，源码没到位。脚本停止（不删除任何东西）。"
    return
}

# ---------------------------------------------------------------- 3. venv
Say "`n[6] 创建虚拟环境 venv"
$venvPy = Join-Path $TargetDir 'venv\Scripts\python.exe'
if (Test-Path -LiteralPath $venvPy) {
    Good "venv 已存在，复用：$venvPy"
}
else {
    Invoke-Step "创建 venv（$TargetDir\venv）" {
        & $PyCmd @($PyPre + @('-m', 'venv', (Join-Path $TargetDir 'venv')))
    }
    if (-not $WhatIfPreference -and -not (Test-Path -LiteralPath $venvPy)) {
        Bad "venv 创建失败：$venvPy 不存在。请先看上面 venv 步骤的输出。"
        return
    }
}

# ---------------------------------------------------------------- 4. 依赖
Say "`n[7] 安装依赖"
Invoke-Step "升级 pip / setuptools / wheel" {
    $argsP = @('-m', 'pip', 'install', '-U', 'pip', 'setuptools', 'wheel')
    if ($pipIndex) { $argsP += @('-i', $pipIndex, '--trusted-host', ($pipIndex -replace '^https?://', '' -replace '/.*$', '')) }
    & $venvPy @argsP
}

if ($SkipTorch) {
    Tip "跳过 torch（-SkipTorch）"
}
elseif ($hasGpu) {
    Invoke-Step "安装 PyTorch CUDA 版（约 2~3GB，走 $TorchCudaIndex）" {
        & $venvPy -m pip install torch torchvision torchaudio --index-url $TorchCudaIndex
        if ($LASTEXITCODE -ne 0) { Bad "torch 安装失败；可改用 pip 镜像版：& '$venvPy' -m pip install torch torchvision torchaudio $(if ($pipIndex) { "-i $pipIndex" })" }
    }
}
else {
    Invoke-Step "安装 PyTorch（无 N 卡 → 默认源，CPU 版）" {
        $argsP = @('-m', 'pip', 'install', 'torch', 'torchvision', 'torchaudio')
        if ($pipIndex) { $argsP += @('-i', $pipIndex) }
        & $venvPy @argsP
    }
}

Invoke-Step "安装 ComfyUI requirements.txt" {
    Push-Location $TargetDir
    try {
        $argsP = @('-m', 'pip', 'install', '-r', 'requirements.txt')
        if ($pipIndex) {
            $host1 = ($pipIndex -replace '^https?://', '' -replace '/.*$', '')
            $argsP += @('-i', $pipIndex, '--trusted-host', $host1)
        }
        & $venvPy @argsP
    }
    finally { Pop-Location }
}

# ---------------------------------------------------------------- 5. 收尾
Say "`n[8] 完成与下一步"
$okAll = Test-Path -LiteralPath $venvPy
if ($okAll) { Good "venv 就绪：$venvPy" } else { Bad "venv 里没有 python.exe，检查上面 venv 步骤的报错" }

Say @"

启动 ComfyUI（PowerShell）：
  cd "$TargetDir"
  .\venv\Scripts\python.exe main.py --port $Port --listen 127.0.0.1

启动 ComfyUI（cmd）：
  cd /d "$TargetDir"
  venv\Scripts\python.exe main.py --port $Port --listen 127.0.0.1

验证服务（PowerShell 里 curl 是别名，请用 curl.exe，并绕开代理）：
  curl.exe --noproxy "*" http://127.0.0.1:$Port/system_stats

验证服务（cmd）：
  curl --noproxy "*" http://127.0.0.1:$Port/system_stats

显存不足（<=8GB 出图报 OOM）时加参数：
  .\venv\Scripts\python.exe main.py --port $Port --lowvram

接着做（顺序别乱）：
  1) python doctor.py                     ← 自检：底模/LoRA/程序目录是否就位
  2) python download_models.py --list     ← 看要下什么（只打印计划）
  3) python download_models.py --only Illustrious-XL-v2.0 --yes   ← 用户同意后才真下 6.94GB
  4) 按 AGENTS-DEPLOY.md 阶段 5 接通 AIDraw，阶段 6 冒烟出图
"@
