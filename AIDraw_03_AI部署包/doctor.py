#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doctor.py —— AIDraw（本地生图）部署环境自检脚本

设计红线（务必遵守）：
  1. 对系统【完全只读】：不创建目录、不写文件、不删除、不下载、不改注册表、不改环境
     变量、不启动/停止任何进程。唯一的写入口是用户显式给出的 `--report 路径`，
     且该路径必须落在本脚本所在目录（AI 部署包目录）之内，否则拒绝写入。
  2. 任何外网探测都有硬超时，服务没起时【立即】返回诊断，不干等。
  3. 访问本机 ComfyUI 一律绕过系统代理（等价于 curl 的 --noproxy '*'）。

用法：
  python doctor.py                 # 中文体检报告（默认）
  python doctor.py --json          # 机器可读 JSON（stdout 只有 JSON）
  python doctor.py --report 自检输出.txt      # 同时把报告写进本目录的文本文件
  python doctor.py --comfy-dir D:\\ComfyUI --server http://127.0.0.1:8188
  python doctor.py --skip-net      # 跳过外网连通性探测（离线时用）
  python doctor.py --verify-model  # 额外校验底模 sha256（读 6.9GB，约 30~90 秒）

退出码：0 = 全部通过；1 = 有警告（可以继续，但要看建议）；2 = 有致命项（必须先修）。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
IS_WIN = os.name == "nt"

DEFAULT_SERVER = "http://127.0.0.1:8188"
COMFY_DIR_CANDIDATES = [
    r"D:\ComfyUI",
    r"C:\ComfyUI",
    os.path.join(os.path.expanduser("~"), "ComfyUI"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "ComfyUI"),
    os.path.join(SCRIPT_DIR, "ComfyUI"),          # 程序目录旁
    os.path.join(os.path.dirname(SCRIPT_DIR), "ComfyUI"),
]
DATA_FILES = {
    "presets.json": "presets",
    "character_loras.json": "loras",
    "style_loras.json": "styles",
    "preset_groups.json": "groups",
}
BASE_MODEL_MIN_BYTES = 3_000_000_000     # Illustrious XL 底模正常 ~6.94GB，低于 3GB 视为半截
REQUIRED_PY = (3, 10)                     # ComfyUI pyproject: requires-python >= 3.10

OK, INFO, WARN, FAIL, SKIP = "OK", "INFO", "WARN", "FAIL", "SKIP"


# --------------------------------------------------------------------------- #
# 基础工具（全部只读）
# --------------------------------------------------------------------------- #
def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def run_cmd(cmd, timeout=8):
    """执行外部命令；返回 (returncode, stdout, stderr)。命令不存在/超时不抛异常。"""
    kw = {}
    if IS_WIN:
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, **kw)
        return p.returncode, _decode(p.stdout or b""), _decode(p.stderr or b"")
    except FileNotFoundError:
        return None, "", "命令不存在：" + str(cmd[0])
    except subprocess.TimeoutExpired:
        return None, "", "执行超时（%ss）" % timeout
    except Exception as e:  # noqa: BLE001
        return None, "", "%s: %s" % (type(e).__name__, e)


def http_get(url, timeout=3.0, proxy_bypass=True):
    """
    GET 一个 URL。proxy_bypass=True 时显式忽略所有代理（本机服务必须直连）。
    返回 (status|None, body_text, error_text)。
    """
    handlers = [urllib.request.ProxyHandler({})] if proxy_bypass else []
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": "AIDraw-Doctor/1.0"})
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, _decode(r.read()[:200000]), ""
    except urllib.error.HTTPError as e:
        return e.code, _decode((e.read() or b"")[:2000]), "HTTP %s" % e.code
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        name = type(reason).__name__
        if isinstance(reason, ConnectionRefusedError) or "10061" in str(reason):
            return None, "", "连接被拒绝（端口没有监听）"
        if isinstance(reason, socket.timeout) or "timed out" in str(reason).lower():
            return None, "", "连接超时"
        return None, "", "%s: %s" % (name, reason)
    except Exception as e:  # noqa: BLE001
        return None, "", "%s: %s" % (type(e).__name__, e)


def human_size(n):
    """按硬盘/模型站习惯用十进制（1GB=1000MB）显示，避免和 HF 页面体积对不上。"""
    if n is None:
        return "?"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return ("%d B" % n) if unit == "B" else ("%.2f %s" % (n, unit))
        n /= 1000
    return "?"


def sha256_file(path, chunk=8 * 1024 * 1024, progress=None):
    import hashlib
    h = hashlib.sha256()
    done = 0
    total = os.path.getsize(path)
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            done += len(b)
            if progress:
                progress(done, total)
    return h.hexdigest(), done


def port_of(url):
    m = re.search(r"://([^:/]+)(?::(\d+))?", url or "")
    if not m:
        return None, None
    host = m.group(1)
    port = int(m.group(2)) if m.group(2) else (443 if url.startswith("https") else 80)
    return host, port


def list_listening_pids(port):
    """返回监听指定端口的 PID 字符串集合（Windows netstat / Linux ss 兜底）。"""
    pids = set()
    if IS_WIN:
        rc, out, _ = run_cmd(["netstat", "-ano", "-p", "TCP"], timeout=10)
        for line in (out or "").splitlines():
            low = line.upper()
            if "LISTENING" in low and (":%d " % port in line or ":%d\t" % port in line
                                       or line.split()[1:2] and ":%d" % port in line.split()[1]):
                cols = line.split()
                if cols and cols[-1].isdigit():
                    pids.add(cols[-1])
    else:
        rc, out, _ = run_cmd(["ss", "-lntp"], timeout=10)
        for line in (out or "").splitlines():
            if ":%d " % port in line or ":%d\t" % port in line:
                for m in re.finditer(r"pid=(\d+)", line):
                    pids.add(m.group(1))
    return pids


def process_name(pid):
    if not IS_WIN:
        try:
            with open("/proc/%s/comm" % pid, "r", encoding="utf-8", errors="replace") as f:
                return f.read().strip()
        except Exception:
            return "?"
    rc, out, _ = run_cmd(['tasklist', '/FI', 'PID eq %s' % pid, '/NH'], timeout=10)
    for line in (out or "").splitlines():
        cols = [c for c in re.split(r"\s{2,}", line.strip()) if c]
        if len(cols) >= 2:
            return cols[0]
    return "?"


# --------------------------------------------------------------------------- #
# 结果收集
# --------------------------------------------------------------------------- #
class Report:
    def __init__(self):
        self.items = []

    def add(self, cid, title, level, detail, advice="", data=None):
        self.items.append({
            "id": cid, "title": title, "level": level,
            "detail": detail, "advice": advice, "data": data or {},
        })

    def counts(self):
        c = {OK: 0, INFO: 0, WARN: 0, FAIL: 0, SKIP: 0}
        for it in self.items:
            c[it["level"]] = c.get(it["level"], 0) + 1
        return c

    def exit_code(self):
        c = self.counts()
        if c[FAIL]:
            return 2
        if c[WARN]:
            return 1
        return 0


# --------------------------------------------------------------------------- #
# 各项检查
# --------------------------------------------------------------------------- #
def chk_python(rep: Report, ctx):
    v = sys.version_info
    cur = (v.major, v.minor)
    ok = cur >= REQUIRED_PY
    extra = []
    if cur < REQUIRED_PY:
        extra.append("ComfyUI 要求 Python >= %d.%d" % REQUIRED_PY)
    if not ctx.get("comfy_python") and ctx.get("comfy_dir"):
        extra.append("没用上 ComfyUI 自带 venv，当前是全局 Python")
    rep.add(
        "python", "Python 解释器",
        OK if ok else FAIL,
        "%d.%d.%d（%s）｜可执行文件：%s｜系统：%s %s" % (
            v.major, v.minor, v.micro, platform.architecture()[0],
            sys.executable, platform.system(), platform.release()),
        "" if ok else "；".join(extra) + "；下一步：见 AGENTS-DEPLOY.md 阶段 1 安装 Python 3.11/3.12，"
        "并始终用同一个解释器跑 ComfyUI。",
        {"version": "%d.%d.%d" % (v.major, v.minor, v.micro), "executable": sys.executable},
    )


def chk_gui_libs(rep: Report, ctx):
    missing = []
    for mod, why in (("tkinter", "程序界面必需"), ("tkinterdnd2", "拖拽导入 LoRA/图片用（可选，缺失只影响拖拽）")):
        try:
            __import__(mod)
            lvl = OK
            rep.add("lib-" + mod, "界面依赖 %s" % mod, lvl, "可导入", "", {})
        except Exception as e:  # noqa: BLE001
            if mod == "tkinter":
                rep.add("lib-tkinter", "界面依赖 tkinter", FAIL,
                        "导入失败：%s" % e,
                        "tkinter 缺失说明这是不带 Tk 的精简 Python。重装官方 Python（勾选 tcl/tk），"
                        "或使用程序发布包里自带的 exe 形态启动。", {})
            else:
                missing.append(str(e))
                rep.add("lib-tkinterdnd2", "界面依赖 tkinterdnd2", WARN,
                        "导入失败：%s" % e,
                        "只影响鼠标拖拽导入。修复：在程序的 Python 里 "
                        "`python -m pip install tkinterdnd2 -i <可用pip镜像>`；发布版 exe 若已内置则无需处理。", {})
    try:
        from PIL import Image  # noqa: F401
        rep.add("lib-pillow", "图像库 Pillow", OK, "可导入（缩略图预览可用）", "", {})
    except Exception as e:  # noqa: BLE001
        rep.add("lib-pillow", "图像库 Pillow", INFO, "未安装：%s" % e,
                "只影响界面内的图片缩略图预览，不影响出图。需要时 `python -m pip install Pillow`。", {})


def detect_comfy_dir(ctx, override=None):
    """按发布版契约的优先级探测 ComfyUI 目录：参数 > 环境变量 > settings.json > 常见位置。
       显式传 --comfy-dir 时只看该目录（不回落探测），否则参数会给出误导性结论。"""
    tried = []
    if override:
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(override)))
        if os.path.isfile(os.path.join(p, "main.py")):
            return p, "--comfy-dir 参数（指定）", [("--comfy-dir 参数", p)]
        return p, "--comfy-dir 参数（缺 main.py）", [("--comfy-dir 参数", p)]
    env = os.environ.get("AIDRAW_COMFY_DIR")
    if env:
        tried.append(("环境变量 AIDRAW_COMFY_DIR", env))
    for base in filter(None, [ctx.get("app_dir")]):
        sj = os.path.join(base, "settings.json")
        if os.path.isfile(sj):
            try:
                with open(sj, "r", encoding="utf-8") as f:
                    d = json.load(f)
                for k in ("comfy_dir", "COMFY_DIR", "comfyui_dir"):
                    if isinstance(d, dict) and d.get(k):
                        tried.append(("settings.json:%s" % k, d[k]))
            except Exception:
                pass
    for c in COMFY_DIR_CANDIDATES:
        if c:
            tried.append(("常见位置", c))
    for src, path in tried:
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(path)))
        if os.path.isfile(os.path.join(p, "main.py")):
            return p, src, tried
    # 没有 main.py，但如果目录存在也记下来（用于提示“装到一半”）
    for src, path in tried:
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(path)))
        if os.path.isdir(p):
            return p, src + "（缺 main.py）", tried
    return None, None, tried


def chk_comfy_dir(rep: Report, ctx):
    d = ctx.get("comfy_dir")
    if not d:
        rep.add("comfy-dir", "ComfyUI 安装目录", FAIL,
                "没找到任何含 main.py 的 ComfyUI 目录（已探测常见位置：%s）" %
                "、".join(x for x in COMFY_DIR_CANDIDATES if x),
                "下一步：见 AGENTS-DEPLOY.md 阶段 2，用 install_comfyui.ps1 安装；"
                "已手动装过但放在别处，用 `--comfy-dir 你的路径` 重跑自检。", {})
        return
    has_main = os.path.isfile(os.path.join(d, "main.py"))
    if not has_main:
        rep.add("comfy-dir", "ComfyUI 安装目录", FAIL,
                "%s %s（来源：%s）" % (d, "不存在" if not os.path.isdir(d) else "存在但没有 main.py",
                                    ctx.get("comfy_dir_src")),
                "这不是一个可用的 ComfyUI 根目录。下一步：AGENTS-DEPLOY.md 阶段 2；已手动装过但放在别处，"
                "用 `--comfy-dir 真实路径` 重跑自检；不要删除该目录里已有的内容。", {"dir": d})
        return
    ver = "?"
    vf = os.path.join(d, "comfyui_version.py")
    if os.path.isfile(vf):
        try:
            with open(vf, "r", encoding="utf-8", errors="replace") as f:
                m = re.search(r"__version__\s*=\s*['\"]([^'\" ]+)", f.read(2000))
                if m:
                    ver = m.group(1)
        except Exception:
            pass
    py = os.path.join(d, "venv", "Scripts", "python.exe")
    py_alt = os.path.join(d, "python_embeded", "python.exe")
    if os.path.isfile(py):
        ctx["comfy_python"] = py
        pv = "自带 venv：%s" % py
    elif os.path.isfile(py_alt):
        ctx["comfy_python"] = py_alt
        pv = "嵌入式 Python：%s" % py_alt
    else:
        pv = "未找到 venv\\Scripts\\python.exe，也没有 python_embeded"
    rep.add("comfy-dir", "ComfyUI 安装目录", OK,
            "%s（来源：%s）｜版本 %s｜%s" % (d, ctx.get("comfy_dir_src"), ver, pv),
            "" if ctx.get("comfy_python") else
            "下一步：AGENTS-DEPLOY.md 阶段 2 的『建 venv + 装依赖』小节；或者启动前手动激活你的环境。",
            {"dir": d, "version": ver, "python": ctx.get("comfy_python", "")})


def parse_server_url(ctx, override=None):
    url = override or os.environ.get("AIDRAW_SERVER") or ""
    if not url and ctx.get("app_dir"):
        sj = os.path.join(ctx["app_dir"], "settings.json")
        if os.path.isfile(sj):
            try:
                with open(sj, "r", encoding="utf-8") as f:
                    d = json.load(f)
                for k in ("server", "SERVER", "comfy_server"):
                    if isinstance(d, dict) and d.get(k):
                        url = d[k]
                        break
            except Exception:
                pass
    url = url or DEFAULT_SERVER
    if not re.match(r"^https?://", url):
        url = "http://" + url
    return url.rstrip("/")


def chk_server(rep: Report, ctx):
    url = ctx["server"]
    host, port = port_of(url)
    t0 = time.time()
    status, body, err = http_get(url + "/system_stats", timeout=3.0)
    dt = time.time() - t0
    if status == 200:
        info = {}
        try:
            d = json.loads(body)
            dev = (d.get("system") or {}).get("devices") or []
            if dev:
                first = dev[0] if isinstance(dev, list) else list(dev.values())[0]
                vram = first.get("vram_total") or 0
                info = {"gpu": first.get("name") or first.get("type"), "vram_gb": round(vram / 1024 ** 3, 2),
                        "comfy_version": (d.get("system") or {}).get("version")}
        except Exception:
            pass
        rep.add("server", "ComfyUI 服务 /system_stats", OK,
                "HTTP 200，%s（%.2fs，直连不走代理）%s" % (
                    url + "/system_stats", dt,
                    "｜GPU %s / %sGB / 版本 %s" % (info.get("gpu"), info.get("vram_gb"), info.get("comfy_version"))
                    if info else ""),
                "", info)
        ctx["server_alive"] = True
        return

    ctx["server_alive"] = False
    pids = list_listening_pids(port) if port else set()
    if pids:
        names = sorted({process_name(p) for p in pids})
        rep.add("server", "ComfyUI 服务 /system_stats", WARN,
                "端口 %d 有进程在监听（%s / PID %s），但 /system_stats 返回失败：%s" % (
                    port, "、".join(names), ",".join(sorted(pids)), err),
                "多半是【别的东西占了 %d 端口】（另一个 ComfyUI、Stable Diffusion WebUI、代理软件）。"
                "下一步：AGENTS-DEPLOY.md 阶段 7 表 R-01 / R-02；确认占用者后换端口启动 ComfyUI 并让 "
                "AIDRAW_SERVER 指到新端口。" % port,
                {"pids": sorted(pids), "names": names})
    elif "连接被拒绝" in err:
        rep.add("server", "ComfyUI 服务 /system_stats", FAIL,
                "服务未启动（这不是故障，是待办）：%s → %s（%.2fs 立刻返回，不是网络超时，"
                "也不是地址写错）" % (url, err, dt),
                "端口上没有任何东西在监听 = ComfyUI 进程没跑起来。下一步：AGENTS-DEPLOY.md 阶段 2 末尾的"
                "『启动 ComfyUI』命令；如果 ComfyUI 目录已就绪，也可以直接开 AIDraw 界面点『启动 ComfyUI』。"
                "8GB 显存机型首次加载底模约 15 秒，之后再跑一次本自检应变绿。",
                {"error": err, "refused": True, "elapsed": round(dt, 2)})
    elif "超时" in err:
        rep.add("server", "ComfyUI 服务 /system_stats", WARN,
                "连 %s 超时（本机服务正常时不会超时）" % url,
                "超时通常是被代理或防火墙劫持。下一步：AGENTS-DEPLOY.md 阶段 7 表 R-03（代理拦 localhost）；"
                "curl 验证请用 `curl.exe --noproxy \"*\" %s/system_stats`。" % url,
                {"error": err})
    else:
        rep.add("server", "ComfyUI 服务 /system_stats", FAIL,
                "连不上 %s：%s" % (url, err),
                "下一步：AGENTS-DEPLOY.md 阶段 7 表 R-01。", {"error": err})


def chk_proxy(rep: Report, ctx):
    env_keys = [k for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
                if os.environ.get(k)]
    no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    host, _ = port_of(ctx["server"])
    bypass = any(p.strip() and p.strip().lower() in (host or "").lower() for p in no_proxy.split(",")) \
        if no_proxy else False
    sysproxy = {}
    if IS_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
            for n in ("ProxyEnable", "ProxyServer", "ProxyOverride"):
                try:
                    sysproxy[n] = winreg.QueryValueEx(k, n)[0]
                except FileNotFoundError:
                    sysproxy[n] = None
        except Exception as e:  # noqa: BLE001
            sysproxy["read_error"] = str(e)
    enabled = bool(sysproxy.get("ProxyEnable")) or bool(env_keys)
    detail = []
    if env_keys:
        detail.append("环境变量代理：%s" % "、".join("%s=%s" % (k, os.environ[k]) for k in env_keys))
    if sysproxy:
        detail.append("系统(WinINET)代理：ProxyEnable=%s, ProxyServer=%s, ProxyOverride=%s" % (
            sysproxy.get("ProxyEnable"), sysproxy.get("ProxyServer"), sysproxy.get("ProxyOverride")))
    if no_proxy:
        detail.append("NO_PROXY=%s%s" % (no_proxy, "（含本机地址，可绕过）" if bypass else "（不含本机地址）"))
    if not detail:
        detail.append("没有检测到任何代理设置（干净）")
    risky = enabled and not bypass and sysproxy.get("ProxyServer")
    rep.add("proxy", "代理设置（影响本机 127.0.0.1 访问）",
            WARN if risky else INFO,
            "；".join(detail),
            "系统代理开着且 NO_PROXY 不含 127.0.0.1：curl / 浏览器 / 部分库访问本机服务会被代理拦下，"
            "表现成『连不上 ComfyUI』的假故障。命令行验证务必加 `--noproxy \"*\"`；"
            "或在系统代理设置的『例外』里加 127.0.0.1;localhost。本脚本与 AIDraw 的程序代码都是直连，不受影响。"
            if risky else
            "无风险。为排除误判，手工 curl 本机接口时仍建议加 `--noproxy \"*\"`。",
            {"env_proxy": env_keys, "no_proxy": no_proxy, "wininet": {k: str(v) for k, v in sysproxy.items()}})


def chk_gpu(rep: Report, ctx):
    rc, out, err = run_cmd(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
         "--format=csv,noheader,nounits"], timeout=15)
    gpus = []
    if rc == 0 and (out or "").strip():
        for line in out.strip().splitlines():
            cols = [c.strip() for c in line.split(",")]
            if len(cols) >= 3:
                try:
                    gpus.append({"name": cols[0], "mem_total_mb": float(cols[1]),
                                 "mem_used_mb": float(cols[2]),
                                 "driver": cols[3] if len(cols) > 3 else "?"})
                except ValueError:
                    continue
        src = "nvidia-smi csv"
    else:
        rc2, out2, _ = run_cmd(["nvidia-smi"], timeout=15)
        m = re.search(r"(\d+)\s*MiB\s*/\s*(\d+)\s*MiB", out2 or "")
        n = re.search(r"\|\s+(\d[C].*)", out2 or "")
        nm = re.search(r"(NVIDIA[^\n|]*?)(?:\s{2,}|WDDM\|)", out2 or "") if out2 else None
        if m:
            gpus.append({"name": (nm.group(1).strip() if nm else "NVIDIA GPU（表格式解析）"),
                         "mem_total_mb": float(m.group(2)), "mem_used_mb": float(m.group(1)),
                         "driver": "?"})
            src = "nvidia-smi 表格兜底解析"
        else:
            rc3, out3, _ = run_cmd(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"], timeout=20)
            names = [l.strip() for l in (out3 or "").splitlines() if l.strip()]
            rep.add("gpu", "显卡 / 显存", WARN if names else FAIL,
                    "nvidia-smi 不可用（%s）%s" % (err.strip() or "无输出",
                                                  "；系统显卡：%s" % "、".join(names) if names else ""),
                    "没有 nvidia-smi 但机器有 N 卡 → 驱动没装好或不在 PATH，先装/修 NVIDIA 驱动（需用户同意）。"
                    "完全没有 NVIDIA 显卡 → SDXL 级底模只能 CPU 跑，一张要十几分钟，建议换机器或用云端 ComfyUI。"
                    "下一步：AGENTS-DEPLOY.md 阶段 0 表 R-05。", {})
            return
    if not gpus:
        rep.add("gpu", "显卡 / 显存", FAIL, "nvidia-smi 有输出但解析不到显存数值",
                "把 nvidia-smi 原始输出发给我（AI）来判断，不要盲目重装驱动。", {})
        return
    biggest = max(gpus, key=lambda g: g["mem_total_mb"])
    mb = biggest["mem_total_mb"]
    gb = mb / 1024
    ctx["vram_gb"] = gb
    # 8GB 标称卡的 nvidia-smi 读数约 8188 MiB，用 8000 作阈值，避免把推荐配置误报成警告
    lvl = OK if mb >= 8000 else (WARN if mb >= 6000 else FAIL)
    if lvl == OK:
        advice = ""
    elif lvl == WARN:
        advice = ("显存 6~8GB 属于『能跑但要省着用』：出图时关掉其它吃显存的程序（浏览器硬件加速、"
                  "游戏、别的生图工具）。报 OOM 就给 ComfyUI 加 `--lowvram`，分辨率控制在 832x1216 以内，"
                  "步数别开太高。处置见 AGENTS-DEPLOY.md 阶段 7 表 R-06。")
    else:
        advice = ("显存不足 6GB：Illustrious XL（SDXL 架构）会频繁 OOM 或极慢。可选：加 `--lowvram` 后试 768x768；"
                  "或换更省显存的底模（会偏离程序预设的风格）；或接云端/另一台机器的 ComfyUI（改 AIDRAW_SERVER）。"
                  "处置见 AGENTS-DEPLOY.md 阶段 7 表 R-06。")
    rep.add("gpu", "显卡 / 显存", lvl,
            "%s（%s）｜显存 %.2f GB（%d MiB），已用 %.0f MiB｜来源：%s" % (
                biggest["name"], "驱动 " + str(biggest.get("driver")), gb,
                int(mb), biggest["mem_used_mb"], src),
            advice,
            {"gpus": gpus, "vram_gb": round(gb, 2)})


def load_manifest(ctx):
    """读同目录的 模型清单.json（只读）。找不到就返回 None。"""
    if "manifest" in ctx:
        return ctx["manifest"]
    p = os.path.join(SCRIPT_DIR, "模型清单.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            ctx["manifest"] = json.load(f)
    except Exception as e:  # noqa: BLE001
        ctx["manifest"] = None
        ctx["manifest_err"] = "%s: %s" % (type(e).__name__, e)
    return ctx["manifest"]


def chk_model_sha(rep: Report, ctx, path):
    m = load_manifest(ctx)
    entry = None
    if m:
        for it in m.get("models", []):
            if it.get("文件名") and os.path.basename(path).lower() == str(it["文件名"]).lower():
                entry = it
                break
    if not entry or not entry.get("sha256"):
        rep.add("model-sha", "底模 sha256 校验", SKIP,
                "清单里没有该文件的 sha256 基准（%s）" % (ctx.get("manifest_err") or "文件名未收录"),
                "可以只用体积判断；或让用户提供官方页面的 sha256。", {})
        return
    t0 = time.time()
    try:
        digest, size = sha256_file(path)
    except Exception as e:  # noqa: BLE001
        rep.add("model-sha", "底模 sha256 校验", WARN, "读取失败：%s" % e,
                "文件可能被占用或权限不足。", {})
        return
    same = digest.lower() == str(entry["sha256"]).lower()
    rep.add("model-sha", "底模 sha256 校验", OK if same else FAIL,
            "%s｜实际 %s｜基准 %s｜耗时 %.0fs" % (os.path.basename(path), digest, entry["sha256"],
                                              time.time() - t0),
            "" if same else
            "文件损坏或不是官方那个版本。下一步：AGENTS-DEPLOY.md 阶段 7 表 R-07；"
            "先把它改名保留（不要删），再重新下载。",
            {"actual": digest, "expect": entry["sha256"], "bytes": size})


def chk_models(rep: Report, ctx):
    d = ctx.get("comfy_dir")
    ck_dir = os.path.join(d, "models", "checkpoints") if d else ""
    if not ck_dir or not os.path.isdir(ck_dir):
        rep.add("checkpoints", "底模目录 checkpoints", FAIL,
                "目录不存在：%s" % (ck_dir or "（ComfyUI 目录未定位）"),
                "ComfyUI 首次运行会自动建 models 目录树；现在没有说明 ComfyUI 还没真正装好/跑过。"
                "下一步：AGENTS-DEPLOY.md 阶段 2 → 阶段 3。", {})
        return
    files = []
    for root, _dirs, fs in os.walk(ck_dir):
        for f in fs:
            if f.lower().endswith((".safetensors", ".ckpt", ".pt", ".bin")):
                p = os.path.join(root, f)
                try:
                    files.append((p, os.path.getsize(p)))
                except OSError:
                    files.append((p, None))
    if not files:
        rep.add("checkpoints", "底模（checkpoint）", FAIL,
                "%s 里没有任何模型文件" % ck_dir,
                "没有底模程序一定出不了图。下一步：AGENTS-DEPLOY.md 阶段 3，"
                "用 `python download_models.py --list` 看清单，确认后加 `--yes` 下载。", {"dir": ck_dir})
        return
    ill = [(p, s) for p, s in files if "illustrious" in os.path.basename(p).lower()]
    if ill:
        p, s = max(ill, key=lambda x: (x[1] or 0))
        if s and s >= BASE_MODEL_MIN_BYTES:
            if ctx.get("verify_sha"):
                chk_model_sha(rep, ctx, p)
            rep.add("checkpoints", "底模 Illustrious", OK,
                    "找到 %s（%s）；目录共 %d 个模型文件" % (os.path.basename(p), human_size(s), len(files)),
                    "" if not ctx.get("need_sha256") else
                    "需要精确校验时跑 `python download_models.py --check-only`。",
                    {"path": p, "bytes": s, "total_files": len(files)})
        else:
            rep.add("checkpoints", "底模 Illustrious", FAIL,
                    "%s 体积只有 %s，Illustrious XL 正常约 6.94 GB —— 判定为下载不完整" % (
                        os.path.basename(p), human_size(s)),
                    "不要在这个文件上继续测试。下一步：AGENTS-DEPLOY.md 阶段 7 表 R-07，"
                    "用 `python download_models.py --only Illustrious-XL-v2.0 --yes` 重下（支持断点续传）。",
                    {"path": p, "bytes": s})
    else:
        rep.add("checkpoints", "底模 Illustrious", FAIL,
                "有 %d 个模型文件，但没有名字含 Illustrious 的：%s" % (
                    len(files), "、".join(os.path.basename(x[0]) for x in files[:8])),
                "AIDraw 的预设是按 Illustrious XL 写的，换底模风格会不对。下一步：AGENTS-DEPLOY.md 阶段 3。",
                {"files": [os.path.basename(x[0]) for x in files]})


def chk_loras(rep: Report, ctx):
    d = ctx.get("comfy_dir")
    ld = os.path.join(d, "models", "loras") if d else ""
    if not ld or not os.path.isdir(ld):
        rep.add("loras", "LoRA 目录", FAIL, "目录不存在：%s" % (ld or "（ComfyUI 目录未定位）"),
                "下一步：AGENTS-DEPLOY.md 阶段 2/4；手动建 models\\loras 目录也可（这一步是创建程序要用的空目录，"
                "属于安装动作，需用户同意）。", {})
        return
    n, total = 0, 0
    for root, _dirs, fs in os.walk(ld):
        for f in fs:
            if f.lower().endswith((".safetensors", ".ckpt")):
                n += 1
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    rep.add("loras", "LoRA 目录", OK if n else WARN,
            "%s｜%d 个权重文件，合计 %s" % (ld, n, human_size(total)),
            "" if n else "程序的角色/风格预设会引用 LoRA 文件名；没有 LoRA 时预设里的 LoRA 会失效（仍可出图）。"
            "下一步：AGENTS-DEPLOY.md 阶段 4。", {"count": n, "bytes": total})


def detect_app_dir(ctx, override=None):
    cands = []
    if override:
        # 显式指定就只看它，避免参数被自动扫描结果悄悄顶掉
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(override)))
        return p, "--app-dir 参数（指定）" if os.path.isdir(p) else "--app-dir 参数（目录不存在）"
    cands += [("脚本同级", SCRIPT_DIR), ("脚本上级", os.path.dirname(SCRIPT_DIR)),
              ("当前工作目录", os.getcwd())]
    seen = set()
    for src, path in cands:
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(path)))
        if p in seen or not os.path.isdir(p):
            continue
        seen.add(p)
        if os.path.isfile(os.path.join(p, "app.py")) or os.path.isfile(os.path.join(p, "AIDraw.exe")) \
                or os.path.isfile(os.path.join(p, "data", "presets.json")):
            return p, src
    # 再往下找一层（发布包常把程序放在子目录，如 01_程序本体\AIDraw）
    for base in (os.path.dirname(SCRIPT_DIR), os.getcwd()):
        if not os.path.isdir(base):
            continue
        try:
            for name in sorted(os.listdir(base)):
                p = os.path.join(base, name)
                if not os.path.isdir(p) or os.path.abspath(p) in seen:
                    continue
                seen.add(os.path.abspath(p))
                if os.path.isfile(os.path.join(p, "app.py")) or os.path.isfile(os.path.join(p, "AIDraw.exe")):
                    return p, "一级子目录扫描"
                if os.path.isdir(os.path.join(p, "data")) and os.path.isfile(
                        os.path.join(p, "data", "presets.json")):
                    return p, "一级子目录扫描(data)"
        except OSError:
            pass
    return None, None


def chk_program_files(rep: Report, ctx):
    ad = ctx.get("app_dir")
    if not ad:
        rep.add("program", "AIDraw 程序文件", WARN,
                "在 %s 及其上下层没找到 app.py / AIDraw.exe" % SCRIPT_DIR,
                "自检仍然有效（ComfyUI 部分照常检查）。接通程序时请带 `--app-dir 程序目录` 重跑。"
                "下一步：AGENTS-DEPLOY.md 阶段 5。", {})
        return
    exe = os.path.join(ad, "AIDraw.exe")
    app = os.path.join(ad, "app.py")
    bat = os.path.join(ad, "启动程序.bat")
    forms = []
    if os.path.isfile(exe):
        forms.append("AIDraw.exe（%s）" % human_size(os.path.getsize(exe)))
    if os.path.isfile(app):
        forms.append("app.py（源码形态，%s）" % human_size(os.path.getsize(app)))
    rep.add("program", "AIDraw 程序文件", OK if forms else WARN,
            "程序目录：%s（来源：%s）｜发现：%s%s" % (
                ad, ctx.get("app_dir_src"), "、".join(forms) or "无",
                "｜有 启动程序.bat" if os.path.isfile(bat) else "｜缺 启动程序.bat"),
            "" if forms else "这个目录里没有可执行入口，请确认发布包是否解压完整。",
            {"dir": ad, "exe": os.path.isfile(exe), "app_py": os.path.isfile(app),
             "bat": os.path.isfile(bat)})


def chk_data_json(rep: Report, ctx):
    ad = ctx.get("app_dir")
    if not ad:
        rep.add("data-json", "配置数据 data\\*.json", SKIP, "程序目录未定位，跳过", "先定位程序目录。", {})
        return
    locs = [os.path.join(ad, "data"), ad]
    for loc in locs:
        if all(os.path.isfile(os.path.join(loc, f)) for f in DATA_FILES):
            ad_data = loc
            break
    else:
        ad_data = locs[0]
    bad, okc, lines = [], 0, []
    counts = {}
    for fname, key in DATA_FILES.items():
        p = os.path.join(ad_data, fname)
        if not os.path.isfile(p):
            bad.append("%s：缺失" % fname)
            counts[fname] = None
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                n = len(d.get(key) or d.get("items") or [])
            elif isinstance(d, list):
                n = len(d)
            else:
                n = -1
            okc += 1
            counts[fname] = n
            lines.append("%s：%d 条" % (fname, n) if n >= 0 else "%s：结构非预期" % fname)
        except Exception as e:  # noqa: BLE001
            bad.append("%s：解析失败 %s" % (fname, str(e)[:80]))
            counts[fname] = None
    detail = "目录 %s｜%s" % (ad_data, "；".join(lines + bad) if (lines or bad) else "无文件")
    empty = [k for k, v in counts.items() if v == 0]
    if not bad and okc == len(DATA_FILES):
        if len(empty) == len(DATA_FILES):
            rep.add("data-json", "配置数据 data\\*.json", WARN, detail + "｜全是空模板",
                    "四个 json 能解析但条数都是 0 —— 程序界面里的预设/角色/风格会是空列表（能出图，只是没内容）。"
                    "这是发布包数据没拷全的表现，不是环境故障。下一步：AGENTS-DEPLOY.md 阶段 4，"
                    "把发布数据的 data\\ 整个目录复制过来。v1.1.1 出厂数据的正确条数是 预设 268 / 角色 LoRA 4 / 风格 LoRA 13 / 预设组 4；四个文件全 0 条 = 拷成了空模板（装错），不是正常状态。",
                    {"dir": ad_data, "counts": counts})
        elif empty:
            rep.add("data-json", "配置数据 data\\*.json", INFO, detail + "｜空文件：" + "、".join(empty),
                    "空的那个文件不影响启动，只让对应列表没内容。需要时按阶段 4 补数据。",
                    {"dir": ad_data, "counts": counts})
        else:
            rep.add("data-json", "配置数据 data\\*.json", OK, detail, "", {"dir": ad_data, "counts": counts})
    elif okc:
        rep.add("data-json", "配置数据 data\\*.json", WARN if not bad else FAIL, detail,
                "有 json 解析不了 → 程序读配置会失败/丢数据。下一步：AGENTS-DEPLOY.md 阶段 4 的『校验 json』小节；"
                "修之前先备份那份坏文件（复制，不要移动）。", {"dir": ad_data, "bad": bad})
    else:
        rep.add("data-json", "配置数据 data\\*.json", FAIL, detail,
                "四个数据文件都没就位。下一步：AGENTS-DEPLOY.md 阶段 4，把发布包的 data\\ 目录复制进程序目录。",
                {"dir": ad_data, "missing": list(DATA_FILES)})


def chk_port(rep: Report, ctx):
    host, port = port_of(ctx["server"])
    if not port:
        rep.add("port", "%s 端口占用" % host, WARN, "服务地址里没有端口：%s" % ctx["server"],
                "默认按 8188（http）处理。", {})
        return
    pids = list_listening_pids(port)
    if not pids:
        rep.add("port", "%d 端口占用" % port, INFO,
                "没有任何进程在监听 %d" % port,
                "" if ctx.get("server_alive") else "端口空着 = ComfyUI 确实没启动（和上一项一致）。"
                "启动命令见 AGENTS-DEPLOY.md 阶段 2 末尾。", {})
        return
    names = sorted({"%s(PID %s)" % (process_name(p), p) for p in pids})
    rep.add("port", "%d 端口占用" % port, INFO if ctx.get("server_alive") else WARN,
            "监听者：%s" % "、".join(names),
            "" if ctx.get("server_alive") else
            "%d 被占用但 /system_stats 不通 → 占用者不是 ComfyUI（或它正在启动中）。"
            "下一步：AGENTS-DEPLOY.md 阶段 7 表 R-02。" % port,
            {"pids": sorted(pids), "names": names})


def chk_disk(rep: Report, ctx):
    targets = [ctx.get("comfy_dir") or os.environ.get("SystemDrive", "C:") + "\\", ctx.get("app_dir")]
    worst = None
    for t in filter(None, set(targets)):
        drive = os.path.splitdrive(os.path.abspath(t))[0] or "C:"
        try:
            du = shutil_disk_usage(drive + "\\")
        except Exception as e:  # noqa: BLE001
            rep.add("disk", "磁盘剩余空间", WARN, "无法读取 %s：%s" % (drive, e),
                    "确认该盘符存在且有权限。", {})
            continue
        free_gb = du.free / 1000 ** 3
        if worst is None or free_gb < worst[1]:
            worst = (drive, free_gb)
    if not worst:
        return
    drive, free_gb = worst
    need = 15.0  # torch ~5GB + 底模 6.5GiB + 余量
    rep.add("disk", "磁盘剩余空间", OK if free_gb >= 25 else (WARN if free_gb >= need else FAIL),
            "最少剩余：%s 盘 %.1f GB" % (drive, free_gb),
            "" if free_gb >= 25 else
            "装 ComfyUI 依赖(torch CUDA ≈5GB)+底模(6.5GiB)+出图目录，建议至少留 20GB。"
            "空间不足时先让用户清理，或把 ComfyUI 装到更大的盘（改 install_comfyui.ps1 -TargetDir）。",
            {"drive": drive, "free_gb": round(free_gb, 1)})


def shutil_disk_usage(path):
    import shutil
    return shutil.disk_usage(path)


def chk_net(rep: Report, ctx):
    if ctx.get("skip_net"):
        rep.add("net", "外网连通性（镜像选择用）", SKIP, "--skip-net 已跳过", "离线环境无需检查。", {})
        return
    probes = [
        ("github.com", "https://github.com/Comfy-Org/ComfyUI"),
        ("api.github.com", "https://api.github.com/repos/Comfy-Org/ComfyUI"),
        ("gh-proxy.com", "https://gh-proxy.com/"),
        ("hf-mirror.com", "https://hf-mirror.com/api/models/OnomaAIResearch/Illustrious-XL-v2.0"),
        ("huggingface.co", "https://huggingface.co/api/models/OnomaAIResearch/Illustrious-XL-v2.0"),
        ("pip·清华", "https://pypi.tuna.tsinghua.edu.cn/simple/"),
        ("pip·阿里", "https://mirrors.aliyun.com/pypi/simple/"),
        ("pytorch官方", "https://download.pytorch.org/whl/cu126"),
    ]
    with ThreadPoolExecutor(max_workers=len(probes)) as ex:
        futs = {ex.submit(http_get, u, 8.0): n for n, u in probes}
        res = {}
        for f, name in futs.items():
            try:
                st, _b, e = f.result()
                res[name] = (st is not None and st < 400, "HTTP %s" % st if st else e)
            except Exception as e:  # noqa: BLE001
                res[name] = (False, str(e)[:60])
    good = [n for n, (ok, _) in res.items() if ok]
    bad = [n for n, (ok, r) in res.items() if not ok]
    ctx["net"] = {n: {"ok": ok, "msg": m} for n, (ok, m) in res.items()}
    pip = [n for n in ("pip·清华", "pip·阿里") if n in good]
    lvl = OK if ("hf-mirror.com" in good and pip) else WARN
    rep.add("net", "外网连通性（镜像选择用）", lvl,
            "可用：%s%s" % ("、".join(good) or "无", "｜不通：" + "、".join(bad) if bad else ""),
            "" if lvl == OK else
            "模型站或 pip 镜像不通 → 安装/下载会卡在网络上，不是本机问题。处置见 AGENTS-DEPLOY.md 阶段 7 表 R-09"
            "（github 不通走 gh-proxy 镜像；pip 换可用镜像；模型站走 hf-mirror）。",
            {"good": good, "bad": bad, "pip_index": pip[0].replace("pip·", "") + " 可用" if pip else ""})


def chk_python_exe_for_comfy(rep: Report, ctx):
    """ComfyUI 该用哪个 python 启动 —— 这是新机器最常错的一步。"""
    py = ctx.get("comfy_python")
    if py:
        rc, out, _ = run_cmd([py, "--version"], timeout=15)
        rep.add("comfy-python", "ComfyUI 启动用 Python", OK if rc == 0 else WARN,
                "%s → %s" % (py, (out or "").strip() or "无法执行"),
                "" if rc == 0 else "venv 里的 python 跑不起来，通常要重建 venv（AGENTS-DEPLOY.md 阶段 2）。",
                {"exe": py})
    else:
        rep.add("comfy-python", "ComfyUI 启动用 Python", WARN, "没有找到 ComfyUI 专用 Python",
                "有全局 Python 3.10~3.13 也可以，但依赖必须装进那一个解释器："
                "`<python路径> -m pip install -r requirements.txt`。推荐直接跑 install_comfyui.ps1。", {})


def collect(ctx):
    rep = Report()
    rep.add("meta", "体检开始", INFO,
            "时间 %s｜主机 %s｜cwd %s｜脚本 %s" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), platform.node(), os.getcwd(), os.path.abspath(__file__)),
            "", {})
    chk_python(rep, ctx)
    chk_gui_libs(rep, ctx)
    chk_gpu(rep, ctx)
    chk_comfy_dir(rep, ctx)
    chk_python_exe_for_comfy(rep, ctx)
    chk_server(rep, ctx)
    chk_port(rep, ctx)
    chk_models(rep, ctx)
    chk_loras(rep, ctx)
    chk_program_files(rep, ctx)
    chk_data_json(rep, ctx)
    chk_proxy(rep, ctx)
    chk_disk(rep, ctx)
    chk_net(rep, ctx)
    return rep


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #
ICON = {OK: "[OK]  ", INFO: "[信息]", WARN: "[警告]", FAIL: "[致命]", SKIP: "[跳过]"}
ORDER = {FAIL: 0, WARN: 1, SKIP: 2, INFO: 3, OK: 4}


def render_text(rep: Report, ctx) -> str:
    L = []
    L.append("=" * 78)
    L.append(" AIDraw（本地生图）部署环境体检报告")
    L.append("=" * 78)
    L.append("ComfyUI 目录：%s（探测来源：%s）" % (ctx.get("comfy_dir") or "未定位", ctx.get("comfy_dir_src") or "-"))
    L.append("程序目录    ：%s（探测来源：%s）" % (ctx.get("app_dir") or "未定位", ctx.get("app_dir_src") or "-"))
    L.append("服务地址    ：%s   显存：%s" % (
        ctx["server"], ("%.1f GB" % ctx["vram_gb"]) if ctx.get("vram_gb") else "?"))
    L.append("只读声明    ：本次检查未写入/修改/删除任何文件，未下载任何内容。")
    L.append("-" * 78)
    for it in sorted(rep.items, key=lambda x: ORDER.get(x["level"], 9)):
        L.append("%s %s" % (ICON.get(it["level"], "[?]"), it["title"]))
        L.append("      %s" % (it["detail"] or "-"))
        if it["advice"]:
            L.append("      → 建议：%s" % it["advice"])
    c = rep.counts()
    L.append("-" * 78)
    L.append("统计：致命 %d ｜ 警告 %d ｜ 通过 %d ｜ 信息 %d ｜ 跳过 %d" % (
        c[FAIL], c[WARN], c[OK], c[INFO], c[SKIP]))
    todo = [it for it in rep.items if it["level"] in (FAIL, WARN) and it["advice"]]
    if todo:
        import textwrap
        L.append("")
        L.append("下一步动作清单（按优先级）：")
        for i, it in enumerate(sorted(todo, key=lambda x: ORDER[x["level"]]), 1):
            L.append("  %d. [%s] %s" % (i, it["level"], it["title"]))
            for seg in textwrap.wrap(it["advice"].replace("\n", " "), 68, break_on_hyphens=False,
                                      break_long_words=False):
                L.append("       %s" % seg)
    else:
        L.append("")
        L.append("环境检查全部通过，可以直接启动 AIDraw 出图。")
    code = rep.exit_code()
    L.append("")
    L.append("退出码 %d（0=全通过 / 1=有警告 / 2=有致命项）" % code)
    L.append("=" * 78)
    return "\n".join(L)


def main(argv=None):
    # 保证重定向到文件时是 UTF-8，AI 直接读不会看到乱码
    for s in (sys.stdout, sys.stderr):
        try:
            if hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(
        description="AIDraw 部署环境自检（只读，不写不删不下载）", add_help=True)
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON（stdout 只有 JSON）")
    ap.add_argument("--report", metavar="路径", help="把报告写入文件；路径必须在本脚本所在目录内")
    ap.add_argument("--comfy-dir", help="指定 ComfyUI 目录（默认自动探测）")
    ap.add_argument("--server", help="指定 ComfyUI 服务地址（默认 环境变量 AIDRAW_SERVER 或 %s）" % DEFAULT_SERVER)
    ap.add_argument("--app-dir", help="指定 AIDraw 程序目录（默认自动探测）")
    ap.add_argument("--skip-net", action="store_true", help="跳过外网连通性探测")
    ap.add_argument("--verify-model", action="store_true", help="额外校验底模 sha256（读 6.9GB，慢）")
    ap.add_argument("--force", action="store_true", help="允许 --report 覆盖已存在的文件")
    args = ap.parse_args(argv)

    ctx = {"skip_net": args.skip_net, "verify_sha": args.verify_model}
    ctx["app_dir"], ctx["app_dir_src"] = detect_app_dir(ctx, args.app_dir)
    ctx["comfy_dir"], ctx["comfy_dir_src"], _ = detect_comfy_dir(ctx, args.comfy_dir)
    ctx["server"] = parse_server_url(ctx, args.server)

    t0 = time.time()
    rep = collect(ctx)
    ctx["elapsed"] = round(time.time() - t0, 2)

    if args.json:
        payload = {
            "tool": "AIDraw-doctor",
            "version": "1.0",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "elapsed_sec": ctx["elapsed"],
            "readonly": True,
            "context": {"comfy_dir": ctx.get("comfy_dir"), "app_dir": ctx.get("app_dir"),
                        "server": ctx["server"], "vram_gb": ctx.get("vram_gb"),
                        "python": sys.version.split()[0], "platform": platform.platform()},
            "summary": rep.counts(),
            "exit_code": rep.exit_code(),
            "checks": rep.items,
            "net": ctx.get("net", {}),
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        print(text)
    else:
        text = render_text(rep, ctx)
        print(text)

    if args.report:
        err = write_report(args.report, text, rep, args)
        if err:
            print("\n[报告写入] %s" % err, file=sys.stderr)
            return 2
    return rep.exit_code()


def write_report(arg_path, text, rep, args):
    """只允许写进脚本所在目录；越界或已存在且未 --force 时拒绝。返回错误字符串或 None。"""
    p = arg_path if os.path.isabs(arg_path) else os.path.join(SCRIPT_DIR, arg_path)
    p = os.path.abspath(os.path.expandvars(os.path.expanduser(p)))
    base = os.path.abspath(SCRIPT_DIR)
    if p != base and not p.startswith(base + os.sep):
        return ("拒绝写入：--report 路径必须位于本脚本所在目录内（%s）。你给的是 %s。"
                "这是只读红线，请改成该目录下的文件名。" % (base, p))
    if os.path.isdir(p):
        return "拒绝写入：%s 是目录。" % p
    if os.path.exists(p) and not args.force:
        return "拒绝覆盖已存在的文件 %s（确认要覆盖请加 --force）。" % p
    payload = text
    if p.lower().endswith(".json"):
        payload = json.dumps({"checks": rep.items, "summary": rep.counts(),
                              "exit_code": rep.exit_code()}, ensure_ascii=False, indent=2)
    try:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload + "\n")
    except Exception as e:  # noqa: BLE001
        return "写入失败：%s" % e
    return None


if __name__ == "__main__":
    sys.exit(main())
