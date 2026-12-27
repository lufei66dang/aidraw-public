#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
download_models.py —— AIDraw 发售版模型下载器（底模 / LoRA）

安全设计（红线）：
  * 默认【只打印执行计划】：不下载、不写文件。必须显式加 --yes 才真下。
  * 断点续传：写到 <目标名>.part，请求带 Range；校验通过才改成正式文件名。
  * 下载完做 sha256 校验（清单里有基准时）；不一致就保留 .part 让你排查，绝不当成品。
  * 已存在且体积一致的文件直接跳过；可疑时只提示，不删除用户的文件。
  * 只用标准库（urllib + hashlib），不需要 pip 装任何东西。

用法：
  python download_models.py --list                     # 清单 + 本机现状（不联网下载）
  python download_models.py --check-only               # 只算 sha256 比对（读盘，不下载）
  python download_models.py --only Illustrious         # 演练：只打印这一项的计划
  python download_models.py --only Illustrious --yes   # 真的下这一项
  python download_models.py --yes                      # 下全部【必选】项
  python download_models.py --all --yes                # 连【可选】项一起下
  python download_models.py --dest D:\\ComfyUI --only AddMicroDetails --yes
  python download_models.py --only Stabilizer --civitai-token <APIKey> --yes

退出码：0 = 全部就绪/成功；1 = 有条目失败或被跳过；2 = 参数或环境致命错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_DEFAULT = os.path.join(SCRIPT_DIR, "模型清单.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AIDraw-ModelFetcher/1.0"
CHUNK = 256 * 1024
COMFY_CANDIDATES = [
    r"D:\ComfyUI", r"C:\ComfyUI",
    os.path.join(os.path.expanduser("~"), "ComfyUI"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "ComfyUI"),
    os.path.join(SCRIPT_DIR, "ComfyUI"),
]


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def hs(n):
    if n is None:
        return "?"
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or u == "TB":
            return ("%d B" % n) if u == "B" else "%.1f %s" % (n, u)
        n /= 1000
    return "?"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def load_manifest(path):
    if not os.path.isfile(path):
        print("[致命] 找不到模型清单：%s\n       与脚本放同目录，或用 --manifest 指定。" % path)
        sys.exit(2)
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        print("[致命] 模型清单解析失败：%s" % e)
        sys.exit(2)
    if not isinstance(d.get("models"), list) or not d["models"]:
        print("[致命] 模型清单里没有非空的 models 数组。")
        sys.exit(2)
    return d


def detect_comfy_root(cli_dest):
    if cli_dest:
        return os.path.abspath(os.path.expanduser(cli_dest)), "--dest 参数"
    env = os.environ.get("AIDRAW_COMFY_DIR")
    if env:
        return os.path.abspath(os.path.expandvars(env)), "环境变量 AIDRAW_COMFY_DIR"
    for c in COMFY_CANDIDATES:
        if not c:
            continue
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(c)))
        if os.path.isfile(os.path.join(p, "main.py")):
            return p, "自动探测"
    return None, None


# --------------------------------------------------------------------------- #
# 条目 → 落地路径
# --------------------------------------------------------------------------- #
def targets(m, root):
    """返回 [(完整路径, sha256基准, 期望体积)]，含各镜像声明的落地名。"""
    sub = (m.get("安装目录") or "models/checkpoints").replace("/", os.sep).replace("\\", os.sep)
    d = os.path.join(root, sub)
    res = [(os.path.join(d, m["文件名"]), (m.get("sha256") or "").strip().lower(), m.get("体积_字节"))]
    for c in m.get("镜像候选", []) or []:
        ln = c.get("落地文件名")
        if ln and ln != m["文件名"]:
            res.append((os.path.join(d, ln), (c.get("sha256") or m.get("sha256") or "").strip().lower(),
                        c.get("体积_字节")))
    return res


def status(m, root):
    """(state, path, sha基准, 实际体积)；state ∈ 就绪/已存在/体积可疑/缺失/未定位目录"""
    if not root:
        return "未定位目录", None, None, None
    for p, sha, size in targets(m, root):
        if os.path.isfile(p):
            got = os.path.getsize(p)
            if size and got == size:
                return "就绪", p, sha, got
            if not size:
                return "已存在", p, sha, got
            return "体积可疑", p, sha, got
    return "缺失", None, None, None


def mirrors(m):
    cands = [c for c in (m.get("镜像候选") or []) if c.get("url")]
    return sorted(cands, key=lambda c: c.get("priority", 99))


def pick(models, only, want_all):
    if not only:
        return list(models) if want_all else [m for m in models if m.get("是否必选", True)]
    keys = [k.strip().lower() for k in re.split(r"[,，;；]", only) if k.strip()]
    sel = []
    for m in models:
        hay = "%s %s %s" % (m.get("名称", ""), m.get("文件名", ""), m.get("类型", ""))
        if any(k in hay.lower() for k in keys):
            sel.append(m)
    return sel


# --------------------------------------------------------------------------- #
# 展示
# --------------------------------------------------------------------------- #
def print_list(models, root, root_src, total_bytes):
    print("模型清单：%s 条" % len(models))
    print("ComfyUI 根目录：%s%s" % (root or "未定位（先装 ComfyUI，或用 --dest 指定）",
                                   "（来源：%s）" % root_src if root_src else ""))
    print("-" * 100)
    for m in models:
        st, p, _sha, got = status(m, root)
        note = {"就绪": "已在位，体积一致", "已存在": "已在位（清单没给体积基准）",
                "体积可疑": "体积不符：本机 %s / 应为 %s" % (hs(got), hs(m.get("体积_字节"))),
                "缺失": "未安装", "未定位目录": "未检查"}[st]
        print("%s  %-30s %-10s %s" % (
            "必选" if m.get("是否必选", True) else "可选", m.get("名称", "?")[:30],
            m.get("类型", "?"), m.get("体积", "?")))
        print("      文件名：%s ｜ 放到：%s" % (m.get("文件名"), m.get("安装目录")))
        print("      本机状态：%s" % note)
        print("      sha256：%s ｜ 依据：%s" % ((m.get("sha256") or "无基准")[:20] + "…",
                                          str(m.get("校验依据", ""))[:56]))
        ms = mirrors(m)
        if ms:
            print("      镜像：%s" % " → ".join("%s" % (c.get("站点") or c.get("url"))[:34] for c in ms))
        else:
            print("      镜像：无可直连直链（需浏览器手动下载）")
        if m.get("触发词"):
            print("      触发词：%s ｜ 建议权重：%s" % (m["触发词"], m.get("推荐权重", "-")))
        print("      用途：%s" % str(m.get("用途", ""))[:110])
    print("-" * 100)
    print("必选合计：%s（不含 ComfyUI 本体与 torch 依赖 ≈5GB）" % hs(total_bytes))


def print_plan(rows, root):
    print("=" * 100)
    print("执行计划（演练模式：没有连接下载、没有写任何文件）")
    print("目标根目录：%s" % root)
    print("-" * 100)
    todo = 0
    for m, tp, st, ms, skip in rows:
        print("· %s  [%s]" % (m.get("名称"), m.get("类型")))
        print("    落地路径：%s" % (tp or "（按清单文件名推导失败）"))
        print("    现状：%s ｜ 期望 %s ｜ sha256 基准 %s" % (
            st, m.get("体积", "?"), ((m.get("sha256") or "")[:14] + "…") if m.get("sha256") else "无"))
        if ms:
            print("    镜像顺序：%s" % " → ".join("%d.%s" % (c.get("priority"),
                                                        (c.get("站点") or "")[:26]) for c in ms))
            print("    首选直链：%s" % ms[0]["url"][:110])
        else:
            print("    [!] 无直链：请让用户在浏览器下载后放进上面的落地路径（清单里的『原始页面』）。")
        if skip:
            print("    [将跳过] %s" % skip)
        else:
            todo += 1
    print("-" * 100)
    print("计划下载 %d 项。" % todo)
    if todo:
        print("确认要真下载，加上 --yes 重跑同样的命令。")
    print("=" * 100)


# --------------------------------------------------------------------------- #
# 下载
# --------------------------------------------------------------------------- #
def fetch(url, part, want_sha, want_size, token, retries):
    """返回 (True, 落地字节) 或 (False, 错误说明)。支持 Range 续传。"""
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            existing = os.path.getsize(part) if os.path.isfile(part) else 0
            headers = {"User-Agent": UA}
            if token and "civitai.com" in url:
                headers["Authorization"] = "Bearer %s" % token
            if existing:
                headers["Range"] = "bytes=%d-" % existing
            req = urllib.request.Request(url, headers=headers)
            resp = urllib.request.urlopen(req, timeout=30)
            code = getattr(resp, "status", 200) or 200
            if existing and code != 206:
                existing = 0                      # 服务端不支持断点，重来
            hdr = resp.headers.get("Content-Length")
            total = (existing + int(hdr)) if hdr else (want_size or 0)
            with open(part, "ab" if existing else "wb") as f:
                if existing:
                    f.seek(existing)
                got = existing
                t0 = time.time()
                beat = 0.0
                while True:
                    b = resp.read(CHUNK)
                    if not b:
                        break
                    f.write(b)
                    got += len(b)
                    now = time.time()
                    if now - beat >= 1.0:
                        beat = now
                        sp = (got - existing) / max(now - t0, .001)
                        pct = 100.0 * got / total if total else 0
                        eta = (total - got) / sp if sp > 0 and total else 0
                        sys.stdout.write("\r      %s / %s  %.1f%%  %.1f MB/s  约剩 %ds    " % (
                            hs(got), hs(total), pct, sp / 1e6, int(eta)))
                        sys.stdout.flush()
                sys.stdout.write("\r      下载完成 %-24s %s / %s\n" % ("", hs(got), hs(total)))
            if want_size and got != want_size:
                raise IOError("字节数不对：%s，应为 %s（.part 已保留，重跑可续传）" % (hs(got), hs(want_size)))
            if want_sha:
                digest = sha256_of(part)
                if digest.lower() != want_sha:
                    raise IOError("sha256 不一致：实际 %s / 基准 %s（.part 已保留，换镜像或重下）"
                                  % (digest, want_sha))
            return True, got, (bool(want_sha))
        except urllib.error.HTTPError as e:
            last_err = "HTTP %s %s" % (e.code, e.reason)
            if e.code in (401, 403):
                last_err += "（需要登录/token：civitai 登录后在 账号设置 → API Keys 生成，用 --civitai-token 传入）"
            if e.code in (404,):
                last_err += "（直链失效或仓库改名，换下一个镜像）"
            if e.code in (416,) and os.path.isfile(part):
                last_err += "（Range 越界：本地 .part 可能已完整或过大，删除该 .part 后重来）"
        except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
            last_err = "%s: %s" % (type(e).__name__, getattr(e, "reason", e))
        except (IOError, OSError) as e:
            last_err = "%s: %s" % (type(e).__name__, e)
        print("      [第%d次尝试失败] %s" % (attempt, last_err[:150]))
        if attempt < retries:
            time.sleep(min(2 * attempt, 6))
    return False, 0, last_err


def download_one(m, root, token, retries):
    ms = mirrors(m)
    sub = (m.get("安装目录") or "models/checkpoints").replace("/", os.sep)
    dirpath = os.path.join(root, sub)
    for c in ms:
        name = c.get("落地文件名") or m["文件名"]
        tp = os.path.join(dirpath, name)
        want_sha = (c.get("sha256") or ("" if c.get("落地文件名") else (m.get("sha256") or ""))).strip().lower()
        want_size = c.get("体积_字节") or (m.get("体积_字节") if not c.get("落地文件名") else None)
        os.makedirs(dirpath, exist_ok=True)
        part = tp + ".part"
        print("    尝试镜像：%s" % (c.get("站点") or c["url"])[:80])
        ok, got, info = fetch(c["url"], part, want_sha, want_size, token, retries)
        if ok:
            if os.path.exists(tp):
                print("      目标已存在，改名为 %s 保留（未删除）" % os.path.basename(tp + ".旧档"))
                os.replace(tp, tp + ".旧档")
            os.replace(part, tp)
            print("      [完成] %s（%s，%s）" % (name, hs(got), "sha256 已校验" if info else "无基准，仅体积校验"))
            return True
        if os.path.isfile(part):
            print("      保留半成品以便续传：%s" % os.path.basename(part))
        if "下一个" not in str(info):
            print("      换下一个镜像……")
    return False


def do_check(models, root):
    print("sha256 校验（只读盘，不下载）")
    bad = 0
    for m in models:
        st, p, sha, got = status(m, root)
        if st in ("缺失", "未定位目录"):
            print("[缺失] %s ｜ %s" % (m.get("文件名"), root or "目录未定位"))
            bad += 1
            continue
        want = (sha or m.get("sha256") or "").strip().lower()
        if not want:
            print("[无基准] %s（%s）跳过哈希比对" % (os.path.basename(p), hs(got)))
            continue
        t0 = time.time()
        digest = sha256_of(p)
        ok = digest.lower() == want
        print("[%s] %s ｜ %s ｜ 耗时 %.0fs" % ("一致" if ok else "不一致",
                                          os.path.basename(p), hs(got), time.time() - t0))
        print("       实际 %s" % digest)
        print("       基准 %s" % want)
        if not ok:
            bad += 1
    print("结论：%s" % ("全部一致" % "" if not bad else "%d 项有问题" % bad))
    return 0 if not bad else 1


# --------------------------------------------------------------------------- #
def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            if hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="AIDraw 模型下载器（默认只打印计划，不下载）")
    ap.add_argument("--manifest", default=MANIFEST_DEFAULT, help="模型清单路径")
    ap.add_argument("--list", action="store_true", help="列出清单与本机现状")
    ap.add_argument("--only", help="只处理指定条目（名称/文件名片段，逗号分隔）")
    ap.add_argument("--all", action="store_true", help="连『可选』条目一起处理")
    ap.add_argument("--yes", action="store_true", help="真的下载（不加只打印计划）")
    ap.add_argument("--check-only", action="store_true", help="只做 sha256 校验")
    ap.add_argument("--dest", help="ComfyUI 根目录（默认自动探测）")
    ap.add_argument("--civitai-token", default=os.environ.get("CIVITAI_TOKEN"),
                    help="civitai API Key（或环境变量 CIVITAI_TOKEN）")
    ap.add_argument("--retries", type=int, default=2, help="每个镜像重试次数（默认 2）")
    args = ap.parse_args(argv)

    d = load_manifest(args.manifest)
    models = d["models"]
    root, root_src = detect_comfy_root(args.dest)

    if args.list:
        print_list(models, root, root_src,
                   sum(m.get("体积_字节", 0) or 0 for m in models if m.get("是否必选", True)))
        if not args.only and not args.yes and not args.check_only:
            return 0

    sel = pick(models, args.only, args.all)
    if not sel:
        print("[致命] 没有条目匹配 --only %r；先跑 --list 看名称。" % args.only)
        return 2
    if not root:
        print("[致命] 没找到 ComfyUI 目录。先按 AGENTS-DEPLOY.md 阶段 2 装 ComfyUI，或用 --dest 指定。")
        return 2
    if not os.path.isfile(os.path.join(root, "main.py")):
        print("[警告] %s 里没有 main.py，可能不是 ComfyUI 根目录（继续，但请自行确认）。" % root)

    if args.check_only:
        return do_check(sel, root)

    rows = []
    print("匹配到 %d 个条目：%s" % (len(sel), "、".join(str(m.get("名称"))[:18] for m in sel)))
    if len(sel) > 1 and args.only:
        print("（--only 是子串匹配，命中多条；只要某一条时用更精确的名字，"
              "例如 --only Illustrious-XL-v2.0）")
    for m in sel:
        st, p, _sha, _got = status(m, root)
        ms = mirrors(m)
        tp = p or targets(m, root)[0][0]
        skip = None
        if st in ("就绪", "已存在"):
            skip = "已在位（要重下请先自己处理现有文件，本脚本不会覆盖删除）"
        elif not ms:
            skip = "无可用直链：%s" % str(m.get("原始页面", "见清单"))
        elif m.get("需要登录") and not args.civitai_token:
            skip = "需要登录/token（--civitai-token 传入，或浏览器手动下载）"
        rows.append((m, tp, st, ms, skip))

    print_plan(rows, root)
    todo = [r for r in rows if not r[4]]
    if not args.yes:
        print("")
        print("【未执行】以上只是计划，没有下载任何东西。")
        print("确认无误后加 --yes 执行；只想下某一项：--only 名称 --yes")
        return 0
    if not todo:
        print("\n没有需要下载的条目（都已就位或被跳过）。")
        return 0

    need = sum(m.get("体积_字节", 0) or 0 for m, *_ in todo)
    try:
        free = shutil.disk_usage(root).free
    except Exception:
        free = None
    print("\n开始下载 %d 项，合计约 %s；目标盘剩余 %s" % (len(todo), hs(need), hs(free)))
    if free is not None and free < need + 2 * 1000 ** 3:
        print("[致命] 磁盘空间不足（还要保留 2GB 余量）。清理磁盘或换 --dest 到更大的盘。")
        return 2

    ok = fail = 0
    for m, tp, st, ms, skip in todo:
        print("\n>>> %s（%s）" % (m.get("名称"), m.get("体积", "?")))
        if download_one(m, root, args.civitai_token, max(1, args.retries)):
            ok += 1
        else:
            fail += 1
            print("    [失败] %s —— 处置见 AGENTS-DEPLOY.md 阶段 7 表 R-08（下载中断/换镜像/token）。"
                  % m.get("文件名"))
    print("\n结果：成功 %d，失败 %d。" % (ok, fail))
    print("下一步：python doctor.py --verify-model 复核，然后按 AGENTS-DEPLOY.md 阶段 5/6 接通并冒烟测试。")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
