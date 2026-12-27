# -*- coding: utf-8 -*-
"""AI 绘图工作台（公开发售版）—— 直连你自己电脑上 ComfyUI 的生图客户端
只有一种模式：正向 / 反向提示词完全由你自己填写 + 提示词预设追加 + LoRA 叠加清单的触发词组成。
所有图片、预设、LoRA 档案都留在本机，程序不联网、不上传任何内容。

目录约定（全部相对程序所在目录，装到任何电脑、任何盘符都能跑）：
    settings.json                可选配置：ComfyUI 安装目录、服务地址（缺失时自动探测）
    data\\presets.json           提示词预设库
    data\\character_loras.json   角色 LoRA 档案
    data\\style_loras.json       风格 LoRA 档案
    data\\preset_groups.json     提示词预设组
    出图\\                       生成的图片落在这里
    _lora归档\\                  删除 LoRA 时的回收目录（可随时移回，不硬删）
"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import threading, time, json, os, subprocess, sys, random, shutil, traceback, re, queue, contextlib
import urllib.request, urllib.error

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except Exception:
    HAS_DND = False

# ==================== 可移植路径（发售版）：程序所在目录为根，不写死任何绝对路径 ====================
def _base_dir():
    """程序根目录：打包成 EXE 后取 exe 所在目录，源码运行取本脚本所在目录。
    数据、出图、归档都挂在它下面，所以整个文件夹可以随便复制到任何电脑、任何盘符。"""
    if getattr(sys, "frozen", False):
        try:
            return os.path.dirname(os.path.abspath(sys.executable))
        except Exception:
            return os.path.abspath(os.getcwd())
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.path.abspath(os.getcwd())


BASE_DIR = _base_dir()
DATA_DIR = os.path.join(BASE_DIR, "data")
DRAW_DIR = os.path.join(BASE_DIR, "出图")           # 出图落盘目录（原写死到某张桌面，现在跟随程序）
LORA_ARCHIVE_DIR = os.path.join(BASE_DIR, "_lora归档")   # 删除 LoRA 不硬删：移入这里，随时可移回
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
CHAR_LORA_FILE = os.path.join(DATA_DIR, "character_loras.json")
STYLE_LORA_FILE = os.path.join(DATA_DIR, "style_loras.json")
PRESET_FILE = os.path.join(DATA_DIR, "presets.json")
PRESET_GROUPS_FILE = os.path.join(DATA_DIR, "preset_groups.json")   # 提示词预设组：第一页各行预设 + 叠加清单 + 手打词，运行时读写磁盘

DEFAULT_SERVER = "http://127.0.0.1:8188"
# 没配 settings.json 时按顺序探测这些位置，取第一个「里面有 main.py」的目录当 ComfyUI 安装目录
COMFY_DIR_CANDIDATES = (
    r"D:\ComfyUI",
    r"C:\ComfyUI",
    os.path.join(os.path.expanduser("~"), "ComfyUI"),
    os.path.join(os.environ.get("LOCALAPPDATA") or "", "Programs", "ComfyUI"),
    os.path.join(BASE_DIR, "ComfyUI"),
)
COMFY_NOT_CONFIGURED_HINT = ("没有检测到本地的 ComfyUI。装好 ComfyUI 后，二选一告诉我它在哪："
                             "① 在程序目录新建 settings.json，内容 {\"comfy_dir\": \"C:\\你的路径\\ComfyUI\"}；"
                             "② 或设置环境变量 AIDRAW_COMFY_DIR。改完重启程序即可。")


def _load_settings():
    """读 settings.json（在程序根目录）。文件缺失 / 读不了 / 不是 JSON 对象 → {}，绝不抛异常。"""
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _detect_comfy_dir(settings=None):
    """按 settings.comfy_dir → 环境变量 AIDRAW_COMFY_DIR → 候选清单的顺序找 ComfyUI 安装目录。
    判定标准是目录里有 main.py；全都找不到返回 None（界面照常启动，由界面负责友好提示）。"""
    settings = settings if isinstance(settings, dict) else {}
    out = []
    raw_cfg = settings.get("comfy_dir")
    if isinstance(raw_cfg, str):
        if not raw_cfg.strip():
            # settings.json 里显式写了空的 comfy_dir = 用户不想自动探测（换机器、排查问题时用），按未配置处理
            return None
        out.append(raw_cfg.strip())
    env = os.environ.get("AIDRAW_COMFY_DIR")
    if env and env.strip():
        out.append(env.strip())
    out.extend(COMFY_DIR_CANDIDATES)
    for d in out:
        try:
            if d and os.path.isfile(os.path.join(d, "main.py")):
                return d
        except Exception:
            continue
    return None


def _resolve_server(settings=None):
    """ComfyUI 服务地址：环境变量 AIDRAW_SERVER > settings.server > 默认 127.0.0.1:8188。"""
    settings = settings if isinstance(settings, dict) else {}
    env = os.environ.get("AIDRAW_SERVER")
    if env and env.strip():
        return env.strip().rstrip("/")
    raw_cfg = settings.get("server")
    if isinstance(raw_cfg, str) and raw_cfg.strip():
        return raw_cfg.strip().rstrip("/")
    return DEFAULT_SERVER


def _ensure_dirs():
    """尽力建好数据 / 出图 / 归档目录；只读介质（U 盘、Program Files）建不了也不崩，交给各功能自己处理。"""
    for d in (DATA_DIR, DRAW_DIR, LORA_ARCHIVE_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass


APP_VERSION = "1.1.1"        # 界面标题栏会带上它；改完数据或界面重新打包时同步改这里，客户报障时好对上构建
SETTINGS = _load_settings()
COMFY_DIR = _detect_comfy_dir(SETTINGS)        # 探测不到 = None
COMFY_READY = COMFY_DIR is not None
# settings.json 里填了 comfy_dir 但那个目录里没有 main.py（写错 / 挪走了）：程序不罢工，
# 继续按候选位置自动探测；这里记下「用户填的那个没生效」，界面要把它说出来。
_cfg_dir = SETTINGS.get("comfy_dir")
COMFY_SETTINGS_INVALID = (isinstance(_cfg_dir, str) and bool(_cfg_dir.strip())
                          and COMFY_DIR != _cfg_dir.strip())
SERVER = _resolve_server(SETTINGS)
# COMFY_DIR 为 None 时下面三个目录指向一个必定不存在的占位路径：列目录自然为空、判断自然为假，不会拼出非法路径
_UNSET_COMFY = os.path.join(BASE_DIR, "_未配置ComfyUI")
CHECKPOINTS_DIR = os.path.join(COMFY_DIR, "models", "checkpoints") if COMFY_DIR else _UNSET_COMFY
LORAS_DIR = os.path.join(COMFY_DIR, "models", "loras") if COMFY_DIR else _UNSET_COMFY
OUTPUT_DIR = os.path.join(COMFY_DIR, "output") if COMFY_DIR else _UNSET_COMFY
_ensure_dirs()
# 预设组行（第 1 行预设上方）：只读下拉宽度（字符）。标签 + 下拉 + 「存为组」按钮 + 计数在 740 最小宽度下要 ≤ 696 px
PRESET_GROUP_COMBO_WIDTH = 22
# 组数据 → 套用步骤的纯函数在这里，不依赖界面，便于测试
# 提示词预设分组（第一页加号行下拉的显示顺序，固定分组全在这里、数量不写死）；未知分组原样排在已知分组之后
# 这里是固定分组的唯一来源（管理页筛选 / 编辑区分组框都从这里取）；数量不写死，你自己的分组照常可用
# 「场景·背景」是同模块替换的模块（在 PRESET_MODULES 里），系数 0.85
# 「光影·氛围」也是同模块替换（一套图只用一种光），系数走默认 0.70
# 「人数」限制画面里有几个人（一个人 / 两个人 / 多人 / 没有人物 …），也是同模块替换，系数 0.0（人数词不加权）
PRESET_GROUPS = ["动作·常规", "表情·常规", "衣物·常服", "上衣·常规",
                 "下装·常规", "鞋子·常规", "配饰·常规", "视角·镜头",
                 "体型", "场景·背景", "光影·氛围", "人数", "消除·负向"]
PRESET_MAX_ROWS = 8          # 第一页提示词预设行上限（含第 1 行）
PRESET_COMBO_WIDTH = 30      # 预设下拉宽度（字符）：第 1 行与额外行统一。2026-12-06 每行前面加了分类下拉后，34 时并排区要 702 px > 740 最小宽度下可用的 696 px，降到 30（并排区 646 px）
PRESET_CATEGORY_WIDTH = 5    # 每行预设下拉前面的「分类」只读窄下拉宽度（字符）：显示当前分类，下拉列表里是全称
PRESET_CATEGORY_ALL = "全部"  # 分类下拉第一项 = 不筛（预设下拉照旧列全部）
# 分类下拉的选项（顺序即显示顺序）与「分类 → 模块」；整套衣物的模块名是「整套」。自定义分组不属于任何分类，只在「全部」里出现
PRESET_CATEGORY_OPTIONS = ("全部", "动作", "表情", "整套衣物", "上衣", "下装", "鞋子", "配饰", "视角", "体型", "场景", "光影", "人数", "消除")
PRESET_CATEGORY_MODULE = {"动作": "动作", "表情": "表情", "整套衣物": "整套", "上衣": "上衣", "下装": "下装",
                          "鞋子": "鞋子", "配饰": "配饰", "视角": "视角", "体型": "体型", "场景": "场景",
                          "光影": "光影", "人数": "人数",
                          "消除": "消除"}
# 提示词预设优先级（第一页预设行的小下拉）：选中的预设词按档位「加固定增量再封顶」，与有没有选角色 LoRA 无关。
# 2026-12-06 热修复：旧规则是所有标签一律乘系数（强 = ×1.3），预设库里 46% 的标签本来就带手写权重，
# 乘完 1.3–1.82、画质词 / 人物词也被放大 → 出图发灰发糊。新规则只抬作者已经标了 >1.0 的关键标签：
#   档位 = (下拉文案, 增量 b, 封顶)；普通 → b = 0（一律不加权）；强（默认）→ b = 0.20、封顶 1.40；最强 → b = 0.35、封顶 1.55。
#   增量按预设分组的模块系数 f 打折（PRESET_GROUP_FACTOR），表头词（PRESET_HEADER_TAGS）永远不加权。
PRESET_PRIORITY_OPTIONS = [("普通", 0.0, 1.0), ("强（推荐）", 0.20, 1.40), ("最强", 0.35, 1.55)]
PRESET_PRIORITY_DEFAULT = 1          # 默认「强（推荐）」
# 模块系数 f：按预设 group 取；缺 group / 自定义分组 → 0.70；消除·负向 / 人数 0.0（永远不加权）
PRESET_GROUP_FACTOR = {"衣物·常服": 1.0, "上衣·常规": 1.0, "下装·常规": 1.0, "鞋子·常规": 1.0,
                       "配饰·常规": 1.0, "动作·常规": 0.85, "表情·常规": 0.60,
                       "视角·镜头": 0.85, "体型": 0.70, "场景·背景": 0.85, "光影·氛围": 0.70,
                       "人数": 0.0, "消除·负向": 0.0}
PRESET_GROUP_FACTOR_DEFAULT = 0.70
# 表头词：画质 / 人物底线词，不加分、永远不加权（`(solo:1.2)` 输出裸词 solo）。
# 集合里存的是与 _bare_tag_key 相同的归一键（小写、去空格；_bare_tag_key 定义在后面，这里同规则内联）。
PRESET_HEADER_TAGS = frozenset(k.lower().replace(" ", "") for k in (
    "masterpiece", "best quality", "highres", "absurdres", "ultra detailed",
    "1girl", "1boy", "solo", "mature female", "full body"))
MGMT_FILTER_ALL = "全部"     # 管理页「分组」筛选下拉的第一项 = 不筛
# ---- 槽位模型（2026-12-06）：加号行每一行记住自己加进提示词框的词；改选 / 删行 / 被替换时撤回，同模块只留一个（PRESET_MODULES；配饰 / 体型 / 消除可同选） ----
# 分组 → 模块：动作 / 表情 / 整套 / 上衣 / 下装 / 鞋子 / 视角 / 体型 / 配饰 / 场景 / 人数 / 消除（「衣物」= 整套，「上衣 / 下装 / 鞋子」= 单品）；其它 / 自定义 → "其他:<分组>"
_PRESET_MODULE_BY_GROUP = {"动作·常规": "动作", "表情·常规": "表情", "衣物·常服": "整套",
                           "上衣·常规": "上衣", "下装·常规": "下装", "鞋子·常规": "鞋子",
                           "配饰·常规": "配饰", "视角·镜头": "视角", "体型": "体型",
                           "场景·背景": "场景", "光影·氛围": "光影", "人数": "人数", "消除·负向": "消除"}
PRESET_MODULE_LABEL = {"动作": "动作", "表情": "表情", "整套": "整套衣物", "上衣": "上衣", "下装": "下装", "鞋子": "鞋子",
                       "视角": "视角", "体型": "体型", "配饰": "配饰", "场景": "场景", "光影": "光影", "人数": "人数", "消除": "消除"}
# 「同模块只留一个」的模块：换选后一行时另一行撤回并清空（场景：卧室和海边只留一个；人数：只有一人 / 两个女 / 三个女 …只留一个）。
# 配饰 / 体型 / 消除不做同模块替换、可以同选（围巾和帽子可以同选；体型改为可叠加：「娇小」和「高挑」互不顶掉）
PRESET_MODULES = ("动作", "表情", "整套", "上衣", "下装", "鞋子", "视角", "场景", "光影", "人数")
PRESET_CLOTHING_MODULES = ("整套", "上衣", "下装", "鞋子")   # 衣物类模块：整套 ↔ 单品互斥；选了动作 / 视角预设后不带姿势 / 构图词
PRESET_POSE_MODULES = ("动作", "视角")                      # 持有这些模块的行存在时，衣物预设不带姿势 / 构图词
# 姿势与构图词表（小写）。比较时忽略大小写、空格和下划线：looking_at_viewer 与 looking at viewer 算同一个词。
PRESET_POSE_VIEW_TAGS = frozenset((
    "standing", "sitting", "kneeling", "lying", "on back", "on stomach", "on all fours", "squatting",
    "crouching", "walking", "running", "bending over", "leaning forward", "standing on one leg",
    "crossed legs", "legs up", "full body", "cowboy shot", "upper body", "lower body", "portrait",
    "close-up", "face", "head out of frame", "feet out of frame", "looking at viewer", "looking away",
    "looking back", "looking up", "looking down", "looking at another", "from above", "from below",
    "from behind", "from side", "from front", "three-quarter view", "side profile", "dutch angle",
    "wide shot", "wide angle", "fisheye", "panoramic", "pov", "first-person view"))


def _preset_group(p):
    """预设所属分组：优先 group 字段（空格写法归一到已知值）；没写 group 的旧数据按名字前缀推断：
    「常服 · 」→ 衣物·常服，其余 → 动作·常规。未知分组原样返回，不报错、也不会被塞进上面的固定清单。"""
    g = str((p or {}).get("group") or "").strip()
    if g:
        for k in PRESET_GROUPS:
            if g.replace(" ", "") == k:
                return k
        return g
    name = str((p or {}).get("name") or "")
    if name.startswith("常服 · "):
        return "衣物·常服"
    return "动作·常规"


def _preset_label(group, name):
    """下拉显示文案：「动作 · 常规 叉腰挺身」；名字带「常服 · 」这类前缀时去掉前缀（只影响显示）。"""
    short = str(name or "")
    for pre in ("常服 · ",):
        if short.startswith(pre):
            short = short[len(pre):]
            break
    g = str(group or "")
    if "·" in g:
        a, b = g.split("·", 1)
        g = "%s · %s" % (a.strip(), b.strip())
    return ("%s %s" % (g, short)).strip()
# 启动时的「最基础提示词」：只放画质底线词，不注入任何角色 / 风格 / 动作描述。
# 正反向提示词后续由用户自己在框里按需添加；程序不自动追加，避免画风被预置词带偏。
BASE_POSITIVE = "masterpiece, best quality, 1girl, solo, full body"
BASE_NEGATIVE = "lowres, worst quality, low quality, bad anatomy, bad hands, text, watermark"
DEFAULT_NEGATIVE = BASE_NEGATIVE

SIZES = {"1024 x 1024（方形）": (1024, 1024),
         "832 x 1216（竖屏）": (832, 1216),
         "1216 x 832（横屏）": (1216, 832)}

SAMPLERS = ["euler_ancestral", "euler", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_sde",
            "dpmpp_3m_sde", "ddim", "uni_pc", "heun", "dpm_2"]

SCHEDULERS = ["normal", "karras", "exponential", "sgm_uniform", "simple", "ddim_uniform"]

NO_CHAR_LORA = "（不用角色 LoRA）"
NO_IMPORT_LORA = "（不用导入 LoRA）"

BG = "#ffffff"
FG = "#1a1a1a"
GRAY = "#888888"
LINE = "#d8d8d8"
ACCENT = "#111111"


def _dict_items(items):
    """档案列表的兜底：只留字典条目。用户手改 JSON 漏了花括号 / 多写一行注释，
    最多是那条不生效，不能让整屏界面起不来。"""
    return [x for x in (items or []) if isinstance(x, dict)]


def _field(x, key):
    """读档案条目的字符串字段：缺字段 / None / 写成数字以外的怪东西 → 空串。
    只影响读，不写回文件，所以不会给用户的档案塞进多余字段。"""
    v = x.get(key) if isinstance(x, dict) else None
    return v if isinstance(v, str) else ""


def load_json_file(path, key):
    """按 外部文件 > EXE 内嵌 > EXE 同目录 的顺序读 JSON 列表。
    文件能解析且含目标键时就返回（空列表也照常返回）——否则把档案删光后，
    重启会回退到 EXE 内嵌副本，已删条目会「复活」。只有文件缺失/解析失败才继续找下一份。"""
    candidates = [path]
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and isinstance(meipass, str) and meipass:
        # 打进 EXE 的那份副本可能在 _MEIPASS 根，也可能在 _MEIPASS\data，两个位置都认
        name = os.path.basename(path)
        candidates.append(os.path.join(meipass, name))
        candidates.append(os.path.join(meipass, "data", name))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),
                                   os.path.basename(path)))
    for p in candidates:
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and key in data:
                items = data.get(key)
                return items if isinstance(items, list) else []
        except Exception:
            continue
    return None


def load_character_loras():
    """游戏角色 LoRA 档案：外部 JSON > EXE 内嵌 > EXE 同目录。
    条目字段：file / char / en / game / trigger / base / weight / note，外加可选的 suppress
    （「要压制的旧词」：这个 LoRA 自带的服装 / 表情 / 姿势标签，逗号分隔；缺这个键当空处理）。
    文件缺失 / 顶层不是对象 / loras 不是列表 / 条目不是对象 → 一律当空档案，界面照常起来。"""
    return _dict_items(load_json_file(CHAR_LORA_FILE, "loras"))


_WEIGHTED_TAG_RE = re.compile(r"^\((.*)\s*:\s*([0-9]*\.?[0-9]+)\)$")


def _fmt_weight(w):
    """权重保留两位小数并去掉多余的 0：1.56 → "1.56"，1.3 → "1.3"，1.0 → "1"。"""
    return ("%.2f" % w).rstrip("0").rstrip(".")


def _weighted_tag(tag, weight):
    """【兼容旧调用】单标签不再乘系数：weight == 1.0 / None → 原样；其它数值倍率（旧版 ×1.3 / ×1.5）→ 同样原样
    （乘系数规则已废弃，不能让任何旧调用路径把画质词 / 人物词放大）。预设词的正式入口是
    _weighted_preset_tags / _weighted_preset_positive（要按整条预设判断裸词加不加分）。"""
    return str(tag or "").strip()


def _tag_key(tag):
    """去重键：小写、去空格。`(smile:1.2)` 与 `smile` 算不同（suppress 词内部去重用，与旧行为一致）。"""
    return str(tag or "").lower().replace(" ", "")


def _bare_tag_key(tag):
    """裸标签键：`(xxx:1.2)` 当作和 `xxx` 相同；小写、去空格。提示词正 / 负向追加、suppress 比较都用它去重。"""
    t = str(tag or "").strip()
    m = _WEIGHTED_TAG_RE.match(t)
    t = m.group(1).strip() if m else t
    return t.lower().replace(" ", "")


def _suppress_tags(text):
    """把一条档案的 suppress 字段（逗号分隔的英文标签，可含空格）切成标签列表：去空、去重（忽略大小写与空格）。"""
    out, seen = [], set()
    for t in re.split(r"[,，;；\n]+", str(text or "")):
        t = t.strip()
        if t and _tag_key(t) not in seen:
            seen.add(_tag_key(t))
            out.append(t)
    return out


# LoRA 拆分（2026-12-06）：角色 LoRA 档案条目可选字段 parts = {"outfit": "逗号分隔", "age": "逗号分隔"}
#   outfit = 换衣服时压制的旧词（持有衣物类模块预设时进负向）；age = 切换年龄风格时压制的旧词（持有体型模块预设时进负向）。
#   身份相关的词（角色名 / 发色 / 瞳色等）不做字段、永远不进负向。
LORA_PARTS_KEYS = ("outfit", "age")


def _lora_parts(entry):
    """角色 LoRA 档案条目的 parts：缺字段 / 不是字典 / 子键不是字符串 → 当空处理；只留有文字的 outfit / age。
    （parts 里其它子键这里不读，保存时原样保留。）"""
    p = (entry or {}).get("parts")
    out = {}
    if isinstance(p, dict):
        for k in LORA_PARTS_KEYS:
            v = p.get(k)
            if isinstance(v, str) and v.strip():
                out[k] = v
    return out


def _lora_parts_text(parts):
    """parts 在档案列表里的显示文案：「服装:xxx  年龄风格:yyy」；没有 → 空串（列表行不加空标记）。"""
    parts = parts if isinstance(parts, dict) else {}
    return "  ".join("%s:%s" % (lbl, parts[k]) for k, lbl in (("outfit", "服装"), ("age", "年龄风格")) if parts.get(k))


def _merge_negative_with_parts(neg, pos, tags):
    """LoRA 拆分词（parts.outfit / parts.age）并入负向：与 _merge_negative_with_suppress 同一套接法 / 去重，
    但多一条「裸标签出现在最终正向词里的不加」——这里对整个正向词比（用户点名要的衣服不能被压掉）。"""
    keys = {_bare_tag_key(t) for t in App._split_tags(pos)}
    return _merge_negative_with_suppress(neg, [t for t in tags if _bare_tag_key(t) not in keys])


def _preset_group_factor(p):
    """模块系数 f：按预设 group 查 PRESET_GROUP_FACTOR；缺 group / 自定义分组 → 0.70。"""
    g = str((p or {}).get("group") or "").strip().replace(" ", "")
    return PRESET_GROUP_FACTOR.get(g, PRESET_GROUP_FACTOR_DEFAULT)


def _priority_params(tier):
    """档位 → (增量 b, 封顶)。tier = PRESET_PRIORITY_OPTIONS 的下标；越界 / None / 旧倍率 → 普通档（不加权）。"""
    _, b, cap = PRESET_PRIORITY_OPTIONS[_priority_index(tier)]
    return float(b), float(cap)


def _weighted_preset_tags(p, tier, factor=None):
    """一条预设的 positive 按优先级加权后的标签列表（第一页追加与第 2 页批量共用这一个函数）。
    * 普通档（增量 b = 0）→ 全部标签原样；
    * 表头词（PRESET_HEADER_TAGS）→ 永远不加权，`(solo:1.2)` 输出裸词 solo；
    * 标签带权重且 > 1.0 → 新权重 = min(封顶, 原权重 + b × f)，两位小数去尾零；
    * 标签带权重且 = 1.0 → 当裸词处理（作者刻意标的中性，不加分）；< 1.0 → 原权重原样保留（作者刻意压低的词）；
    * 裸标签：这条预设「没有任何 >1.0 的带权标签」（纯清单型）→ 加 `(标签: 1.0 + b × f)`；
            「有 >1.0 的带权标签」（混合型）→ 保持裸词不加权（作者原意是次要描述）；
    * f = 模块系数（缺省按预设 group 取）；含空格的标签整体处理，不产生嵌套括号；
      花括号 / 反斜杠 / 嵌套括号等非常规写法：一律原文保留（不加权、不包），不会崩。
    注意：不做去重（去重由调用方按已有文字算，保留先出现的）。"""
    text = str((p or {}).get("positive") or "")
    tags = App._split_tags(text)
    b, cap = _priority_params(tier)
    if b <= 0 or not tags:
        return list(tags)
    f = _preset_group_factor(p) if factor is None else float(factor)
    inc = b * f
    if inc <= 0:                 # 模块系数 0（消除·负向：永远不加权）→ 全部原样，连 (x:1) 这种空权重也不包
        return list(tags)
    has_gt = False
    parsed = []
    for t in tags:
        m = _WEIGHTED_TAG_RE.match(t)
        inner, w = (m.group(1).strip(), float(m.group(2))) if m else (t, None)
        parsed.append((t, inner, w))
        if w is not None and w > 1.0:
            has_gt = True
    out = []
    for t, inner, w in parsed:
        odd = any(c in inner for c in "(){}\\")       # 非常规写法：嵌套括号 / 花括号 / 反斜杠 → 一律原文保留，不碰
        if odd:
            out.append(t)
        elif _bare_tag_key(inner) in PRESET_HEADER_TAGS:
            out.append(inner)                       # 表头词：不加权，`(solo:1.2)` → solo
        elif w is not None and w > 1.0:
            out.append("(%s:%s)" % (inner, _fmt_weight(min(cap, w + inc))))
        elif w is not None and w < 1.0:
            out.append(t)                           # 作者刻意压低的词：原权重原样保留，不加分
        elif not has_gt:
            out.append("(%s:%s)" % (inner, _fmt_weight(min(cap, 1.0 + inc))))   # 纯清单型：裸词 / (x:1.0) 加权
        else:
            out.append(inner)                      # 混合型：裸词 / (x:1.0) 不加权
    return out


def _priority_index(tier):
    """档位下标归一：第一页 preset_weight() / 快照 preset_w 给的是整数 0/1/2。
    旧版快照里的 preset_w 是倍率（浮点 1.0 / 1.3 / 1.5）——乘系数规则已废弃，浮点一律按普通档 0（不加权），
    不能再用旧倍率放大任何标签；None / 越界 / 垃圾值同样按 0。"""
    if isinstance(tier, bool) or not isinstance(tier, int):
        return 0
    return tier if 0 <= tier < len(PRESET_PRIORITY_OPTIONS) else 0


def _weighted_preset_positive(p, tier):
    """第 2 页批量出图用：一条预设的 positive 按优先级加权后的文本，与第一页走同一个 _weighted_preset_tags。
    tier = 档位下标（第一页 preset_weight() / 快照 preset_w）；旧快照里的数值倍率（1.0 / 1.3 / 1.5）→ 不加权。"""
    return ", ".join(_weighted_preset_tags(p, _priority_index(tier)))


def _merge_negative_with_suppress(neg, suppress_tags):
    """生成时把 LoRA 档案的 suppress 词追加到实际发给 ComfyUI 的负向词末尾。
    * neg 原文一字不动（界面负向词框里的文字不在这里改），新词只接在末尾；
    * 已有负向词里有的不再加（忽略大小写与空格；`(xxx:1.2)` 当作和 `xxx` 相同）；
    * 末尾是逗号 / 分号：直接接；没有要压制的词 → 原样返回 (neg, [])。
    返回 (合并后的负向词, 实际追加的词列表)。"""
    neg = str(neg or "").rstrip()
    existing = {_bare_tag_key(t) for t in App._split_tags(neg)}
    new, seen = [], set()
    for t in suppress_tags:
        k = _tag_key(t)
        bk = _bare_tag_key(t)
        if k in seen or bk in existing:
            continue
        seen.add(k)
        existing.add(bk)
        new.append(t)
    if not new:
        return neg, []
    if not neg:
        return ", ".join(new), new
    if neg[-1] in ",;":
        joined = neg + " " + ", ".join(new)
    elif neg[-1] in "，；":
        joined = neg + ", ".join(new)
    else:
        joined = neg + ", " + ", ".join(new)
    return joined, new


# ---------- 槽位模型的纯函数 ----------
def _preset_module(group):
    """预设分组 → 模块名：动作 / 表情 / 整套 / 上衣 / 下装 / 鞋子 / 视角 / 体型 / 配饰 / 场景 / 人数 / 消除；其它 / 自定义分组 → "其他:<分组>"（空分组 → "其他:"）。"""
    g = str(group or "").strip().replace(" ", "")
    return _PRESET_MODULE_BY_GROUP.get(g, "其他:" + g)


def _pose_key(tag):
    """姿势 / 构图词表的比较键：裸标签键（小写、去空格、去权重写法）再去掉下划线。"""
    return _bare_tag_key(tag).replace("_", "")


_POSE_VIEW_KEYS = frozenset(k.replace(" ", "") for k in PRESET_POSE_VIEW_TAGS)


def _is_pose_view_tag(tag):
    """裸标签在姿势 / 构图词表（PRESET_POSE_VIEW_TAGS）里。"""
    return _pose_key(tag) in _POSE_VIEW_KEYS


_SEP_AFTER_TAG_RE = re.compile(r", |,|，|;|；")
_SEP_BEFORE_TAG_RE = re.compile(r"(, |,|，|; |;|；)$")


def _tag_remove_once(text, tag, hint=None):
    """从 text 里删掉 tag 的一次完整出现，返回 (新文本, 是否删了)；其余字符（含空格、换行、中文标点）原样保留。
    * 标签前面紧跟分隔符（`, ` `,` `，` `;` `；`），后面是分隔符 / 换行 / 结尾 → 删「分隔符 + 标签」；
    * 标签在行首（文本开头或换行之后），后面是分隔符 / 换行 / 结尾 → 删「标签 + 后面一个分隔符」（后面的换行保留）；
    * 匹配不上 → 原样返回、不算删。只认完整匹配（大小写、权重写法都一样）：用户改过的词不动。
    * 出现多次时取离 hint（当初插入的位置）最近的那一处；没给 hint 取第一处。"""
    text, tag = str(text or ""), str(tag or "")
    if not text or not tag or not tag.strip() or "\n" in tag:
        return text, False
    cands = []
    i = text.find(tag)
    while i >= 0:
        j = i + len(tag)
        rest = text[j:]
        m = _SEP_AFTER_TAG_RE.match(rest)
        sep_after = m.group(0) if m else ""
        after_ok = bool(sep_after) or rest[:1] == "\n" or j == len(text)
        if i == 0 or text[i - 1] == "\n":
            if after_ok:
                cands.append((i, j + len(sep_after), i))
        else:
            m = _SEP_BEFORE_TAG_RE.search(text[:i])
            if m and after_ok:
                cands.append((i - len(m.group(0)), j, i))
        i = text.find(tag, i + 1)
    if not cands:
        return text, False
    if hint is not None:
        cands.sort(key=lambda c: abs(c[2] - hint))        # 稳定排序：距离相同取先出现的
    a, b, _s = cands[0]
    return text[:a] + text[b:], True


def _preset_drop_tags(p):
    """预设的可选字段 drop（「选中时拿掉的词」，逗号分隔，2026-12-06 人数预设用）→ 标签列表。
    缺字段 / 不是字符串 / 全是空 → []；去空、按裸标签键去重（`solo` 与 `(solo:1.2)` 算同一个，忽略大小写与空格），保留先出现的写法。
    用途：选中这条预设期间，先从正向提示词框里拿掉这些词（基础词里的 solo 和「两个女」互相打架），撤回时补回。"""
    src = (p or {}).get("drop")
    if not isinstance(src, str):
        return []
    out, seen = [], set()
    for t in re.split(r"[,，;；\n]+", src):
        t = t.strip()
        k = _bare_tag_key(t)
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(t)
    return out


def _drop_tags_from_text(text, tags):
    """从提示词正文 text 里拿掉 tags 里每个标签的一次出现，返回 (新文本, [(归一键, 实际拿掉的那段原文), ...])。
    * 按裸标签键找（_bare_tag_key）：`(solo:1.2)` 这种带权重的形式也算 solo；只认完整标签（_split_tags 切出来的），
      删法沿用 _tag_remove_once（其余字符原样保留）；出现多次只拿掉第一处；
    * text 里没有的词不记；tags 为空 / 一个都没找到 → 原样返回、空列表。"""
    cur = str(text or "")
    out = []
    for t in tags:
        k = _bare_tag_key(t)
        if not k:
            continue
        raw = next((x for x in App._split_tags(cur) if _bare_tag_key(x) == k), None)
        if raw is None:
            continue
        new, hit = _tag_remove_once(cur, raw)
        if hit:
            out.append((k, raw))
            cur = new
    return cur, out


def load_style_loras():
    """风格 LoRA 目录（中文显示名/触发词/推荐权重）：外部 JSON > EXE 内嵌 > EXE 同目录；坏数据当空档案。"""
    return _dict_items(load_json_file(STYLE_LORA_FILE, "styles"))


def load_presets():
    """提示词预设：外部 JSON > EXE 内嵌 > EXE 同目录；文件缺失或坏数据当空库（不是错误，是全新用户的初始状态）。"""
    return _dict_items(load_json_file(PRESET_FILE, "presets"))


def _read_presets_raw(path=None):
    """写库前读原文件，返回顶层 dict（保留 version / 说明 等字段，presets 里只留 dict 条目）。
    文件不存在 → {}；文件存在但解析失败 / 不是 JSON 对象 → 视为损坏：先把原文件按字节原样复制成
    同目录的 presets_损坏_YYYYMMDD_HHMMSS.json 再返回 {}；presets 字段有但不是列表 → 同样先备份，
    其它能解析出来的顶层字段照常保留、presets 按 [] 处理。备份失败则抛异常，调用方不得继续覆盖写。"""
    path = path or PRESET_FILE
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = None
    if isinstance(raw, dict):
        if "presets" in raw and not isinstance(raw["presets"], list):
            print("预设库 presets 字段不是列表，原文件已原样备份到：%s" % _backup_corrupt_file(path))
            raw = dict(raw)
            raw["presets"] = []
        elif "presets" in raw:
            raw["presets"] = [p for p in raw["presets"] if isinstance(p, dict)]
        return raw
    print("预设库文件损坏，已原样备份到：%s" % _backup_corrupt_file(path))
    return {}


def _backup_corrupt_file(path):
    """损坏的预设库原样备份：<名>_损坏_YYYYMMDD_HHMMSS.json（同目录，重名加序号）。失败抛异常。"""
    folder = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = os.path.join(folder, "%s_损坏_%s.json" % (stem, stamp))
    n = 2
    while os.path.exists(bak):
        bak = os.path.join(folder, "%s_损坏_%s_%d.json" % (stem, stamp, n))
        n += 1
    try:
        shutil.copy2(path, bak)
    except Exception as e:
        raise RuntimeError("预设库文件损坏，且备份到 %s 失败：%s" % (bak, e)) from e
    return bak


def _write_presets_raw(presets, path=None, raw=None):
    """整库原子写回：同目录临时文件 + os.replace，失败抛异常且不留半截的临时文件。
    输出格式与原写法一致：UTF-8 无 BOM、CRLF、indent=2、ensure_ascii=False、末尾无换行。
    raw = 已读好的顶层 dict（调用方已读过原文件时传入，避免损坏文件被重复备份）；没传就自己读。"""
    path = path or PRESET_FILE
    if raw is None:
        raw = _read_presets_raw(path)
    raw = dict(raw)
    raw["presets"] = presets
    folder = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        pass
    tmp = os.path.join(folder, ".%s.tmp" % os.path.basename(path))
    try:
        with open(tmp, "w", encoding="utf-8") as f:   # 文本模式在 Windows 上写 CRLF，与原写法一致
            json.dump(raw, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        raise RuntimeError("写入 %s 失败：%s" % (os.path.basename(path), e)) from e
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


# ---------- 提示词预设组：存取与纯函数（不依赖界面，便于测试） ----------
def _read_groups_raw(path=None, backup=True, info=None):
    """写组文件前读原文件，返回顶层 dict（保留 version / 说明 等字段，groups 里只留 dict 条目）。
    文件不存在 → {}；文件存在但解析失败 / 不是 JSON 对象 → 视为损坏：backup=True（写入前）先把原文件按字节原样复制成
    同目录的 preset_groups_损坏_YYYYMMDD_HHMMSS.json 再返回 {}；groups 字段有但不是列表 → 同样先备份，
    其它能解析出来的顶层字段照常保留、groups 按 [] 处理。备份失败则抛异常，调用方不得继续覆盖写。
    backup=False 仅供启动读取用：不备份、不改动坏文件（下次写入前再另存）。
    info = 调用方给的 dict（可不给）：遇到损坏文件记 info["corrupt"] = True；另存了坏文件再记 info["backup"] = 另存路径。
    调用方据此在状态条上用中文提示（打包后是无控制台的窗口程序，print 没人看得到）。"""
    path = path or PRESET_GROUPS_FILE
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = None
    if info is None:
        info = {}
    if isinstance(raw, dict):
        if "groups" in raw and not isinstance(raw["groups"], list):
            info["corrupt"] = True
            if backup:
                info["backup"] = _backup_corrupt_file(path)
            raw = dict(raw)
            raw["groups"] = []
        elif "groups" in raw:
            raw["groups"] = [g for g in raw["groups"] if isinstance(g, dict)]
        return raw
    info["corrupt"] = True
    if backup:
        info["backup"] = _backup_corrupt_file(path)
    return {}   # 启动读取（backup=False）不备份，坏文件原样留着等下一次写入前另存


def _write_groups_raw(groups, path=None, raw=None):
    """预设组整库原子写回：同目录临时文件 + os.replace，失败抛异常且不留半截的临时文件。
    输出格式与预设库一致：UTF-8 无 BOM、CRLF、indent=2、ensure_ascii=False、末尾无换行。
    raw = 已读好的顶层 dict（调用方已读过原文件时传入，避免损坏文件被重复备份 / 被静默覆盖）；没传就自己读。"""
    path = path or PRESET_GROUPS_FILE
    if raw is None:
        raw = _read_groups_raw(path)
    raw = dict(raw)
    raw["version"] = 1
    raw.setdefault("说明", "提示词预设组：第一页各行预设 + 叠加清单 + 手打词。由程序维护，手动编辑请保持 JSON 格式。")
    raw["groups"] = groups
    folder = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        pass
    tmp = os.path.join(folder, ".%s.tmp" % os.path.basename(path))
    try:
        with open(tmp, "w", encoding="utf-8") as f:   # 文本模式在 Windows 上写 CRLF
            json.dump(raw, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        raise RuntimeError("写入 %s 失败：%s" % (os.path.basename(path), e)) from e
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def load_preset_groups(info=None):
    """启动时读预设组：文件不存在 → []（不报错、不自动建文件）；损坏 → []（不在启动时备份，备份推迟到下一次写入前）。
    info（可不给）= 调用方给的 dict：读到损坏文件时记 info["corrupt"] = True，界面据此在状态条上中文提示一次。
    每组都过一遍 _group_clean：没有 name 的组、stack / presets 缺字段的组直接补齐或丢弃，
    免得用户手改过的 JSON 让第五页列表在启动时就 KeyError（原版这里不过清洗，缺 name 会崩）。"""
    try:
        items = _read_groups_raw(backup=False, info=info).get("groups")
    except Exception:
        return []
    if not isinstance(items, list):
        return []
    return [g for g in (_group_clean(x) for x in items) if g]


GROUPS_FILE_CORRUPT_HINT = "预设组文件损坏，已暂时按 0 组处理；下次存组时会把坏文件另存，不会直接覆盖"


def _groups_backup_note(info):
    """写组 / 导出时另存了损坏副本（_read_groups_raw 记在 info["backup"]）→ 返回追加在成功提示后面的中文说明；没有 → ""。"""
    bak = (info or {}).get("backup")
    return " · 原来的预设组文件已损坏，坏文件已另存为 %s" % os.path.basename(bak) if bak else ""


def _group_clean_stack(items):
    """组里叠加清单（stack）的清洗（纯函数）：导入合并 / 套用前过一遍，手改过的 JSON 缺字段也不会让 _stack_text / 生成时 KeyError。
    非 dict 的条目丢弃；缺 file 的条目丢弃；其余补齐：kind 缺 → "lora"、weight 缺或不是数字 → 0.8、
    label 缺 → file 的主文件名、trigger / escape 缺 → "" / False。返回新列表，不改动传入的。"""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        file = str(it.get("file") or "").strip()
        if not file:
            continue
        try:
            weight = float(it["weight"]) if isinstance(it.get("weight"), str) else it.get("weight")
        except ValueError:
            weight = None
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            weight = 0.8
        out.append({"kind": str(it.get("kind") or "").strip() or "lora",
                    "file": file,
                    "label": str(it.get("label") or "").strip() or os.path.splitext(os.path.basename(file))[0],
                    "weight": weight,
                    "trigger": str(it.get("trigger") or ""),
                    "escape": bool(it.get("escape", False))})
    return out


def _group_clean(group):
    """清洗一个预设组（纯函数）：返回新的 dict；不是 dict 或没有 name → None（导入时丢弃）。
    stack 过 _group_clean_stack；presets 里缺 name 的条目丢弃；extra_pos / extra_neg 缺 → ""。
    导入合并和套用前都过一遍，手改过的 JSON 不至于套用到一半出错、界面清场一半。"""
    if not isinstance(group, dict):
        return None
    name = str(group.get("name") or "").strip()
    if not name:
        return None
    g = dict(group)
    g["name"] = name
    g["presets"] = [dict(it) for it in (g.get("presets") or [])
                    if isinstance(it, dict) and str(it.get("name") or "").strip()]
    g["stack"] = _group_clean_stack(g.get("stack"))
    g["extra_pos"] = str(g.get("extra_pos") or "")
    g["extra_neg"] = str(g.get("extra_neg") or "")
    return g


def _group_category_name(group):
    """预设分组 → 第一页分类下拉的文案：分组 → 模块（_PRESET_MODULE_BY_GROUP）→ 分类文案（PRESET_CATEGORY_MODULE 的键）。
    自定义分组不属于任何分类 → 「全部」。"""
    module = _PRESET_MODULE_BY_GROUP.get(str(group or "").strip().replace(" ", ""))
    for cat, m in PRESET_CATEGORY_MODULE.items():
        if m == module:
            return cat
    return PRESET_CATEGORY_ALL


def _group_strip_extra(text, slots, key="pos"):
    """存组时算「手打词」：提示词框全文 text 去掉各预设行贡献的标签。slots = 各行 slot 的列表（按行顺序）；
    key = "pos"（正向框）/ "neg"（反向框）：每个 slot 用它记的 key 标签和 key_ins 的插入位置提示。
    只删各 slot 记录的那一次完整出现（_tag_remove_once），其余字符原样保留。返回去掉后的全文。"""
    cur = str(text or "")
    for s in slots:
        tags = list((s or {}).get(key) or [])
        ins = (s or {}).get(key + "_ins")
        hint = len(ins[0]) if ins else None
        for t in tags:
            cur, _hit = _tag_remove_once(cur, t, hint)
    return cur


def _group_plan_steps(group, preset_map):
    """组数据 → 套用步骤（纯函数，不碰界面）。返回 (steps, missing_names, overflow)：
    steps = [(预设 dict, 档位 tier, 分类文案)]，按存时行顺序，只含库里还找得到的预设（按 name 查 preset_map）；
    missing_names = 库里已不存在的预设名；overflow = 去掉已不存在的之后仍超过 PRESET_MAX_ROWS 条（只套用前 PRESET_MAX_ROWS 条）。"""
    steps, missing = [], []
    for item in (group or {}).get("presets") or []:
        name = str((item or {}).get("name") or "")
        p = preset_map.get(name)
        if p is None:
            missing.append(name)
            continue
        tier = item.get("tier")
        tier = tier if isinstance(tier, int) and not isinstance(tier, bool) and 0 <= tier < len(PRESET_PRIORITY_OPTIONS) else 0
        steps.append((p, tier, _group_category_name(_preset_group(p))))
    return steps[:PRESET_MAX_ROWS], missing, len(steps) > PRESET_MAX_ROWS


def _group_detail_text(group, preset_map, lora_files=None):
    """第五页详情（只读）文本：各预设「分类 · 预设名 [档位]」逐行、各 LoRA「label · 权重」逐行、手打词正 / 反向字数。
    preset_map 用来标注「已不存在」；lora_files = loras 目录现有文件集合（给了才标注缺文件）。"""
    g = group or {}
    lines = ["预设 %d 条：" % len(g.get("presets") or [])]
    for item in g.get("presets") or []:
        name = str((item or {}).get("name") or "")
        p = preset_map.get(name)
        tier = item.get("tier")
        tname = PRESET_PRIORITY_OPTIONS[tier][0] if isinstance(tier, int) and 0 <= tier < len(PRESET_PRIORITY_OPTIONS) else "普通"
        if p is None:
            lines.append("  ✗ %s  [档位 %s]  （库里已不存在）" % (name, tname))
        else:
            lines.append("  %s · %s  [档位 %s]" % (_group_category_name(_preset_group(p)), name, tname))
    lines.append("LoRA %d 个：" % len(g.get("stack") or []))
    for it in g.get("stack") or []:
        tag = {"char": "角色", "style": "风格", "import": "导入"}.get(it.get("kind"), str(it.get("kind")))
        mark = ""
        if lora_files is not None and it.get("file") and it["file"] not in lora_files:
            mark = "  （文件不在目录里）"
        lines.append("  [%s] %s · 权重%s%s" % (tag, it.get("label"), it.get("weight"), mark))
    lines.append("手打词：正向 %d 字 · 反向 %d 字" % (len(str(g.get("extra_pos") or "")), len(str(g.get("extra_neg") or ""))))
    lines.append("存组时预设优先级档位：%s · 创建于 %s" % (
        PRESET_PRIORITY_OPTIONS[g["tier"]][0] if isinstance(g.get("tier"), int) and 0 <= g["tier"] < len(PRESET_PRIORITY_OPTIONS) else "普通",
        g.get("created") or "（未知）"))
    return "\n".join(lines)


def parse_preset_md(text):
    """解析批量预设 MD，返回预设列表 [{name, positive, negative, group?}]。
    格式：## 预设名 / 分组：xxx（可选）/ 正向：... / 负向：...（可省略）"""
    presets = []
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## "):
            if cur and cur.get("name"):
                presets.append(cur)
            cur = {"name": s[3:].strip(), "positive": "", "negative": ""}
            continue
        if cur is None:
            continue
        m = re.match(r"^(分组|正向|负向)\s*[:：]\s*(.*)$", s)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if key == "正向":
            cur["positive"] = val
        elif key == "负向":
            cur["negative"] = val
        elif val:
            cur["group"] = val
    if cur and cur.get("name"):
        presets.append(cur)
    return presets


def _preset_items_from_data(data):
    """把任意 JSON 结构统一抽成 [(name, positive, negative, group), ...]（group 没有时为 ""）。
    兼容 {presets:[...]} / {styles:[...]} / 数组 / 单条风格卡 / 单条预设卡。"""
    if isinstance(data, list):
        out = []
        for it in data:
            out.extend(_preset_items_from_data(it))
        return out
    if not isinstance(data, dict):
        return []
    for key in ("presets", "styles"):
        if isinstance(data.get(key), list):
            nested = _preset_items_from_data(data[key])
            if nested:
                return nested
    name = str(data.get("name") or data.get("style_name") or data.get("title") or "").strip()
    pos = data.get("positive") or ""
    neg = data.get("negative") or ""
    if isinstance(pos, list):
        pos = ", ".join(str(x) for x in pos)
    if isinstance(neg, list):
        neg = ", ".join(str(x) for x in neg)
    pos, neg = str(pos).strip(), str(neg).strip()
    group = str(data.get("group") or "").strip()
    # 正反向全空的卡（含旧版误导入的空壳风格卡）一律不收
    if name and (pos or neg):
        item = (name, pos, neg, group)
        d = ", ".join(_preset_drop_tags(data))     # 带 drop 的预设（人数）：第 5 个元素带上，导入后 drop 不丢；没有 → 还是 4 元组（旧行为）
        return [item + (d,)] if d else [item]
    return []


def parse_import_file(path):
    """统一导入解析：.md / .json 一律当「提示词预设」读取，不再区分风格卡。
    返回 [(name, positive, negative, group), ...]。"""
    text = open(path, "r", encoding="utf-8").read()
    if path.lower().endswith(".md"):
        items = []
        for p in parse_preset_md(text):
            name = (p.get("name") or "").strip()
            pos = (p.get("positive") or "").strip()
            neg = (p.get("negative") or "").strip()
            group = (p.get("group") or "").strip()
            if name and (pos or neg):
                items.append((name, pos, neg, group))
        if not items:
            # MD 里包着 JSON 代码块的旧格式也兼容
            m = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
            if m:
                block = m.group(1).strip()
                if block.startswith(("{", "[")):
                    items = _preset_items_from_data(json.loads(block))
        return items
    return _preset_items_from_data(json.loads(text))




def merge_tags(*chunks, drop=()):
    """合并逗号分隔的提示词，去空、去重，并按 drop 剔除指定词。"""
    drop_keys = {str(d).strip().lower() for d in drop if str(d).strip()}
    out, seen = [], set()
    for chunk in chunks:
        for t in str(chunk or "").split(","):
            t = t.strip()
            if not t:
                continue
            k = t.lower()
            if k in drop_keys or k in seen:
                continue
            seen.add(k)
            out.append(t)
    return ", ".join(out)


def _server_port():
    """从 SERVER 里取端口号（取不到按 8188），自动启动 ComfyUI 时传给 --port。"""
    m = re.search(r":(\d+)", SERVER or "")
    return m.group(1) if m else "8188"


def comfy_connection_hint():
    """连不上出图服务时的中文提示：已配置就报出目录和地址，没配置就直接给配置方法。"""
    if COMFY_READY:
        return ("无法连接本地 ComfyUI。\n安装目录：%s\n服务地址：%s\n"
                "请先启动 ComfyUI；若目录不对，把 settings.json 里的 comfy_dir 改成你的实际安装路径后重启程序。"
                % (COMFY_DIR, SERVER))
    return COMFY_NOT_CONFIGURED_HINT + "\n服务地址：%s" % SERVER


def _open_dir(path, title="目录"):
    """在资源管理器里打开目录。目录还不存在时给中文提示，不抛异常
    （打包后是无控制台的窗口程序，异常冒到 Tk 回调里用户只会看到「点了没反应」）。"""
    try:
        if not path or not os.path.isdir(path):
            messagebox.showinfo(title, "这个目录还不存在：\n%s" % (path or "（未配置）"))
            return False
        os.startfile(path)
        return True
    except Exception as e:
        messagebox.showerror("打不开目录", "打开 %s 失败：%s" % (path, e))
        return False


def _subtitle_text():
    """标题下面那行副标题：把当前真正在用的 ComfyUI 目录写出来；
    settings.json 里填的路径没生效时要说明，别让用户以为已经改对了。"""
    if COMFY_READY:
        if COMFY_SETTINGS_INVALID:
            return "settings.json 里的 comfy_dir 无效，已自动改用：%s · 图片只存在你自己电脑" % COMFY_DIR
        return "本地 ComfyUI：%s · 图片只存在你自己电脑" % COMFY_DIR
    return "还没检测到本地 ComfyUI · 配置方法见程序目录的 settings.json"


def server_alive():
    try:
        urllib.request.urlopen(SERVER + "/system_stats", timeout=2)
        return True
    except Exception:
        return False


def start_comfy():
    """用 ComfyUI 自带的环境把服务拉起来；没检测到安装目录就返回 False，不抛异常。"""
    if not COMFY_DIR:
        return False
    python = os.path.join(COMFY_DIR, "venv", "Scripts", "python.exe")
    if not os.path.exists(python):
        return False
    try:
        subprocess.Popen([python, "main.py", "--port", _server_port()], cwd=COMFY_DIR,
                         creationflags=0x08000000,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def list_checkpoints():
    if not os.path.isdir(CHECKPOINTS_DIR):
        return []
    return sorted(f for f in os.listdir(CHECKPOINTS_DIR)
                  if f.endswith((".safetensors", ".ckpt")))


def list_loras():
    """ComfyUI loras 目录里的权重文件：.safetensors / .ckpt 都算（与导入、管理口径一致）。"""
    if not os.path.isdir(LORAS_DIR):
        return []
    return sorted(f for f in os.listdir(LORAS_DIR)
                   if f.lower().endswith((".safetensors", ".ckpt"))
                   and os.path.isfile(os.path.join(LORAS_DIR, f)))


def http_json(url, data=None, timeout=600):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _label(parent, text, gray=False):
    return tk.Label(parent, text=text, bg=BG, fg=GRAY if gray else FG,
                    font=("Microsoft YaHei UI", 10))


def _entry(parent, var, width=8):
    return tk.Entry(parent, textvariable=var, width=width, bg=BG, fg=FG,
                    relief="solid", bd=1, highlightthickness=0,
                    font=("Microsoft YaHei UI", 10))


def _set_text(widget, text, lock=False):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", text)
    if lock:
        widget.configure(state="disabled")


class App:
    # 第二页与第一页同构：两页操作互相独立，靠 _use_ctx 临时换一整套同名控件引用
    _CTX_ATTRS = ("pos", "neg", "_preset_rows",
                  "preset_var", "preset_combo", "preset_cat_var", "preset_cat_combo",
                  "preset_search_var", "preset_search_entry", "preset_search_count",
                  "preset_weight_var", "preset_weight_combo", "preset_add_btn", "preset_more",
                  "preset_group_var", "preset_group_combo", "preset_group_count", "preset_count",
                  "lora_stack", "stack_list",
                  "clora_var", "clora", "lora_var", "lora", "lora_w_var",
                  "ilora_var", "ilora", "ilora_w_var", "ilora_trig_var",
                  "ckpt_var", "size_var", "sampler_var", "sched_var",
                  "steps_var", "cfg_var", "denoise_var", "seed_var")

    def __init__(self, root):
        self.root = root
        root.title("AIDraw · AI 绘图工作台 v" + APP_VERSION)
        root.configure(bg=BG)
        root.geometry("900x1300")   # 加了 LoRA 叠加清单行后加高，画布区不被挤压
        root.minsize(820, 1000); self._setup_brand(root)   # 品牌标志：窗口 / 任务栏图标（实现见文件末尾 _setup_brand）

        self.char_loras = load_character_loras()
        self.clora_map = {"%s · %s" % (_field(x, "game"), _field(x, "char")): x for x in self.char_loras}
        self.style_loras = load_style_loras()
        self.slora_map = {_field(x, "name"): x for x in self.style_loras}
        self.presets = load_presets()
        self.preset_map = {_field(p, "name"): p for p in self.presets}
        # 提示词预设组：第一页各行预设 + 叠加清单 + 手打词存成一套，选中即拆开填回各行
        _ginfo = {}
        self.preset_groups = load_preset_groups(_ginfo)
        # 启动时组文件损坏 → 记下中文提示，等状态条建好（见下方 self.status）用 after 延后提示一次
        self._groups_startup_note = GROUPS_FILE_CORRUPT_HINT if _ginfo.get("corrupt") else ""
        # 写组 / 导出时另存了损坏副本 → 调用方在成功提示后面追加一句说明（_take_groups_backup_note 取走）
        self._groups_backup_note = ""
        self.pending_presets = []
        # 线程安全 UI 队列：后台线程只入队，主线程定时取出执行
        self._ui_q = queue.Queue()
        # LoRA 叠加清单：三个下拉选中即加入这里，可无限叠加；列表顺序 = 生效顺序；每项自带权重/触发词
        self.lora_stack = []
        root.after(80, self._pump_ui)

        tk.Label(root, text="AIDraw · AI 绘图工作台", bg=BG, fg=FG,
                 image=(self._logo_img or ""), compound="left", font=("Microsoft YaHei UI", 16)).pack(pady=(10, 0))
        tk.Label(root, text=_subtitle_text() + " · 版本 v" + APP_VERSION,
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(pady=(2, 8))

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self.nb = nb

        page1 = tk.Frame(nb, bg=BG)
        nb.add(page1, text=" 单张生成 ")
        page2 = tk.Frame(nb, bg=BG)
        nb.add(page2, text=" 连续生成 ")
        page3 = tk.Frame(nb, bg=BG)
        nb.add(page3, text=" 批量归档 ")
        # 2026-12-06 页面重排：第 4 页只剩 LoRA 档案；预设的单条管理 + 预设组管理都归到第 5 页「提示词管理」
        page4 = tk.Frame(nb, bg=BG)
        nb.add(page4, text=" LoRA 档案 ")
        page5 = tk.Frame(nb, bg=BG)
        nb.add(page5, text=" 提示词管理 ")

        body = page1

        # ============================ 预设组行（2026-12-06）============================
        # 第 1 行预设的 Frame 先建好并 pack，预设组行用 before=pr 插在它上面（tkinter 的 before= 要求参照控件已 pack）
        pr = tk.Frame(body, bg=BG)
        pr.pack(fill="x", pady=(2, 0))
        # 预设组行：第 1 行预设上方单独一行。下拉首项空 = 未选；选中即拆开填回各行 + 清单 + 手打词。
        # 「存为组」把当前各行预设 + 叠加清单 + 手打词存成一组（删除 / 改名 / 导出导入在第五页）；这一行不设删除按钮
        pgr = tk.Frame(body, bg=BG)
        pgr.pack(fill="x", pady=(2, 0), before=pr)
        _label(pgr, "预设组").pack(side="left")
        self.preset_group_var = tk.StringVar(value="")
        self.preset_group_combo = ttk.Combobox(pgr, textvariable=self.preset_group_var, state="readonly",
                                               values=[""], width=PRESET_GROUP_COMBO_WIDTH)
        self.preset_group_combo.pack(side="left", padx=(6, 4))
        self.preset_group_combo.bind("<<ComboboxSelected>>", lambda e: self._preset_group_apply())
        tk.Button(pgr, text="存为组", command=self._preset_group_save,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=5, pady=1).pack(side="left", padx=(0, 8))
        self.preset_group_count = tk.Label(pgr, text="", bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        self.preset_group_count.pack(side="left")

        # 预设搜索行（2026-12-06 第三阶段）：关键词只过滤本页各行预设下拉的候选；名字 / 分组 / 正反向正文，
        # 空格分词须全部命中；搜索生效时不受旁边分类下拉限制，清空恢复分类规则。「匹配 N 条」= 全库命中条数。
        sr = tk.Frame(body, bg=BG)
        sr.pack(fill="x", pady=(2, 0), before=pr)
        _label(sr, "搜索预设").pack(side="left")
        self.preset_search_var = tk.StringVar()
        self.preset_search_entry = _entry(sr, self.preset_search_var, 20)
        self.preset_search_entry.pack(side="left", padx=(6, 8))
        self.preset_search_var.trace_add("write", lambda *a: self._preset_search_refresh())
        self.preset_search_count = tk.Label(sr, text="", bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        self.preset_search_count.pack(side="left")

        _label(pr, "提示词预设").pack(side="left")
        # 每行预设下拉前面的「分类」只读窄下拉（只存内存、每行独立）：选了某分类，本行预设下拉只列该模块的预设
        self.preset_cat_var = tk.StringVar(value=PRESET_CATEGORY_ALL)
        self.preset_cat_combo = ttk.Combobox(pr, textvariable=self.preset_cat_var, state="readonly",
                                             values=list(PRESET_CATEGORY_OPTIONS), width=PRESET_CATEGORY_WIDTH)
        self.preset_cat_combo.pack(side="left", padx=(6, 2))
        self.preset_cat_combo.bind("<<ComboboxSelected>>", lambda e: self._preset_row_set_category(self._preset_rows[0]))
        self.preset_var = tk.StringVar()
        self.preset_combo = ttk.Combobox(pr, textvariable=self.preset_var, state="readonly",
                                         values=[], width=PRESET_COMBO_WIDTH)
        self.preset_combo.pack(side="left", padx=(4, 4))
        self.preset_combo.bind("<<ComboboxSelected>>", lambda e: self._apply_preset())
        self._preset_choices = []          # [(显示文案, 预设dict), ...]：显示→预设按索引映射，不靠字符串反查
        # 每行的 slot（槽位）= 这一行加进提示词框的词的记录；None = 这一行还没加过词（槽位模型，2026-12-06）
        # cat_var / cat_combo = 这一行的分类下拉；choices = 这一行预设下拉当前的候选（分类=全部 时就是 _preset_choices 本身）
        self._preset_rows = [{"frame": pr, "var": self.preset_var, "combo": self.preset_combo, "btn": None, "slot": None,
                             "cat_var": self.preset_cat_var, "cat_combo": self.preset_cat_combo, "choices": None,
                             "search_var": self.preset_search_var}]
        self.preset_add_btn = tk.Button(pr, text="＋", command=self._preset_row_add,
                                        bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                        font=("Microsoft YaHei UI", 9), cursor="hand2",
                                        padx=5, pady=1)
        self.preset_add_btn.pack(side="left", padx=(0, 8))
        # 多出的行放这个独立 Frame：紧跟预设行 pack，后面的控件整体下移，互不压住
        self.preset_more = tk.Frame(body, bg=BG)
        self.preset_more.pack(fill="x", pady=(0, 2), after=pr)
        # 预设优先级：选中的预设词按这个档位加权（普通 = 不加权）；默认「强（推荐）」。
        # 放不下预设行（加上要超出 740 最小宽度下第 1 页可用的 696 px），所以单独放一行并配说明，排在额外预设行之后。
        # 2026-12-06：数字已不是乘数（新规则是按模块加固定增量再封顶），下拉文案去掉数字，宽度 7 → 10 按新文案调。
        # 2026-12-06 页面重排：第 1 行只留「保存」；「新建 / 删除 / 导入」归第五页「提示词管理 › 单条预设」。
        pwr = tk.Frame(body, bg=BG)
        pwr.pack(fill="x", pady=(0, 2), after=self.preset_more)
        _label(pwr, "预设优先级").pack(side="left")
        self.preset_weight_var = tk.StringVar(value=PRESET_PRIORITY_OPTIONS[PRESET_PRIORITY_DEFAULT][0])
        self.preset_weight_combo = ttk.Combobox(pwr, textvariable=self.preset_weight_var, state="readonly",
                                                values=[t for t, _b, _cap in PRESET_PRIORITY_OPTIONS], width=10)
        self.preset_weight_combo.pack(side="left", padx=(6, 8))
        self.preset_weight_combo.current(PRESET_PRIORITY_DEFAULT)
        tk.Label(pwr, text="选中的预设词按此优先级加权（只抬关键标签，画质词 / 人物词不加权）", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        for _text, _cmd in (("保存", self._save_preset),):
            tk.Button(pr, text=_text, command=_cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=5, pady=1).pack(side="left", padx=(0, 4))
        self.preset_count = tk.Label(pr, text="%d 条" % len(self.presets),
                                     bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        self.preset_count.pack(side="left", padx=(4, 0))
        self._sync_preset_choices()
        self._preset_group_refresh()
        tk.Label(body, text="提示词预设（动作 / 表情 / 衣物）：任一行选中即追加到正向词末尾，反向词原样追加。",
                 bg=BG, fg=GRAY, anchor="w", justify="left", font=("Microsoft YaHei UI", 9)).pack(fill="x")
        tk.Label(body, text="所有 .json / .md 文件（含直接拖进窗口）一律导入到「提示词预设」；LoRA(.safetensors/.ckpt) 仍复制进 ComfyUI。",
                 bg=BG, fg=GRAY, anchor="w", justify="left", font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=(0, 4))

        # ============ 提示词 ============
        _label(body, "正向提示词（选预设会按优先级加权后追加到末尾，不覆盖已有内容）").pack(anchor="w")
        self.pos = tk.Text(body, height=4, bg=BG, fg=FG, wrap="word",
                           relief="solid", bd=1, highlightthickness=0,
                           font=("Microsoft YaHei UI", 9), padx=8, pady=6)
        self.pos.pack(fill="x", pady=(4, 8))
        self.pos.insert("1.0", BASE_POSITIVE)
        # 用户亲手把正向框删空 → 预设行重置（_pos_on_key）。只绑键盘事件、不绑 <<Modified>>：程序自己改框不发按键事件
        self.pos.bind("<KeyRelease>", self._pos_on_key)

        _label(body, "反向提示词").pack(anchor="w")
        self.neg = tk.Text(body, height=2, bg=BG, fg=GRAY, wrap="word",
                           relief="solid", bd=1, highlightthickness=0,
                           font=("Microsoft YaHei UI", 9), padx=8, pady=6)
        self.neg.pack(fill="x", pady=(4, 8))
        self.neg.insert("1.0", BASE_NEGATIVE)

        # ============ 参数 ============
        r1 = tk.Frame(body, bg=BG); r1.pack(fill="x", pady=3)
        _label(r1, "模型").pack(side="left")
        self.ckpt_var = tk.StringVar()
        ckpts = list_checkpoints()
        self.ckpt = ttk.Combobox(r1, textvariable=self.ckpt_var, state="readonly",
                                 values=ckpts, width=26)
        self.ckpt.pack(side="left", padx=(6, 16))
        if ckpts:
            self.ckpt.current(0)
        _label(r1, "尺寸").pack(side="left")
        self.size_var = tk.StringVar(value="832 x 1216（竖屏）")
        self.size = ttk.Combobox(r1, textvariable=self.size_var, state="readonly",
                                 values=list(SIZES.keys()), width=15)
        self.size.pack(side="left", padx=(6, 0))

        r2 = tk.Frame(body, bg=BG); r2.pack(fill="x", pady=3)
        _label(r2, "采样器").pack(side="left")
        self.sampler_var = tk.StringVar(value="euler_ancestral")
        self.sampler = ttk.Combobox(r2, textvariable=self.sampler_var, state="readonly",
                                    values=SAMPLERS, width=15)
        self.sampler.pack(side="left", padx=(6, 16))
        _label(r2, "调度器").pack(side="left")
        self.sched_var = tk.StringVar(value="normal")
        self.sched = ttk.Combobox(r2, textvariable=self.sched_var, state="readonly",
                                  values=SCHEDULERS, width=14)
        self.sched.pack(side="left", padx=(6, 0))

        r3 = tk.Frame(body, bg=BG); r3.pack(fill="x", pady=3)
        _label(r3, "步数").pack(side="left")
        self.steps_var = tk.StringVar(value="28")
        self.steps = _entry(r3, self.steps_var, 6); self.steps.pack(side="left", padx=(6, 16))
        _label(r3, "CFG").pack(side="left")
        self.cfg_var = tk.StringVar(value="6.0")
        self.cfg = _entry(r3, self.cfg_var, 6); self.cfg.pack(side="left", padx=(6, 16))
        _label(r3, "去噪").pack(side="left")
        self.denoise_var = tk.StringVar(value="1.0")
        self.denoise = _entry(r3, self.denoise_var, 6); self.denoise.pack(side="left", padx=(6, 0))

        r4 = tk.Frame(body, bg=BG); r4.pack(fill="x", pady=3)
        _label(r4, "种子(留空=随机)").pack(side="left")
        self.seed_var = tk.StringVar(value="")
        self.seed = _entry(r4, self.seed_var, 14); self.seed.pack(side="left", padx=(6, 0))

        r5 = tk.Frame(body, bg=BG); r5.pack(fill="x", pady=3)
        _label(r5, "角色LoRA").pack(side="left")
        self.clora_var = tk.StringVar()
        self.clora = ttk.Combobox(r5, textvariable=self.clora_var, state="readonly",
                                  values=[NO_CHAR_LORA] + list(self.clora_map.keys()), width=30)
        self.clora.current(0)
        self.clora.pack(side="left", padx=(6, 10))
        self.clora.bind("<<ComboboxSelected>>", lambda e: self._on_clora_change())
        tk.Label(r5, text="选中即加入叠加清单 · 可多选 · 触发词进正向词 · 旧词自动进负向词", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")

        r6 = tk.Frame(body, bg=BG); r6.pack(fill="x", pady=3)
        _label(r6, "风格LoRA").pack(side="left")
        self.lora_var = tk.StringVar()
        lora_values = self._style_lora_values()
        self.lora = ttk.Combobox(r6, textvariable=self.lora_var, state="readonly",
                                 values=lora_values, width=30)
        self.lora.current(0)
        self.lora.pack(side="left", padx=(6, 10))
        self.lora.bind("<<ComboboxSelected>>", lambda e: self._on_slora_change())
        _label(r6, "权重").pack(side="left")
        self.lora_w_var = tk.StringVar(value="1.0")
        self.lora_w = _entry(r6, self.lora_w_var, 6); self.lora_w.pack(side="left", padx=(6, 10))
        tk.Button(r6, text="导入LoRA", command=self._import_lora_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=1).pack(side="left")
        tk.Button(r6, text="LoRA管理", command=self._lora_manager_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=1).pack(side="left", padx=(6, 0))

        r7 = tk.Frame(body, bg=BG); r7.pack(fill="x", pady=3)
        _label(r7, "导入LoRA").pack(side="left")
        self.ilora_var = tk.StringVar()
        self.ilora = ttk.Combobox(r7, textvariable=self.ilora_var, state="readonly",
                                  values=self._import_lora_values(), width=30)
        self.ilora.current(0)
        self.ilora.pack(side="left", padx=(6, 10))
        self.ilora.bind("<<ComboboxSelected>>", lambda e: self._on_ilora_change())
        _label(r7, "权重").pack(side="left")
        self.ilora_w_var = tk.StringVar(value="0.8")
        self.ilora_w = _entry(r7, self.ilora_w_var, 6); self.ilora_w.pack(side="left", padx=(6, 10))
        _label(r7, "触发词").pack(side="left")
        self.ilora_trig_var = tk.StringVar(value="")
        self.ilora_trig = _entry(r7, self.ilora_trig_var, 16)
        self.ilora_trig.pack(side="left", padx=(6, 0))
        tk.Label(r7, text="目录里未登记的文件 · 触发词填了自动进正向词", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(8, 0))

        # LoRA 叠加清单：上面三行下拉选中即加入这里，可无限叠加；列表顺序 = 生效顺序
        r8 = tk.Frame(body, bg=BG); r8.pack(fill="x", pady=(3, 0))
        _label(r8, "叠加清单").pack(side="left", anchor="n", pady=2)
        slf = tk.Frame(r8, bg=BG); slf.pack(side="left", fill="x", expand=True, padx=(6, 6))
        ssb = tk.Scrollbar(slf); ssb.pack(side="right", fill="y")
        self.stack_list = tk.Listbox(slf, height=3, selectmode="extended", bg=BG, fg=FG,
                                     relief="solid", bd=1, highlightthickness=0,
                                     font=("Microsoft YaHei UI", 9), activestyle="none",
                                     yscrollcommand=ssb.set)
        self.stack_list.pack(side="left", fill="x", expand=True)
        ssb.config(command=self.stack_list.yview)
        self.stack_list.bind("<Double-Button-1>", lambda e: self._stack_edit())
        sbf = tk.Frame(r8, bg=BG); sbf.pack(side="left", anchor="n")
        self.stack_btn_rm = tk.Button(sbf, text="移除选中", command=self._stack_remove,
                                      bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                                      padx=8, pady=1)
        self.stack_btn_rm.pack(fill="x", pady=(0, 2))
        self.stack_btn_cl = tk.Button(sbf, text="清空", command=self._stack_clear,
                                      bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                                      padx=8, pady=1)
        self.stack_btn_cl.pack(fill="x")
        tk.Label(r8, text="三行下拉选中即加入 · 顺序=生效顺序 · 双击改权重/触发词",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(side="left", anchor="n", padx=(4, 0))

        self.btn = tk.Button(body, text="生成", command=self.on_generate,
                             bg=ACCENT, fg="#ffffff", activebackground="#333333",
                             activeforeground="#ffffff", relief="flat",
                             font=("Microsoft YaHei UI", 13, "bold"),
                             cursor="hand2", padx=10, pady=6)
        self.btn.pack(fill="x", pady=(10, 8))

        self.canvas = tk.Canvas(body, bg="#f5f5f5", height=280, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, pady=(0, 6))

        self.status = tk.Label(body, text="就绪", bg=BG, fg=GRAY,
                               font=("Microsoft YaHei UI", 9), anchor="w")
        # 状态条排在画布之前分配高度：预设行加多后先压画布，状态条不会被挤出窗口
        self.status.pack(fill="x", pady=(0, 2), before=self.canvas)
        if self._groups_startup_note:
            root.after(150, self._groups_startup_hint)     # 启动时预设组文件损坏：状态条中文提示一次
        if not COMFY_READY:
            root.after(300, self._comfy_startup_hint)      # 没探测到 ComfyUI：状态条 + 一次性配置说明，界面照常可用

        self._photo = None
        # 程序只有一种模式：所有控件固定可用（下拉 readonly、输入框 normal、叠加清单 normal、提示词框可编辑）。
        # 任何地方都不再把它们置成 disabled；这里显式确认一遍，保证不会停在 disabled。
        for w in (self.ckpt, self.size, self.sampler, self.sched, self.lora, self.clora, self.ilora):
            w.configure(state="readonly")
        for w in (self.steps, self.cfg, self.denoise, self.seed,
                  self.lora_w, self.ilora_w, self.ilora_trig, self.stack_btn_rm, self.stack_btn_cl):
            w.configure(state="normal")
        self.stack_list.configure(state="normal")
        self.pos.configure(state="normal", bg=BG)
        self.neg.configure(state="normal", bg=BG, fg=GRAY)
        self._preset_rows_set_enabled()

        # 拖拽导入：.json / .md 一律自动导入到提示词预设库
        if HAS_DND:
            root.drop_target_register(DND_FILES)
            root.dnd_bind("<<Drop>>", self._on_drop)

        # 第一页控件索引：切到第二页操作时先换回这一套（见 _use_ctx）
        self._p1_generating = False
        self._p1ctx = {
            "pos": self.pos, "neg": self.neg, "_preset_rows": self._preset_rows,
            "preset_var": self.preset_var, "preset_combo": self.preset_combo,
            "preset_cat_var": self.preset_cat_var, "preset_cat_combo": self.preset_cat_combo,
            "preset_search_var": self.preset_search_var, "preset_search_entry": self.preset_search_entry,
            "preset_search_count": self.preset_search_count,
            "preset_weight_var": self.preset_weight_var, "preset_weight_combo": self.preset_weight_combo,
            "preset_add_btn": self.preset_add_btn, "preset_more": self.preset_more,
            "preset_group_var": self.preset_group_var, "preset_group_combo": self.preset_group_combo,
            "preset_group_count": self.preset_group_count, "preset_count": self.preset_count,
            "lora_stack": self.lora_stack, "stack_list": self.stack_list,
            "clora_var": self.clora_var, "clora": self.clora,
            "lora_var": self.lora_var, "lora": self.lora,
            "lora_w_var": self.lora_w_var, "lora_w": self.lora_w,
            "ilora_var": self.ilora_var, "ilora": self.ilora,
            "ilora_w_var": self.ilora_w_var, "ilora_w": self.ilora_w,
            "ilora_trig_var": self.ilora_trig_var, "ilora_trig": self.ilora_trig,
            "ckpt_var": self.ckpt_var, "ckpt": self.ckpt,
            "size_var": self.size_var, "size": self.size,
            "sampler_var": self.sampler_var, "sampler": self.sampler,
            "sched_var": self.sched_var, "sched": self.sched,
            "steps_var": self.steps_var, "steps": self.steps,
            "cfg_var": self.cfg_var, "cfg": self.cfg,
            "denoise_var": self.denoise_var, "denoise": self.denoise,
            "seed_var": self.seed_var, "seed": self.seed,
            "stack_btn_rm": self.stack_btn_rm, "stack_btn_cl": self.stack_btn_cl,
            "status_label": self.status,
        }
        for _r in self._preset_rows:
            _r["ctx"] = self._p1ctx

        # 连续生成页面（2026-12-06 第二阶段：旧「小说 MD→PDF / 预设多选批量」界面与代码已整体删除）
        self._build_p2_ui(page2)

        # ============ 批量归档页面（产物：提示词预设库） ============
        p3 = page3
        tk.Label(p3, text="批量归档 → 提示词预设", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(p3, text="把一大批提示词（动作/表情/场景）批量拆开，写入提示词预设库，供第一页/第二页使用",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(pady=(0, 8))

        a1 = tk.Frame(p3, bg=BG); a1.pack(fill="x", pady=2)
        tk.Button(a1, text="加载 MD 文件", command=self._load_preset_md_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 10), cursor="hand2",
                  padx=8, pady=2).pack(side="left")
        tk.Button(a1, text="粘贴文本", command=self._paste_preset_text,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 10), cursor="hand2",
                  padx=8, pady=2).pack(side="left", padx=(6, 0))
        tk.Button(a1, text="归档到预设库", command=self._archive_presets,
                  bg=ACCENT, fg="#ffffff", activebackground="#333333",
                  activeforeground="#ffffff", relief="flat",
                  font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2",
                  padx=10, pady=2).pack(side="left", padx=(6, 0))

        a2 = tk.Frame(p3, bg=BG); a2.pack(fill="x", pady=(10, 2))
        _label(a2, "解析出的预设（归档前预览，可 Ctrl 多选）").pack(anchor="w")
        self.archive_list = tk.Listbox(p3, selectmode="multiple", bg="#ffffff",
                                       fg=FG, relief="solid", bd=1, highlightthickness=0,
                                       font=("Microsoft YaHei UI", 10), height=14)
        self.archive_list.pack(fill="both", expand=True, padx=0, pady=(2, 4))
        self.archive_list.bind("<<ListboxSelect>>", lambda e: self._on_archive_list_select())

        _label(p3, "解析出的提示词（点上面列表项查看）", gray=True).pack(anchor="w", pady=(2, 2))
        self.archive_prompt_preview = tk.Text(p3, height=5, bg="#fafafa", fg=FG, wrap="word",
                                              relief="solid", bd=1, highlightthickness=0,
                                              font=("Microsoft YaHei UI", 9), padx=8, pady=6)
        self.archive_prompt_preview.pack(fill="both", expand=True, pady=(0, 4))
        self.archive_prompt_preview.insert("1.0", "加载 MD 或粘贴文本后，这里显示解析出的完整提示词")
        self.archive_prompt_preview.configure(state="disabled")

        self.archive_status = tk.Label(p3, text="格式：## 预设名 / 正向：... / 负向：...（可省略）", bg=BG, fg=GRAY,
                                       anchor="w", justify="left", font=("Microsoft YaHei UI", 9))
        self.archive_status.pack(fill="x", pady=(0, 4))

        # ============ 第四页：LoRA 档案（2026-12-06 页面重排：预设管理搬到第五页；保留 page4_nb 只挂一个子标签，控件父容器不动） ============
        p4_root = page4
        self.page4_nb = ttk.Notebook(p4_root)
        self.page4_nb.pack(fill="both", expand=True, padx=0, pady=(6, 0))
        p4_loras = tk.Frame(self.page4_nb, bg=BG)
        self.page4_nb.add(p4_loras, text=" LoRA 档案 ")

        # ============ 第五页：提示词管理（2026-12-06）= 单条预设（原第四页那一整块原样搬来）+ 预设组 ============
        self.page5_nb = ttk.Notebook(page5)
        self.page5_nb.pack(fill="both", expand=True, padx=0, pady=(6, 0))
        p4 = tk.Frame(self.page5_nb, bg=BG)
        self.page5_nb.add(p4, text=" 单条预设 ")
        p5_groups = tk.Frame(self.page5_nb, bg=BG)
        self.page5_nb.add(p5_groups, text=" 预设组 ")

        tk.Label(p4, text="单条预设管理", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(p4, text="提示词预设集中管理：批量删除、集体修改、单条编辑、新建、搜索与备份（第一页只留「保存」）",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(pady=(0, 8))

        lst = tk.LabelFrame(p4, text=" 预设列表（Ctrl / Shift 多选） ", bg=BG, fg=FG,
                            font=("Microsoft YaHei UI", 10, "bold"),
                            relief="solid", bd=1, padx=8, pady=6)
        lst.pack(fill="both", expand=True, pady=(0, 6))

        l0 = tk.Frame(lst, bg=BG); l0.pack(fill="x", pady=(0, 5))
        _label(l0, "搜索").pack(side="left")
        self.mgmt_search_var = tk.StringVar()
        se = _entry(l0, self.mgmt_search_var, 16); se.pack(side="left", padx=(6, 8))
        se.bind("<KeyRelease>", lambda ev: self._mgmt_refresh())
        # 按分组筛选：「全部」+ 库里出现过的分组（PRESET_GROUPS 固定分组按固定顺序 + 自定义分组）；与搜索框同时生效，不改数据
        _label(l0, "分组").pack(side="left")
        self.mgmt_filter_var = tk.StringVar(value=MGMT_FILTER_ALL)
        self.mgmt_filter = ttk.Combobox(l0, textvariable=self.mgmt_filter_var, state="readonly",
                                        values=[MGMT_FILTER_ALL], width=9)
        self.mgmt_filter.pack(side="left", padx=(4, 8))
        self.mgmt_filter.bind("<<ComboboxSelected>>", lambda ev: self._mgmt_refresh())
        for txt, cmd in (("全选", self._mgmt_select_all),
                         ("反选", self._mgmt_invert),
                         ("清空", self._mgmt_clear_sel)):
            tk.Button(l0, text=txt, command=cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=6, pady=1).pack(side="left", padx=(0, 4))
        self.mgmt_count = tk.Label(l0, text="0 条", bg=BG, fg=GRAY,
                                   font=("Microsoft YaHei UI", 9))
        self.mgmt_count.pack(side="left", padx=(8, 0))

        lf = tk.Frame(lst, bg=BG); lf.pack(fill="both", expand=True)
        sb = tk.Scrollbar(lf, orient="vertical"); sb.pack(side="right", fill="y")
        self.mgmt_list = tk.Listbox(lf, selectmode=tk.EXTENDED, exportselection=False,
                                    bg="#ffffff", fg=FG, relief="solid", bd=1,
                                    highlightthickness=0, font=("Microsoft YaHei UI", 10),
                                    yscrollcommand=sb.set)
        self.mgmt_list.pack(side="left", fill="both", expand=True)
        sb.configure(command=self.mgmt_list.yview)
        self.mgmt_list.bind("<<ListboxSelect>>", lambda ev: self._mgmt_on_select())

        ed = tk.LabelFrame(p4, text=" 单条编辑（点列表项载入，改完点保存） ", bg=BG, fg=FG,
                           font=("Microsoft YaHei UI", 10, "bold"),
                           relief="solid", bd=1, padx=8, pady=6)
        ed.pack(fill="x", pady=(0, 6))
        e0 = tk.Frame(ed, bg=BG); e0.pack(fill="x")
        _label(e0, "名字").pack(side="left")
        self.mgmt_name_var = tk.StringVar()
        _entry(e0, self.mgmt_name_var, 22).pack(side="left", padx=(6, 0))
        self.mgmt_edit_name = tk.StringVar(value="（未选中）")
        tk.Label(e0, textvariable=self.mgmt_edit_name, bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(10, 0))
        # 分组：PRESET_GROUPS 里的已知分组 + 库里出现的自定义值；可手输新分组，保存时归一后写进 group
        _label(e0, "分组").pack(side="left", padx=(14, 0))
        self.mgmt_group_var = tk.StringVar()
        self.mgmt_group = ttk.Combobox(e0, textvariable=self.mgmt_group_var, state="normal",
                                       values=list(PRESET_GROUPS), width=10)
        self.mgmt_group.pack(side="left", padx=(6, 0))
        # 2026-12-06「选中时拿掉的词」（drop，可留空）：选中这条预设期间先从正向提示词框里拿掉这些词、撤回时补回（人数预设用：
        # 基础词里的 solo 和「两个女」互相打架）。逗号分隔；留空 = 不写这个字段。另起一行，不挤上面「名字 / 分组」那一行；
        # 740 最小宽度下可用 696 px：标签 + 输入框 30 + 灰字提示整行约 640 px
        e0b = tk.Frame(ed, bg=BG); e0b.pack(fill="x", pady=(4, 0))
        _label(e0b, "选中时拿掉的词").pack(side="left")
        self.mgmt_drop_var = tk.StringVar()
        _entry(e0b, self.mgmt_drop_var, 30).pack(side="left", padx=(6, 0))
        tk.Label(e0b, text="逗号分隔，可留空；选中期间从正向拿掉，撤回时补回", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(8, 0))
        _label(ed, "正向").pack(anchor="w", pady=(4, 0))
        self.mgmt_pos = tk.Text(ed, height=3, wrap="word", bg="#fafafa", fg=FG,
                                relief="solid", bd=1, highlightthickness=0,
                                font=("Microsoft YaHei UI", 9), padx=6, pady=4)
        self.mgmt_pos.pack(fill="x")
        _label(ed, "负向").pack(anchor="w", pady=(4, 0))
        self.mgmt_neg = tk.Text(ed, height=2, wrap="word", bg="#fafafa", fg=FG,
                                relief="solid", bd=1, highlightthickness=0,
                                font=("Microsoft YaHei UI", 9), padx=6, pady=4)
        self.mgmt_neg.pack(fill="x")
        e1 = tk.Frame(ed, bg=BG); e1.pack(fill="x", pady=(6, 0))
        tk.Button(e1, text="保存这条修改", command=self._mgmt_save_one,
                  bg=ACCENT, fg="#ffffff", activebackground="#333333",
                  activeforeground="#ffffff", relief="flat",
                  font=("Microsoft YaHei UI", 9, "bold"), cursor="hand2",
                  padx=8, pady=2).pack(side="left")
        tk.Button(e1, text="新建预设", command=self._mgmt_new,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=2).pack(side="left", padx=(6, 0))
        tk.Button(e1, text="删除选中", command=self._mgmt_delete,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9, "bold"), cursor="hand2",
                  padx=8, pady=2).pack(side="left", padx=(6, 0))

        bk = tk.LabelFrame(p4, text=" 集体修改（作用于勾选的多个预设） ", bg=BG, fg=FG,
                           font=("Microsoft YaHei UI", 10, "bold"),
                           relief="solid", bd=1, padx=8, pady=6)
        bk.pack(fill="x", pady=(0, 6))
        b1 = tk.Frame(bk, bg=BG); b1.pack(fill="x")
        for txt, md in (("追加正向词", "append_pos"), ("追加负向词", "append_neg"),
                        ("删除指定词", "remove"), ("替换词", "replace")):
            tk.Button(b1, text=txt, command=lambda m=md: self._mgmt_bulk(m),
                      bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=7, pady=2).pack(side="left", padx=(0, 5))
        b2 = tk.Frame(bk, bg=BG); b2.pack(fill="x", pady=(5, 0))
        for txt, md in (("名字加前缀", "prefix"), ("名字加后缀", "suffix"),
                        ("改名替换", "rename"), ("统一负向词", "set_neg")):
            tk.Button(b2, text=txt, command=lambda m=md: self._mgmt_bulk(m),
                      bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=7, pady=2).pack(side="left", padx=(0, 5))
        tk.Label(bk, text="未勾选时会询问是否对全部生效；删除/替换按文字匹配，操作前均有确认。",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(6, 0))

        bp = tk.Frame(p4, bg=BG); bp.pack(fill="x", pady=(0, 4))
        tk.Button(bp, text="导出备份 JSON", command=self._mgmt_export,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=2).pack(side="left")
        tk.Button(bp, text="导入合并", command=self._mgmt_import,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=2).pack(side="left", padx=(6, 0))
        # 2026-12-06：原第一页「导入」按钮搬到第五页（.md / .json 多选，与拖拽同一入口）；上面「导入合并」只认 .json 按名字合并
        tk.Button(bp, text="导入 (.md / .json)", command=self._import_any_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=2).pack(side="left", padx=(6, 0))

        self.mgmt_status = tk.Label(p4, text="就绪：勾选预设后可批量删除或集体修改", bg=BG, fg=GRAY,
                                    anchor="w", justify="left",
                                    font=("Microsoft YaHei UI", 9))
        self.mgmt_status.pack(fill="x", pady=(0, 4))

        self.mgmt_items = []
        self.mgmt_edit_origin = None
        self._mgmt_refresh()

        # ---- 第五页 · 预设组（结构照 LoRA 档案：标题 → 搜索行 → Listbox → 详情 → 按钮；高度有限，列表只占 5 行）----
        pg = p5_groups
        tk.Label(pg, text="预设组管理", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(pg, text="第一页各行预设 + 叠加清单 + 手打词存成一套。改名 / 删除 / 导出 / 导入都在这里；第一页只负责「存为组」和选中套用",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9), justify="left").pack(fill="x", padx=4, pady=(0, 8))

        pgctl = tk.Frame(pg, bg=BG); pgctl.pack(fill="x", padx=2, pady=(0, 5))
        _label(pgctl, "搜索").pack(side="left")
        self.group_search_var = tk.StringVar()
        gse = _entry(pgctl, self.group_search_var, 18); gse.pack(side="left", padx=(6, 8))
        gse.bind("<KeyRelease>", lambda ev: self._groups_refresh())
        self.group_count = tk.Label(pgctl, text="0 组", bg=BG, fg=GRAY,
                                    font=("Microsoft YaHei UI", 9))
        self.group_count.pack(side="left", padx=(8, 0))

        pgf = tk.LabelFrame(pg, text=" 预设组列表 ", bg=BG, fg=FG,
                            font=("Microsoft YaHei UI", 10, "bold"),
                            relief="solid", bd=1, padx=8, pady=6)
        pgf.pack(fill="both", expand=True, pady=(0, 6))
        pgf_l = tk.Frame(pgf, bg=BG); pgf_l.pack(fill="both", expand=True)
        gs_b = tk.Scrollbar(pgf_l, orient="vertical"); gs_b.pack(side="right", fill="y")
        self.group_list = tk.Listbox(pgf_l, height=5, selectmode="browse", exportselection=False,
                                     bg="#ffffff", fg=FG, relief="solid", bd=1,
                                     highlightthickness=0, font=("Microsoft YaHei UI", 10),
                                     activestyle="none", yscrollcommand=gs_b.set)
        self.group_list.pack(side="left", fill="both", expand=True)
        gs_b.configure(command=self.group_list.yview)
        self.group_list.bind("<<ListboxSelect>>", lambda ev: self._groups_on_select())

        pgd = tk.LabelFrame(pg, text=" 详情（点列表项查看；改内容请在第一页套用后重新「存为组」） ", bg=BG, fg=FG,
                            font=("Microsoft YaHei UI", 10, "bold"),
                            relief="solid", bd=1, padx=8, pady=6)
        pgd.pack(fill="x", pady=(0, 6))
        self.group_detail = tk.Text(pgd, height=6, wrap="word", bg="#fafafa", fg=FG,
                                    relief="flat", highlightthickness=0,
                                    font=("Microsoft YaHei UI", 9), padx=6, pady=4)
        self.group_detail.pack(fill="x")
        self.group_detail.insert("1.0", "（未选中）")
        self.group_detail.configure(state="disabled")

        pgb = tk.Frame(pg, bg=BG); pgb.pack(fill="x", pady=(0, 4))
        for txt, cmd in (("改名", self._groups_rename), ("删除选中", self._groups_delete),
                         ("导出 JSON", self._groups_export), ("导入合并", self._groups_import)):
            tk.Button(pgb, text=txt, command=cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=8, pady=2).pack(side="left", padx=(0, 6))
        self.group_status = tk.Label(pg, text="就绪：第一页拼好后点「存为组」；这里改名 / 删除 / 导出 / 导入", bg=BG, fg=GRAY,
                                     anchor="w", justify="left",
                                     font=("Microsoft YaHei UI", 9))
        self.group_status.pack(fill="x", pady=(0, 4))
        self.group_items = []
        self._groups_refresh()

        # ---- 第四页 · LoRA 档案（角色 / 风格档案统一用中文名列出，可选中删除；本页只剩这一个子标签） ----
        pl = p4_loras
        tk.Label(pl, text="LoRA 档案", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(pl, text="列出已登记的角色 / 风格 LoRA（中文显示名）。删除 = 移除档案条目，并把不再被引用的文件移入归档（可恢复，不硬删）",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9), justify="left").pack(fill="x", padx=4, pady=(0, 8))

        ctl = tk.Frame(pl, bg=BG); ctl.pack(fill="x", padx=2, pady=(0, 5))
        _label(ctl, "搜索").pack(side="left")
        self.lora_cat_search_var = tk.StringVar()
        lse = _entry(ctl, self.lora_cat_search_var, 18); lse.pack(side="left", padx=(6, 8))
        lse.bind("<KeyRelease>", lambda ev: self._lora_catalog_refresh())
        for txt, cmd in (("刷新", self._lora_catalog_refresh),
                         ("全选", self._lora_catalog_select_all),
                         ("删除选中", self._lora_catalog_delete)):
            tk.Button(ctl, text=txt, command=cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=6, pady=1).pack(side="left", padx=(0, 4))
        self.lora_cat_count = tk.Label(ctl, text="0 条", bg=BG, fg=GRAY,
                                       font=("Microsoft YaHei UI", 9))
        self.lora_cat_count.pack(side="left", padx=(8, 0))

        lcf = tk.LabelFrame(pl, text=" 已登记 LoRA 档案（Ctrl / Shift 多选） ", bg=BG, fg=FG,
                            font=("Microsoft YaHei UI", 10, "bold"),
                            relief="solid", bd=1, padx=8, pady=6)
        lcf.pack(fill="both", expand=True, pady=(0, 6))
        lf2 = tk.Frame(lcf, bg=BG); lf2.pack(fill="both", expand=True)
        sb2 = tk.Scrollbar(lf2, orient="vertical"); sb2.pack(side="right", fill="y")
        self.lora_cat_list = tk.Listbox(lf2, selectmode=tk.EXTENDED, exportselection=False,
                                        bg="#ffffff", fg=FG, relief="solid", bd=1,
                                        highlightthickness=0, font=("Microsoft YaHei UI", 10),
                                        activestyle="none", yscrollcommand=sb2.set)
        self.lora_cat_list.pack(side="left", fill="both", expand=True)
        sb2.configure(command=self.lora_cat_list.yview)
        self.lora_cat_list.bind("<<ListboxSelect>>", lambda ev: self._lora_catalog_on_select())

        # 单条编辑：点列表项载入，这里只改角色 LoRA 档案条目的「要压制的旧词」+「换衣服 / 切换年龄风格时压制的旧词」（其它字段原样保留）
        ced = tk.LabelFrame(pl, text=" 单条编辑（点列表项载入，改完点保存；只改这一条的压制词，其它字段不动） ",
                            bg=BG, fg=FG, font=("Microsoft YaHei UI", 10, "bold"),
                            relief="solid", bd=1, padx=8, pady=6)
        ced.pack(fill="x", pady=(0, 6))
        ce0 = tk.Frame(ced, bg=BG); ce0.pack(fill="x")
        _label(ce0, "要压制的旧词（可选）").pack(side="left")
        self.lora_cat_suppress_var = tk.StringVar()
        self.lora_cat_suppress = _entry(ce0, self.lora_cat_suppress_var, 48)
        self.lora_cat_suppress.pack(side="left", padx=(6, 8))
        tk.Button(ce0, text="保存这条修改", command=self._lora_catalog_save_one,
                  bg=ACCENT, fg="#ffffff", activebackground="#333333",
                  activeforeground="#ffffff", relief="flat",
                  font=("Microsoft YaHei UI", 9, "bold"), cursor="hand2",
                  padx=8, pady=2).pack(side="left")
        tk.Label(ced, text="LoRA 自带的服装 / 表情标签，选中它时自动进负向词（逗号分隔，可含空格，如 white dress, smile）",
                 bg=BG, fg=GRAY, anchor="w", justify="left",
                 font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=(4, 0))
        # LoRA 拆分：换衣服 / 切换年龄风格时才压制的旧词（档案 parts.outfit / parts.age），与 suppress 走同一条保存流程
        ce1 = tk.Frame(ced, bg=BG); ce1.pack(fill="x", pady=(5, 0))
        _label(ce1, "换衣服时压制的旧词").pack(side="left")
        self.lora_cat_outfit_var = tk.StringVar()
        self.lora_cat_outfit = _entry(ce1, self.lora_cat_outfit_var, 22)
        self.lora_cat_outfit.pack(side="left", padx=(6, 10))
        _label(ce1, "切换年龄风格时压制的旧词").pack(side="left")
        self.lora_cat_age_var = tk.StringVar()
        self.lora_cat_age = _entry(ce1, self.lora_cat_age_var, 22)
        self.lora_cat_age.pack(side="left", padx=(6, 0))
        tk.Label(ced, text="这两栏只在第一页选了衣物类 / 体型类预设时才进负向词：填这个 LoRA 自带的旧标签（如 white dress / chibi, short stature）；角色名、发色、瞳色等身份词不要填",
                 bg=BG, fg=GRAY, anchor="w", justify="left",
                 font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=(3, 0))
        self.lora_cat_edit_name = tk.StringVar(value="（未选中）")
        tk.Label(ced, textvariable=self.lora_cat_edit_name, bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(fill="x")

        self.lora_cat_status = tk.Label(pl, text="就绪：选中档案条目后点「删除选中」，或点一条改它的「要压制的旧词」", bg=BG, fg=GRAY,
                                        anchor="w", justify="left",
                                        font=("Microsoft YaHei UI", 9))
        self.lora_cat_status.pack(fill="x", pady=(0, 4))
        self.lora_cat_items = []
        self.lora_cat_edit_origin = None
        self._lora_catalog_refresh()

    # ---------- 角色 LoRA ----------
    def _current_clora(self):
        return self.clora_map.get(self.clora_var.get())

    def _import_lora_values(self):
        """导入LoRA下拉：loras 目录里未被角色档案 / 风格目录登记的文件（= 自己导入的）。
        不依赖额外 JSON：重启程序自动重扫，导入后马上刷新，永远不会漏掉新文件。"""
        registered = {x.get("file", "") for x in self.char_loras}
        registered |= {x.get("file", "") for x in self.style_loras}
        registered.discard("")
        try:
            files = [f for f in list_loras() if f not in registered]
        except Exception:
            files = []
        return [NO_IMPORT_LORA] + files

    def _refresh_import_lora(self, select=None):
        """刷新主界面与第二页的导入LoRA下拉；select 可指定导入后自动选中的文件名。"""
        vals = self._import_lora_values()
        self.ilora.configure(values=vals)
        if select and select in vals:
            # 导入后直接进叠加清单（下拉回到占位，双击清单条目可改权重/触发词）
            self._stack_add("import", select, select, 0.8, "")
        if self.ilora_var.get() not in vals:
            self.ilora.current(0)
        c2 = getattr(self, "_p2ctx", None)
        if c2 is not None and getattr(self, "_swap_ctx", None) is not c2:
            with self._use_ctx(c2):
                self.ilora.configure(values=vals)
                if self.ilora_var.get() not in vals:
                    self.ilora.current(0)

    def _on_ilora_change(self):
        name = self.ilora_var.get()
        if name and name != NO_IMPORT_LORA:
            try:
                w = float(self.ilora_w_var.get())
            except (TypeError, ValueError):
                w = 0.8
            self._stack_add("import", name, name, w, self.ilora_trig_var.get().strip())
            self.ilora.current(0)
        else:
            self.set_status("未用导入 LoRA")

    def _style_lora_values(self):
        """风格LoRA下拉：只列 style_loras.json 目录条目（中文显示名），文件须真实存在；角色LoRA不混入。"""
        avail = set(list_loras())
        return ["（不用）"] + [x["name"] for x in self.style_loras if x.get("file") in avail]

    def _on_slora_change(self):
        sl = self.slora_map.get(self.lora_var.get())
        if sl:
            try:
                w = _style_lora_weight(self, sl)   # 档案推荐权重自动填框（实现见文件末尾）
            except (TypeError, ValueError):
                w = float(sl.get("weight", 0.8) or 0.8)
            self._stack_add("style", sl["file"], sl["name"], w, sl.get("trigger", ""))
            self.lora.current(0)

    def _on_clora_change(self):
        cl = self._current_clora()
        if cl:
            try:
                w = float(cl.get("weight", 0.8) or 0.8)
            except (TypeError, ValueError):
                w = 0.8
            self._stack_add("char", _field(cl, "file"), "%s · %s" % (_field(cl, "game"), _field(cl, "char")),
                            w, cl.get("trigger", ""), escape=True)
            self.clora.current(0)
        else:
            self.set_status("未用角色 LoRA")

    # ---------- LoRA 叠加清单（三个下拉选中即加入，列表顺序 = 生效顺序） ----------
    def _stack_add(self, kind, file, label, weight, trigger="", escape=False):
        if not file:
            return
        for it in self.lora_stack:
            if it["file"] == file:
                self.set_status("「%s」已在叠加清单里" % label)
                return
        self.lora_stack.append({"kind": kind, "file": file, "label": label,
                                "weight": weight, "trigger": trigger or "", "escape": escape})
        self._stack_refresh()
        self.set_status("已加入叠加清单：%s（共 %d 个）" % (label, len(self.lora_stack)))

    @staticmethod
    def _stack_text(it):
        tag = {"char": "角色", "style": "风格", "import": "导入"}.get(it["kind"], it["kind"])
        t = "[%s] %s  权重%s" % (tag, it["label"], it["weight"])
        if it["trigger"]:
            t += "  触发词:%s" % it["trigger"]
        return t

    def _stack_refresh(self):
        self.stack_list.delete(0, "end")
        for it in self.lora_stack:
            self.stack_list.insert("end", self._stack_text(it))

    def _stack_edit(self):
        sel = self.stack_list.curselection()
        if not sel:
            return
        it = self.lora_stack[sel[0]]
        w = simpledialog.askfloat("修改权重", "「%s」的新权重（-2 ~ 2，滑块类可填负值）：" % it["label"],
                                  initialvalue=it["weight"], minvalue=-2.0, maxvalue=2.0,
                                  parent=self.root)
        if w is None:
            return
        it["weight"] = w
        if it["kind"] == "import":
            t = simpledialog.askstring("修改触发词", "「%s」的触发词（不需要就留空）："
                                       % it["label"], initialvalue=it["trigger"], parent=self.root)
            if t is not None:
                it["trigger"] = t.strip()
        self._stack_refresh()
        self.set_status("已更新叠加清单里的「%s」" % it["label"])

    def _stack_remove(self):
        for i in reversed(self.stack_list.curselection()):
            del self.lora_stack[i]
        self._stack_refresh()
        self.set_status("已移除，叠加清单剩 %d 个" % len(self.lora_stack))

    def _stack_clear(self):
        self.lora_stack = []
        self._stack_refresh()
        self.set_status("叠加清单已清空")



    # ---------- 统一导入（.json / .md 一律进提示词预设库） ----------
    def _on_drop(self, event):
        """拖拽文件进窗口：预设文件自动写入 presets.json；LoRA 复制进 ComfyUI。"""
        paths = self.root.tk.splitlist(event.data)
        self._import_any_files(paths)

    def _import_any_dialog(self):
        """选文件导入提示词预设（.json / .md 可多选）：2026-12-06 页面重排后入口在第五页「单条预设」（原第一页「导入」按钮）；
        拖拽进窗口走同一条 _import_any_files。"""
        paths = filedialog.askopenfilenames(
            title="选择要导入的提示词预设文件（可多选）",
            filetypes=[("预设文件", "*.json *.md"), ("JSON 文件", "*.json"),
                       ("Markdown 文件", "*.md"), ("所有文件", "*.*")], parent=self.root)
        if paths:
            self._import_any_files(paths)

    def _import_any_files(self, paths):
        """所有 .json / .md 一律解析成提示词预设写入 presets.json，绝不写 styles.json。"""
        preset_paths = [p for p in paths if p.lower().endswith((".json", ".md"))]
        lora_paths = [p for p in paths if p.lower().endswith((".safetensors", ".ckpt"))]
        items, errors = [], []
        for path in preset_paths:
            try:
                items.extend(parse_import_file(path))
            except Exception as e:
                errors.append("%s：%s" % (os.path.basename(path), str(e)[:80]))
        lora_msg = self._import_lora_files(lora_paths) if lora_paths else ""
        added = updated = 0
        if items:
            added, updated = self._add_presets_batch(items)
        parts = []
        if added or updated:
            parts.append("已导入 %d 组提示词预设（新增 %d / 覆盖 %d）"
                         % (added + updated, added, updated))
        elif preset_paths and not errors:
            parts.append("没解析出可用预设（需 name + 正向或负向）")
        if not preset_paths and not lora_paths:
            parts.append("请拖入 .json / .md 预设文件，或 LoRA .safetensors / .ckpt")
        if lora_msg:
            parts.append(lora_msg)
        if errors:
            parts.append("跳过 %d 个文件" % len(errors))
        if parts:
            self.set_status("｜".join(parts))
        if errors:
            messagebox.showwarning("导入提示", "\n".join(errors[:5]), parent=self.root)

    def _import_lora_dialog(self):
        paths = filedialog.askopenfilenames(
            title="选择要导入的 LoRA 文件（可多选）",
            filetypes=[("LoRA 文件", "*.safetensors *.ckpt"), ("SafeTensors", "*.safetensors"),
                       ("所有文件", "*.*")])
        if paths:
            self.set_status(self._import_lora_files(paths))

    def _import_lora_files(self, paths):
        """复制 LoRA 进 ComfyUI，刷新「导入LoRA」下拉并自动选中刚导入的文件。
        返回状态文案，由调用方统一显示（拖拽与按钮两条入口一致）。"""
        os.makedirs(LORAS_DIR, exist_ok=True)
        imported, skipped, failed = [], [], []
        for path in paths:
            fname = os.path.basename(path)
            dst = os.path.join(LORAS_DIR, fname)
            if os.path.exists(dst) and os.path.getsize(dst) > 0:
                skipped.append(fname)
                continue
            try:
                shutil.copy2(path, dst)
                imported.append(fname)
            except Exception:
                failed.append(fname)
        target = (imported + skipped)[-1] if (imported or skipped) else None
        self._refresh_import_lora(select=target)
        self.lora.configure(values=self._style_lora_values())
        vals = list(self.ilora.cget("values"))
        parts = []
        if imported:
            parts.append("已导入 %d 个 LoRA：%s" % (len(imported), "、".join(imported[:3])))
            parts.append("已加入叠加清单，双击可改权重/触发词" if target in vals
                         else "该文件已被角色/风格档案登记，请在对应下拉里选")
        if skipped:
            parts.append("%d 个已存在未重复导入" % len(skipped))
        if failed:
            parts.append("%d 个复制失败：%s" % (len(failed), "、".join(failed[:2])))
        if not parts:
            parts.append("没有成功导入 LoRA")
        return "｜".join(parts)

    # ---------- LoRA 管理（列表 / 新增 / 删除归档） ----------
    def _list_lora_files_all(self):
        """管理窗口用：列出 loras 目录下全部 .safetensors / .ckpt（不递归）。"""
        if not os.path.isdir(LORAS_DIR):
            return []
        return sorted(f for f in os.listdir(LORAS_DIR)
                      if f.lower().endswith((".safetensors", ".ckpt"))
                      and os.path.isfile(os.path.join(LORAS_DIR, f)))

    def _lora_manager_dialog(self):
        win = getattr(self, "_lora_mgr_win", None)
        if win is not None and win.winfo_exists():
            win.lift(); win.focus_force()
            self._lora_mgr_refresh()
            return
        win = tk.Toplevel(self.root)
        self._lora_mgr_win = win
        win.title("LoRA 管理")
        win.configure(bg=BG)
        win.geometry("660x540")
        win.minsize(560, 420)
        win.transient(self.root)
        tk.Label(win, text="LoRA 管理", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(pady=(10, 2))
        tk.Label(win, text="LoRA 目录：%s\n归档目录：%s\n删除 = 移入归档（可恢复，不硬删）" % (LORAS_DIR, LORA_ARCHIVE_DIR),
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9), justify="left").pack(fill="x", padx=12)
        lf = tk.Frame(win, bg=BG); lf.pack(fill="both", expand=True, padx=12, pady=6)
        sb = tk.Scrollbar(lf)
        sb.pack(side="right", fill="y")
        self._lora_mgr_list = tk.Listbox(lf, selectmode="extended", bg=BG, fg=FG,
                                         relief="solid", bd=1, highlightthickness=0,
                                         font=("Microsoft YaHei UI", 10),
                                         yscrollcommand=sb.set, activestyle="none")
        self._lora_mgr_list.pack(side="left", fill="both", expand=True)
        sb.config(command=self._lora_mgr_list.yview)
        bf = tk.Frame(win, bg=BG); bf.pack(fill="x", padx=12, pady=(0, 4))
        for text, cmd in (("新增LoRA", self._lora_mgr_add),
                          ("删除选中", self._lora_mgr_delete),
                          ("刷新", self._lora_mgr_refresh),
                          ("打开LoRA目录", lambda: _open_dir(LORAS_DIR, "LoRA 目录")),
                          ("打开归档目录", self._lora_mgr_open_archive)):
            tk.Button(bf, text=text, command=cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9),
                      cursor="hand2", padx=8, pady=2).pack(side="left", padx=(0, 6))
        self._lora_mgr_status = tk.Label(win, text="", bg=BG, fg=GRAY, anchor="w",
                                         font=("Microsoft YaHei UI", 9))
        self._lora_mgr_status.pack(fill="x", padx=12, pady=(0, 8))
        self._lora_mgr_refresh()

    def _lora_mgr_refresh(self):
        lb = getattr(self, "_lora_mgr_list", None)
        if lb is None or not lb.winfo_exists():
            return
        self._lora_mgr_files = self._list_lora_files_all()
        lb.delete(0, "end")
        for f in self._lora_mgr_files:
            try:
                mb = os.path.getsize(os.path.join(LORAS_DIR, f)) / 1048576.0
                lb.insert("end", "%s    (%.1f MB)" % (f, mb))
            except OSError:
                lb.insert("end", f)
        self._lora_mgr_status.config(text="共 %d 个 LoRA 文件" % len(self._lora_mgr_files))

    def _lora_mgr_add(self):
        self._import_lora_dialog()
        self._lora_mgr_refresh()

    def _lora_mgr_open_archive(self):
        try:
            os.makedirs(LORA_ARCHIVE_DIR, exist_ok=True)
        except Exception:
            pass
        _open_dir(LORA_ARCHIVE_DIR, "归档目录")

    def _archive_lora_file(self, name):
        """把 LoRA 从 loras 目录移入归档（不硬删）。重名加时间戳，仍重名再加序号，
        绝不覆盖归档里已有文件。返回 (ok, err)。"""
        src = os.path.join(LORAS_DIR, name)
        if not os.path.isfile(src):
            return False, "源文件不存在"
        try:
            os.makedirs(LORA_ARCHIVE_DIR, exist_ok=True)
        except Exception as e:
            return False, str(e)[:80]
        dst = os.path.join(LORA_ARCHIVE_DIR, name)
        if os.path.exists(dst):
            stem, ext = os.path.splitext(name)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            dst = os.path.join(LORA_ARCHIVE_DIR, "%s_%s%s" % (stem, stamp, ext))
            n = 2
            while os.path.exists(dst):
                dst = os.path.join(LORA_ARCHIVE_DIR, "%s_%s_%d%s" % (stem, stamp, n, ext))
                n += 1
        try:
            shutil.move(src, dst)
            return True, ""
        except Exception as e:
            return False, str(e)[:80]

    def _archive_lora_file2(self, name):
        """同 _archive_lora_file，但返回 (ok, err, 归档路径)，供删除流程回滚时移回。
        归档路径在移动前就算好：移动失败时也原样返回，便于排查。"""
        src = os.path.join(LORAS_DIR, name)
        if not os.path.isfile(src):
            return False, "源文件不存在", None
        try:
            os.makedirs(LORA_ARCHIVE_DIR, exist_ok=True)
        except Exception as e:
            return False, str(e)[:80], None
        dst = os.path.join(LORA_ARCHIVE_DIR, name)
        if os.path.exists(dst):
            stem, ext = os.path.splitext(name)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            dst = os.path.join(LORA_ARCHIVE_DIR, "%s_%s%s" % (stem, stamp, ext))
            n = 2
            while os.path.exists(dst):
                dst = os.path.join(LORA_ARCHIVE_DIR, "%s_%s_%d%s" % (stem, stamp, n, ext))
                n += 1
        try:
            shutil.move(src, dst)
            return True, "", dst
        except Exception as e:
            return False, str(e)[:80], None

    def _lora_mgr_delete(self):
        lb = getattr(self, "_lora_mgr_list", None)
        if lb is None or not lb.winfo_exists():
            return
        sel = lb.curselection()
        if not sel:
            messagebox.showinfo("LoRA 管理", "请先在列表里选中要删除的 LoRA（可按住 Ctrl 多选）。",
                                parent=self._lora_mgr_win)
            return
        names = [self._lora_mgr_files[i] for i in sel]
        # 引用检测：角色 LoRA 档案 / 提示词预设里点名用到这些文件的，删后会失效（只提示，不改数据）
        ref_chars = ["%s · %s" % (_field(x, "game"), _field(x, "char")) for x in self.char_loras
                     if x.get("file") in names]
        ref_presets = [_field(p, "name") for p in self.presets if p.get("lora") in names]
        msg = "将把 %d 个 LoRA 移入归档（不硬删，可从归档移回）：\n\n%s" % (
            len(names), "\n".join(names[:8]) + ("\n…" if len(names) > 8 else ""))
        if ref_chars:
            msg += "\n\n⚠ 被 %d 个角色 LoRA 档案引用：%s\n删除后这些档案选中的 LoRA 文件将不存在。" % (
                len(ref_chars), "、".join(ref_chars[:5]))
        if ref_presets:
            msg += "\n\n⚠ 被 %d 条提示词预设引用：%s" % (
                len(ref_presets), "、".join(ref_presets[:5]))
        msg += "\n\n确定删除？"
        if not messagebox.askyesno("删除 LoRA", msg, parent=self._lora_mgr_win):
            return
        os.makedirs(LORA_ARCHIVE_DIR, exist_ok=True)
        moved, failed = 0, []
        for f in names:
            ok, err = self._archive_lora_file(f)
            if ok:
                moved += 1
            else:
                failed.append("%s：%s" % (f, err))
        # 刷新主界面下拉框；被删文件对应的叠加清单条目一并移除
        self.lora.configure(values=self._style_lora_values())
        cur_file = self.slora_map.get(self.lora_var.get(), {}).get("file", self.lora_var.get())
        if cur_file in names:
            self.lora_var.set("（不用）")
        kept = [it for it in self.lora_stack if it["file"] not in names]
        if len(kept) != len(self.lora_stack):
            self.lora_stack = kept
            self._stack_refresh()
        self._refresh_import_lora()
        self._lora_mgr_refresh()
        if moved:
            self.set_status("已把 %d 个 LoRA 移入归档：%s" % (moved, LORA_ARCHIVE_DIR))
            self._lora_mgr_status.config(text="已删除 %d 个（移入归档，可恢复）" % moved)
        if failed:
            messagebox.showwarning("LoRA 管理", "以下文件删除失败：\n" + "\n".join(failed[:5]),
                                   parent=self._lora_mgr_win)

    # ---------- 第四页 · LoRA 档案（character_loras / style_loras 统一管理） ----------
    def _lora_catalog_rows(self):
        """合并两个档案为展示行。catalog='char'/'style'，按 file 定位条目（显示名会重复）。"""
        avail = set(self._list_lora_files_all())
        rows = []
        for i, x in enumerate(self.char_loras):
            f = x.get("file", "")
            rows.append({"catalog": "char", "index": i,
                         "display": "%s · %s" % (x.get("game", ""), x.get("char", "")),
                         "en": x.get("en", ""), "file": f,
                         "weight": x.get("weight", ""), "exists": f in avail,
                         "suppress": str(x.get("suppress") or ""),
                         "parts": _lora_parts(x)})   # 换衣服 / 切换年龄风格时压制的旧词（缺字段 = 没有）
        for i, x in enumerate(self.style_loras):
            f = x.get("file", "")
            rows.append({"catalog": "style", "index": i,
                         "display": x.get("name", ""), "en": "", "file": f,
                         "weight": x.get("weight", ""), "exists": f in avail})
        return rows

    def _lora_refs(self, file):
        """列出该文件的引用：档案共用条目 / 叠加清单 / 当前下拉选中。"""
        refs = []
        if not file:
            return refs
        shared = sum(1 for x in self.char_loras if x.get("file") == file)
        shared += sum(1 for x in self.style_loras if x.get("file") == file)
        if shared > 1:
            refs.append("档案中 %d 条共用此文件" % shared)
        for it in self.lora_stack:
            if it.get("file") == file:
                refs.append("叠加清单「%s」" % it.get("label", ""))
        cl = self._current_clora()
        if cl and cl.get("file") == file:
            refs.append("角色下拉当前选中")
        sl = self.slora_map.get(self.lora_var.get())
        if sl and sl.get("file") == file:
            refs.append("风格下拉当前选中")
        if self.ilora_var.get() == file:
            refs.append("导入下拉当前选中")
        c2 = getattr(self, "_p2ctx", None)
        if c2 is not None:
            for it in c2.get("lora_stack", []):
                if it.get("file") == file:
                    refs.append("连续生成·叠加清单「%s」" % it.get("label", ""))
            if (c2.get("clora_var") is not None
                    and (self.clora_map.get(c2["clora_var"].get()) or {}).get("file") == file):
                refs.append("连续生成·角色下拉当前选中")
            if (c2.get("lora_var") is not None
                    and (self.slora_map.get(c2["lora_var"].get()) or {}).get("file") == file):
                refs.append("连续生成·风格下拉当前选中")
            if c2.get("ilora_var") is not None and c2["ilora_var"].get() == file:
                refs.append("连续生成·导入下拉当前选中")
        return refs

    def _backup_catalog(self, path):
        """改档案前原文备份：<名>_备份_YYYYmmdd_HHMMSS.json，重名加序号；返回备份路径。
        先写临时文件再原子改名，失败不留截断的残件；失败时抛异常。"""
        tmp = None
        try:
            stem = os.path.splitext(os.path.basename(path))[0]
            stamp = time.strftime("%Y%m%d_%H%M%S")
            folder = os.path.dirname(path)
            bak = os.path.join(folder, "%s_备份_%s.json" % (stem, stamp))
            n = 2
            while os.path.exists(bak):
                bak = os.path.join(folder, "%s_备份_%s_%d.json" % (stem, stamp, n))
                n += 1
            with open(path, "r", encoding="utf-8") as f:
                data = f.read()
            tmp = os.path.join(folder, ".%s.bak.tmp" % os.path.basename(bak))
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, bak)
            return bak
        except Exception as e:
            raise RuntimeError("备份 %s 失败：%s" % (os.path.basename(path), e)) from e
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

    @staticmethod
    def _restore_catalog_bytes(path, data):
        """回滚用：把档案恢复成删除前的原始字节（None = 原本不存在，则移除）。"""
        if data is None:
            if os.path.exists(path):
                os.remove(path)
            return
        folder = os.path.dirname(os.path.abspath(path)) or "."
        tmp = os.path.join(folder, ".%s.rollback" % os.path.basename(path))
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

    def _write_catalog(self, path, key, items, raw=None):
        """原子写回档案：保留顶层 version / 说明 等字段，临时文件 + os.replace。
        raw：调用方已读好的顶层 dict（传入就不再重读文件）。失败时抛异常，且不留临时文件。"""
        if raw is None:
            raw = {}
        if not raw and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                raw = {}
        if not isinstance(raw, dict):
            raw = {}
        raw[key] = items
        folder = os.path.dirname(os.path.abspath(path)) or "."
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            pass
        tmp = os.path.join(folder, ".%s.tmp" % os.path.basename(path))
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass

    def _reload_lora_catalogs(self, removed_files=None):
        """重载两个 LoRA 档案缓存，并同步第一 / 二页下拉与叠加清单。"""
        self.char_loras = load_character_loras()
        self.clora_map = {"%s · %s" % (_field(x, "game"), _field(x, "char")): x for x in self.char_loras}
        self.style_loras = load_style_loras()
        self.slora_map = {_field(x, "name"): x for x in self.style_loras}
        char_vals = [NO_CHAR_LORA] + list(self.clora_map.keys())
        self.clora.configure(values=char_vals)
        if self.clora_var.get() not in char_vals:
            self.clora_var.set(NO_CHAR_LORA)
        self.lora.configure(values=self._style_lora_values())
        if self.lora_var.get() not in list(self.lora.cget("values")):
            self.lora_var.set("（不用）")
        self._refresh_import_lora()
        if removed_files:
            kept = [it for it in self.lora_stack if it["file"] not in removed_files]
            if len(kept) != len(self.lora_stack):
                self.lora_stack = kept
                self._stack_refresh()
        c2 = getattr(self, "_p2ctx", None)
        if c2 is not None and getattr(self, "_swap_ctx", None) is not c2:
            with self._use_ctx(c2):
                self.clora.configure(values=char_vals)
                if self.clora_var.get() not in char_vals:
                    self.clora_var.set(NO_CHAR_LORA)
                self.lora.configure(values=self._style_lora_values())
                if self.lora_var.get() not in list(self.lora.cget("values")):
                    self.lora_var.set("（不用）")
                if removed_files:
                    kept = [it for it in self.lora_stack if it["file"] not in removed_files]
                    if len(kept) != len(self.lora_stack):
                        self.lora_stack = kept
                        self._stack_refresh()

    def _lora_catalog_refresh(self):
        kw = (self.lora_cat_search_var.get() or "").strip().lower()
        rows = self._lora_catalog_rows()
        shown = [r for r in rows
                 if kw in ("%s %s %s %s %s" % (r["display"], r["en"], r["file"], r.get("suppress", ""),
                                               _lora_parts_text(r.get("parts")))).lower()]
        self.lora_cat_items = shown
        lb = self.lora_cat_list
        lb.delete(0, "end")
        for r in shown:
            kind = "角色" if r["catalog"] == "char" else "风格"
            w = r.get("weight", "")
            w = "" if w is None else w
            line = "%s  [%s 权重%s]  %s" % (r["display"], kind, w, r["file"])
            if not r["exists"]:
                line += "  ⚠ 缺文件"
            if r.get("suppress"):
                line += "  压制:%s" % r["suppress"]
            pt = _lora_parts_text(r.get("parts"))
            if pt:
                line += "  " + pt
            lb.insert("end", line)
        n_char = sum(1 for r in rows if r["catalog"] == "char")
        n_style = len(rows) - n_char
        if kw:
            self.lora_cat_count.config(text="筛出 %d / %d 条（角色 %d / 风格 %d）"
                                            % (len(shown), len(rows), n_char, n_style))
        else:
            self.lora_cat_count.config(text="共 %d 条（角色 %d / 风格 %d）"
                                            % (len(rows), n_char, n_style))

    def _lora_catalog_select_all(self):
        self.lora_cat_list.selection_set(0, "end")

    def _lora_catalog_on_select(self):
        """点列表项：把它载入单条编辑区（只有角色类条目有 suppress / parts；风格类条目编辑区置灰并提示）。"""
        sel = list(self.lora_cat_list.curselection())
        if not sel:
            return
        i = sel[-1]
        if i >= len(self.lora_cat_items):
            return
        r = self.lora_cat_items[i]
        self.lora_cat_edit_origin = (r["catalog"], r["index"])
        parts = r.get("parts") or {}
        if r["catalog"] == "char":
            self.lora_cat_edit_name.set("正在编辑：%s  →  %s" % (r["display"], r["file"]))
            self.lora_cat_suppress_var.set(r.get("suppress", ""))
            self.lora_cat_suppress.configure(state="normal")
            self.lora_cat_outfit_var.set(parts.get("outfit", ""))     # 换衣服 / 切换年龄风格时压制的旧词（缺字段 = 空）
            self.lora_cat_age_var.set(parts.get("age", ""))
            self.lora_cat_outfit.configure(state="normal")
            self.lora_cat_age.configure(state="normal")
        else:
            self.lora_cat_edit_name.set("风格 LoRA 目录条目没有「要压制的旧词」：%s" % r["display"])
            self.lora_cat_suppress_var.set("")
            self.lora_cat_suppress.configure(state="disabled")
            self.lora_cat_outfit_var.set("")
            self.lora_cat_age_var.set("")
            self.lora_cat_outfit.configure(state="disabled")
            self.lora_cat_age.configure(state="disabled")

    def _lora_catalog_save_one(self):
        """只改这一条角色 LoRA 档案条目的 suppress：
        1) 从磁盘重读 character_loras.json（防止用过期内存覆盖磁盘）；读不出来 → 中止、不动文件；
        2) 按 file + 显示名定位条目，只改 suppress（空串 = 删掉这个键），其它字段（含未知字段）原样保留；
        3) 写之前把原文件原样备份成同目录 character_loras_备份_YYYYMMDD_HHMMSS.json（沿用 _backup_catalog）；
        4) 原子写回（临时文件 + os.replace，沿用 _write_catalog；输出格式与原文件一致）；
        5) 刷新列表 / 第一页下拉。返回 True = 已保存。"""
        origin = getattr(self, "lora_cat_edit_origin", None)
        if not origin or origin[0] != "char":
            messagebox.showinfo("LoRA 档案", "请先在列表里点选一条角色 LoRA 档案再编辑。", parent=self.root)
            return False
        path = CHAR_LORA_FILE
        raw = None
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as e:
            messagebox.showerror("LoRA 档案", "读取 %s 失败，为避免覆盖里面的数据，没有保存：\n%s" % (os.path.basename(path), e),
                                 parent=self.root)
            self._lora_cat_set_status("已中止：档案读取失败，未保存")
            return False
        if not isinstance(raw, dict) or not isinstance(raw.get("loras"), list):
            messagebox.showerror("LoRA 档案", "档案 %s 里没有 loras 列表，未保存。" % os.path.basename(path), parent=self.root)
            self._lora_cat_set_status("已中止：档案里没有 loras 列表，未保存")
            return False
        items = raw["loras"]
        idx = origin[1] if 0 <= origin[1] < len(items) else None
        r = next((x for x in self.lora_cat_items if (x["catalog"], x["index"]) == origin), None)
        display = r["display"] if r else ""
        # 索引对不上（文件被外部改过）时退回按 file + 显示名定位
        def _match(x):
            if not isinstance(x, dict):
                return False
            return x.get("file") == (r["file"] if r else None) and \
                "%s · %s" % (x.get("game", ""), x.get("char", "")) == display
        if idx is None or not _match(items[idx]):
            idx = next((i for i, x in enumerate(items) if _match(x)), None)
        if idx is None:
            messagebox.showerror("LoRA 档案", "在档案里找不到刚才选中的那条（%s），可能已被外部修改，未保存。" % display,
                                 parent=self.root)
            self._lora_cat_set_status("已中止：找不到要改的条目，未保存")
            return False
        text = (self.lora_cat_suppress_var.get() or "").strip()
        outfit = ((self.lora_cat_outfit_var.get() if hasattr(self, "lora_cat_outfit_var") else "") or "").strip()
        age = ((self.lora_cat_age_var.get() if hasattr(self, "lora_cat_age_var") else "") or "").strip()
        new_item = dict(items[idx])                 # 其它字段（含未知字段）原样保留
        if text:
            new_item["suppress"] = text
        else:
            new_item.pop("suppress", None)          # 清空 = 删掉这个键，不为了加空字段重写
        # parts：只改 outfit / age 两个子键（空 = 删键）；parts 里其它子键原样保留；两个都没有 → 整个 parts 键删掉（不写空字段）
        parts = items[idx].get("parts") if isinstance(items[idx].get("parts"), dict) else {}
        parts = dict(parts)
        for k, v in (("outfit", outfit), ("age", age)):
            if v:
                parts[k] = v
            else:
                parts.pop(k, None)
        if parts:
            new_item["parts"] = parts
        else:
            new_item.pop("parts", None)
        new_items = list(items)
        new_items[idx] = new_item
        try:
            bak = self._backup_catalog(path) if os.path.exists(path) else None
        except Exception as e:
            messagebox.showerror("LoRA 档案", "备份档案失败，未保存：\n%s" % e, parent=self.root)
            self._lora_cat_set_status("已中止：备份失败，未保存")
            return False
        try:
            self._write_catalog(path, "loras", new_items, raw=raw)
        except Exception as e:
            # 写档失败 → 用刚才的备份恢复原文
            try:
                if bak and os.path.exists(bak):
                    shutil.copy2(bak, path)
            except Exception:
                pass
            messagebox.showerror("LoRA 档案", "写入档案失败，已恢复到保存前：\n%s" % e, parent=self.root)
            self._lora_cat_set_status("写入档案失败，已回滚：%s" % str(e)[:60])
            return False
        self._reload_lora_catalogs()
        self._lora_catalog_refresh()
        kw = (self.lora_cat_search_var.get() or "").strip().lower()
        # 保存后让这一条在列表里保持选中
        for i, x in enumerate(self.lora_cat_items):
            if x["catalog"] == "char" and x["file"] == new_item.get("file") and x["display"] == display:
                self.lora_cat_list.selection_clear(0, "end")
                self.lora_cat_list.selection_set(i)
                self.lora_cat_list.see(i)
                break
        self.lora_cat_edit_name.set("正在编辑：%s  →  %s" % (display, new_item.get("file", "")))
        self._lora_cat_set_status("已保存「%s」的要压制的旧词%s · 备份 %s"
                                  % (display, ("：%s" % text) if text else "（已清空）",
                                     os.path.basename(bak) if bak else "（原文件不存在，无需备份）"))
        if outfit or age:
            self._lora_cat_set_status(self.lora_cat_status["text"] + " · 换衣服压制：%s · 年龄风格压制：%s"
                                      % (outfit or "（空）", age or "（空）"))
        return True

    def _lora_catalog_delete(self):
        lb = getattr(self, "lora_cat_list", None)
        if lb is None or not lb.winfo_exists():
            return
        sel = list(lb.curselection())
        if not sel:
            messagebox.showinfo("LoRA 档案", "请先在列表里选中要删除的条目（Ctrl / Shift 多选）。",
                                parent=self.root)
            return
        rows = [self.lora_cat_items[i] for i in sel if i < len(self.lora_cat_items)]
        if not rows:
            return
        files = []
        for r in rows:
            if r["file"] and r["file"] not in files:
                files.append(r["file"])
        lines = ["%s  [%s]  →  %s" % (r["display"], "角色" if r["catalog"] == "char" else "风格",
                                       r["file"]) for r in rows[:12]]
        if len(rows) > 12:
            lines.append("… 等 %d 条" % len(rows))
        msg = ("将从档案中移除以下 %d 条，并把不再被任何条目引用的文件移入归档"
               "（可恢复，不硬删）：\n\n%s\n" % (len(rows), "\n".join(lines)))
        ref_lines = []
        for f in files:
            refs = self._lora_refs(f)
            if refs:
                ref_lines.append("%s：%s" % (f, "、".join(refs)))
        if ref_lines:
            msg += "\n引用提示：\n" + "\n".join(ref_lines[:10]) + ("\n…" if len(ref_lines) > 10 else "")
        msg += "\n\n确定删除？"
        if not messagebox.askyesno("删除 LoRA 档案", msg, parent=self.root):
            return

        # 1) 从磁盘重读档案（防止用过期内存覆盖磁盘），按 file + 显示字段定位要删的条目
        cpaths = {"char": CHAR_LORA_FILE, "style": STYLE_LORA_FILE}
        ckeys = {"char": "loras", "style": "styles"}
        fresh = {}
        for cat in ("char", "style"):
            items, bad = None, None
            try:
                with open(cpaths[cat], "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get(ckeys[cat]), list):
                    items = data[ckeys[cat]]
                else:
                    bad = "档案里没有 %s 列表" % ckeys[cat]
            except Exception as e:
                bad = str(e)[:80]
            if items is None:
                if os.path.exists(cpaths[cat]):
                    # 档案文件存在但读不懂：不能拿内存副本去覆盖磁盘，整批中止
                    self._lora_cat_set_status("已中止：%s 读取失败（%s），未删除任何条目或文件"
                                             % (os.path.basename(cpaths[cat]), bad))
                    messagebox.showerror(
                        "LoRA 档案", "删除已中止：档案 %s 读不出来，为避免覆盖里面的数据，"
                        "条目和文件都没有动。\n\n%s" % (os.path.basename(cpaths[cat]), bad),
                        parent=self.root)
                    return
                items = list(self.char_loras if cat == "char" else self.style_loras)
            fresh[cat] = items

        delete_idx = {"char": set(), "style": set()}
        for r in rows:
            cat = r["catalog"]
            target = None
            for i, x in enumerate(fresh[cat]):
                if i in delete_idx[cat] or not isinstance(x, dict):
                    continue
                if x.get("file") != r["file"]:
                    continue
                if cat == "char":
                    same = "%s · %s" % (x.get("game", ""), x.get("char", "")) == r["display"]
                else:
                    same = x.get("name", "") == r["display"]
                if same:
                    target = i
                    break
            if target is None:   # 显示字段被外部改过时退回按 file 匹配
                for i, x in enumerate(fresh[cat]):
                    if (i not in delete_idx[cat] and isinstance(x, dict)
                            and x.get("file") == r["file"]):
                        target = i
                        break
            if target is not None:
                delete_idx[cat].add(target)

        # 2) 先备份要改的档案，并记下原文；任一备份失败 → 整批中止，不动文件、不改档案
        touched = [cat for cat in ("char", "style") if delete_idx[cat]]
        orig_bytes, baks = {}, []
        for cat in touched:
            p = cpaths[cat]
            if not os.path.exists(p):       # 档案文件本就不存在（用内置数据）：无需备份
                orig_bytes[cat] = None
                continue
            try:
                with open(p, "rb") as f:
                    orig_bytes[cat] = f.read()
            except Exception as e:
                self._lora_cat_set_status("已中止：读取 %s 失败（%s），未删除任何条目或文件"
                                         % (os.path.basename(p), str(e)[:60]))
                messagebox.showerror("LoRA 档案", "删除已中止：读不到档案原文，条目和文件都没有动。\n\n%s" % e,
                                     parent=self.root)
                return
            try:
                bak = self._backup_catalog(p)
            except Exception as e:
                for b in list(baks):       # 撤掉本次刚生成的备份，避免留下让人误会的残件
                    try:
                        os.remove(os.path.join(os.path.dirname(p), b))
                    except Exception:
                        pass
                self._lora_cat_set_status("已中止：备份 %s 失败（%s），未删除任何条目或文件"
                                         % (os.path.basename(p), str(e)[:60]))
                messagebox.showerror("LoRA 档案", "删除已中止：备份档案失败，条目和文件都没有动。\n\n%s" % e,
                                     parent=self.root)
                return
            if not bak:
                self._lora_cat_set_status("已中止：备份 %s 失败，未删除任何条目或文件"
                                         % os.path.basename(p))
                messagebox.showerror("LoRA 档案", "删除已中止：备份档案失败，条目和文件都没有动。",
                                     parent=self.root)
                return
            baks.append(os.path.basename(bak))

        # 3) 只有删除后两个档案都不再引用该文件时才归档；移动失败则保留条目
        remaining = set()
        for cat in ("char", "style"):
            for i, x in enumerate(fresh[cat]):
                if i in delete_idx[cat] or not isinstance(x, dict):
                    continue
                if x.get("file"):
                    remaining.add(x["file"])
        archived, skipped, failed = [], [], []
        try:
            for f in files:
                if f in remaining:
                    continue
                if not os.path.isfile(os.path.join(LORAS_DIR, f)):
                    skipped.append((f, "文件不在 LoRA 目录"))
                    continue
                ok, err, dst = self._archive_lora_file2(f)
                if ok:
                    archived.append((f, dst))
                else:
                    failed.append((f, err))
                    for cat in ("char", "style"):
                        for i, x in enumerate(fresh[cat]):
                            if isinstance(x, dict) and x.get("file") == f:
                                delete_idx[cat].discard(i)

            # 4) 原子写回有改动的档案
            removed_cnt = {"char": 0, "style": 0}
            for cat in touched:
                if not delete_idx[cat]:
                    continue
                kept = [x for i, x in enumerate(fresh[cat]) if i not in delete_idx[cat]]
                self._write_catalog(cpaths[cat], ckeys[cat], kept)
                removed_cnt[cat] = len(delete_idx[cat])
        except Exception as e:
            # 写档失败 → 回滚：归档的文件移回原位，档案恢复成删除前的原文
            not_back = []
            for f, dst in archived:
                try:
                    if dst and os.path.exists(dst):
                        shutil.move(dst, os.path.join(LORAS_DIR, f))
                except Exception:
                    not_back.append((f, dst))
            bad_cat = []
            for cat in touched:
                try:
                    self._restore_catalog_bytes(cpaths[cat], orig_bytes.get(cat))
                except Exception:
                    bad_cat.append(os.path.basename(cpaths[cat]))
            self._reload_lora_catalogs()
            self._lora_catalog_refresh()
            lines = ["写入档案时出错，已回滚到删除前的状态。" if not not_back and not bad_cat
                     else "写入档案时出错，已尝试回滚，但下面列出的部分没能完全恢复，请核对：", "",
                    "出错原因：%s" % e]
            if not_back:
                lines.append("")
                lines.append("⚠ 以下文件没能移回 LoRA 目录，现在仍在归档里，需要的话请手动移回：")
                lines += ["%s → %s" % (f, dst) for f, dst in not_back[:8]]
            if bad_cat:
                lines.append("")
                lines.append("⚠ 以下档案没能恢复原文，请用同目录的「_备份_」文件核对：%s"
                             % "、".join(bad_cat))
            msg = "\n".join(lines)
            self._lora_cat_set_status("写入档案失败，已回滚（归档文件移回 %d 个%s%s）：%s"
                                     % (len(archived) - len(not_back),
                                        "，%d 个未移回" % len(not_back) if not_back else "",
                                        "，%d 个档案未恢复" % len(bad_cat) if bad_cat else "",
                                        str(e)[:60]))
            messagebox.showerror("LoRA 档案", msg, parent=self.root)
            return

        # 5) 重载缓存并刷新全部下拉 / 叠加清单 / 本区列表
        #    叠加清单只清理「实际已移除且已无条目引用」的文件；移动失败被保留的条目不动
        removed_files = set()
        for cat in ("char", "style"):
            for i, x in enumerate(fresh[cat]):
                if cat in touched and i in delete_idx[cat] and isinstance(x, dict) and x.get("file"):
                    removed_files.add(x["file"])
        removed_files -= remaining
        self._reload_lora_catalogs(removed_files=removed_files)
        self._lora_catalog_refresh()
        removed = removed_cnt["char"] + removed_cnt["style"]
        parts = ["移除 %d 条（角色 %d / 风格 %d）" % (removed, removed_cnt["char"], removed_cnt["style"]),
                 "归档 %d 个文件" % len(archived)]
        if skipped:
            parts.append("跳过 %d 个文件移动（%s）"
                         % (len(skipped), "、".join(f for f, _ in skipped[:3])))
        if failed:
            parts.append("移动失败 %d 个（条目已保留）：%s"
                         % (len(failed), "、".join(f for f, _ in failed[:3])))
        if baks:
            parts.append("备份 %s" % "、".join(baks))
        text = "；".join(parts)
        self._lora_cat_set_status(text)
        if failed:
            messagebox.showwarning(
                "LoRA 档案", "以下文件移动失败，对应条目已保留：\n"
                + "\n".join("%s：%s" % (f, e) for f, e in failed[:5]), parent=self.root)

    def _lora_cat_set_status(self, text):
        self.lora_cat_status.config(text=text)
        self.set_status(text)

    # ---------- 提示词预设（加号行） ----------
    @staticmethod
    def _preset_search_words(text):
        """搜索词拆成多个关键词（全小写，空格分隔）；空 → []。"""
        return [w.lower() for w in str(text or "").split() if w]

    @staticmethod
    def _preset_search_hit(p, words):
        """一条预设是否命中全部关键词：范围 = 名字 / 分组名 / 正向正文 / 反向正文，不分大小写。"""
        hay = " ".join((str(p.get("name") or ""), _preset_group(p),
                        str(p.get("positive") or ""), str(p.get("negative") or ""))).lower()
        return all(w in hay for w in words)

    def _preset_search_hits(self, words):
        """全库命中的 [(显示文案, 预设), ...]，保持 _preset_choices 的分组顺序。"""
        return [(d, p) for d, p in self._preset_choices if self._preset_search_hit(p, words)]

    def _preset_row_choices(self, row):
        """本行预设下拉的候选：本页有搜索词 → 全库命中的预设（不看分类下拉）；
        搜索为空 → 按本行分类筛（分类 = 全部 就是全量；自定义分组不属于任何分类，只在「全部」里）。"""
        sv = row.get("search_var")
        if sv is not None:
            words = self._preset_search_words(sv.get())
            if words:
                return self._preset_search_hits(words)
        module = PRESET_CATEGORY_MODULE.get((row["cat_var"].get() if row.get("cat_var") else "") or "")
        if not module:
            return self._preset_choices
        return [(d, p) for d, p in self._preset_choices if _preset_module(_preset_group(p)) == module]

    @staticmethod
    def _preset_row_set_values(row, choices):
        """只换本行下拉的候选、不动当前选中文字（搜索时用：选中项被过滤掉也保留显示与已加的提示词）。"""
        row["choices"] = choices
        row["combo"].configure(values=[d for d, _p in choices])

    def _preset_search_refresh(self, ctx=None):
        """按某页的搜索框重刷该页所有预设行的候选与「匹配 N 条」：只改候选，不套用预设、不改提示词 / 选中项。"""
        ctx = self._p1ctx if ctx is None else ctx
        if not ctx:
            return
        words = self._preset_search_words(ctx["preset_search_var"].get())
        hits = self._preset_search_hits(words) if words else None
        for row in ctx.get("_preset_rows") or []:
            self._preset_row_set_values(row, self._preset_row_choices(row))
        ctx["preset_search_count"].config(text=("匹配 %d 条" % len(hits)) if hits is not None else "")

    @staticmethod
    def _preset_row_show_choices(row, choices, keep=None):
        """把候选列表写进这一行的下拉（keep = 要保持选中的下标；None = 清空）。"""
        row["choices"] = choices
        row["combo"].configure(values=[d for d, _p in choices])
        if keep is None:
            row["var"].set("")
        else:
            row["combo"].current(keep)

    def _preset_row_set_category(self, row):
        """某一行的「分类」下拉选中后：本行预设下拉只列该分类（模块）的预设。
        * 本行当前持有的预设不属于这个分类 → 先撤回本行加进正 / 反向词框的词并清空，状态条说明；
        * 属于这个分类（或分类 = 全部）→ 选中项尽量保留（按索引 + 名字/分组对上才留，对不上就清空）。
        分类值每行独立、只在内存；别的行不受影响。"""
        cat = row["cat_var"].get()
        k = self._preset_rows.index(row) + 1 if row in self._preset_rows else 0
        choices = self._preset_row_choices(row)
        old = row["choices"] if row.get("choices") is not None else self._preset_choices
        i = row["combo"].current()
        o = old[i][1] if 0 <= i < len(old) else None
        keep = None
        if o is not None:
            keep = next((j for j, (d, p) in enumerate(choices)
                         if p is o or (p.get("name") == o.get("name")
                                       and _preset_group(p) == _preset_group(o))), None)
        notes = []
        s = row.get("slot")
        module = PRESET_CATEGORY_MODULE.get(cat)
        if s and module and s.get("module") != module:
            removed, skipped = self._slot_withdraw_row(row)
            keep = None
            notes.append("分类换成「%s」：本行原有的「%s」不属于这个分类，已撤回它加的 %d 个词%s并清空"
                         % (cat, s.get("name", ""), removed, "（另 %d 个词已被改动，原样保留）" % skipped if skipped else ""))
        self._preset_row_show_choices(row, choices, keep)
        notes.insert(0, "第 %d 行分类「%s」：预设下拉列 %d 条" % (k, cat, len(choices)))
        self.set_status(" · ".join(notes))

    def _sync_preset_choices(self):
        """把 self.presets 按分组排好 → self._preset_choices=[(显示文案, 预设), ...]，并刷新每一行下拉
        （每行按自己的分类筛过：分类 = 全部 就是全量，否则只列该模块的）。
        刷新后各行当前选中的那条尽量保持（按索引 + 名字/分组对上才保留，对不上就清空）。"""
        known = {g: i for i, g in enumerate(PRESET_GROUPS)}
        order, custom = [], {}
        for p in self.presets:
            g = _preset_group(p)
            k = known.get(g, len(known) + custom.setdefault(g, len(custom)))
            order.append((k, g, p))
        choices, seen = [], set()
        for _k, g, p in sorted(order, key=lambda t: t[0]):   # 稳定排序：组内保持原顺序
            label = _preset_label(g, p.get("name"))
            n = 2
            while label in seen:                               # 重名时显示文案去重，映射仍按索引
                label = "%s（%d）" % (label, n); n += 1
            seen.add(label)
            choices.append((label, p))
        old = self._preset_choices
        self._preset_choices = choices
        p2rows = (getattr(self, "_p2ctx", None) or {}).get("_preset_rows") or []
        for row in list(self._preset_rows) + [r for r in p2rows if r not in self._preset_rows]:
            old_row = row["choices"] if row.get("choices") is not None else old
            i = row["combo"].current()
            keep = None
            new_row = self._preset_row_choices(row)
            if 0 <= i < len(old_row):
                o = old_row[i][1]
                keep = next((j for j, (d, p) in enumerate(new_row)
                             if p is o or (p.get("name") == o.get("name")
                                           and _preset_group(p) == _preset_group(o))), None)
            sv = row.get("search_var")
            if (keep is None and sv is not None and self._preset_search_words(sv.get())
                    and row["var"].get()):
                # 搜索把当前选中项藏起来：只换候选，不取消选中（清空搜索即恢复）
                self._preset_row_set_values(row, new_row)
            else:
                self._preset_row_show_choices(row, new_row, keep)
        for _c in (getattr(self, "_p1ctx", None), getattr(self, "_p2ctx", None)):
            if _c:
                self._preset_search_refresh(_c)

    def _preset_row_sel(self, row=None):
        """某行（默认第 1 行）当前选中的预设：按本行候选的索引取，不按显示字符串反查；没选返回 None。"""
        row = self._preset_rows[0] if row is None else row
        i = row["combo"].current()
        choices = row["choices"] if row.get("choices") is not None else self._preset_choices
        return choices[i][1] if 0 <= i < len(choices) else None

    def _preset_row_show(self, name):
        """让第 1 行显示指定名字的预设（在本行候选里按索引定位）。
        搜索把候选过滤掉了 → 临时补进本行候选并选中（行上照常显示预设名，清空搜索后按分类恢复）；
        没有搜索词时本行分类筛掉了它 → 仍按旧行为清空。"""
        row = self._preset_rows[0]
        choices = row["choices"] if row.get("choices") is not None else self._preset_choices
        j = next((i for i, (_d, p) in enumerate(choices) if p.get("name") == name), None)
        if j is None and name in self.preset_map:
            j = self._preset_row_force_show(row, self.preset_map[name])
        if j is None:
            self.preset_var.set("")
        else:
            self.preset_combo.current(j)

    def _preset_row_force_show(self, row, preset):
        """套用预设组 / 保存预设时把一条预设落到本行，返回候选下标（2026-12-06 第四阶段）：
        * 本行候选里已有（按名字）→ 直接返回下标；
        * 搜索框有关键词、这条被过滤掉了 → 临时补进本行候选（显示文案沿用全库标签）并返回下标，
          行上照常显示预设名、保持选中（current 有效）；清空 / 改动搜索词后由 _preset_search_refresh
          按搜索 / 分类规则重建候选，选中的文字保留，清空搜索即恢复可点；
        * 没有搜索词（本行分类筛掉了）或全库没有这条 → None（沿用旧行为）。"""
        name = str((preset or {}).get("name") or "")
        choices = list(row.get("choices") or [])
        j = next((k for k, (_d, q) in enumerate(choices) if q.get("name") == name), None)
        if j is not None:
            return j
        sv = row.get("search_var")
        if sv is None or not self._preset_search_words(sv.get()):
            return None
        label = next((d for d, q in self._preset_choices if q.get("name") == name), None)
        if label is None:
            return None
        choices.append((label, preset))
        self._preset_row_set_values(row, choices)
        return len(choices) - 1

    def _apply_preset(self, row=None):
        """任一行选中一条预设（槽位模型，2026-12-06）。按顺序执行：
          1. 先撤回本行上一次加的词（同一行改选 = 替换，不残留旧词）；
          2. 互斥：选的是上衣 / 下装 / 鞋子 → 其它行里的「整套」撤回并清空那一行；选的是整套 → 其它行里的上衣 / 下装 / 鞋子撤回并清空；
             选的是动作 / 表情 / 视角 / 场景 / 人数 → 其它行里同模块的撤回并清空（同类只留一个；模块清单见 PRESET_MODULES）；
             配饰 / 体型 / 消除不做同模块替换（可以同选；体型可叠加，2026-12-06 起）；
          3. 选的是动作 / 视角 → 其它行里衣物类（整套 / 上衣 / 下装 / 鞋子）已加进去的姿势 / 构图词（PRESET_POSE_VIEW_TAGS）逐个撤回；
          3.5 预设带 drop 字段（「选中时拿掉的词」，逗号分隔）→ 从正向提示词框里按裸标签拿掉这些词各一处（`(solo:1.2)` 也算 solo；
             只动框里已有的词，预设自己马上要加的词不受影响），实际拿掉的记进本行 slot["dropped"]，撤回这一行时补回
             （_slot_withdraw_row：改选 / 删行 / 被顶掉都走它；_preset_slots_reset 清场不补）；没有 drop 字段的预设这一步不做；
          4. 追加新预设：正向词沿用现有加权 + 按裸标签去重规则（`(smile:1.2)` 与 `smile` 算同一个词，保留先出现的——
             提示词框里已有的文字一字不动）；只要有行持有动作 / 视角预设，衣物类预设的姿势 / 构图词不加；
             预设 negative 里裸标签已出现在「各预设行加进正向词框的标签」里的词不加（避免自相矛盾；基础文字和用户手打的
             正向词不参与判定），其余原样追加进负向词框；
          5. 记录本行的贡献：预设名 / 分组 / 模块、加进正 / 反向词框的标签（最终写法，如 (smile:1.32)）、
             插入前的文本 + 插入的原文块（撤回时快路径用）、选中期间从正向框拿掉的词（dropped，没有 drop 字段 → 空列表）。
        同一条预设、同一档位、这一行加的词还一字不差在原处、拿掉的词也确实不在框里 → 什么都不做（光标不动），只提示「未新增」。
        正向词按「预设优先级」加权（2026-12-06 新规则：只抬作者已标 >1.0 的关键标签，按模块加固定增量再封顶，
        表头词不加权；普通档原样），反向词原样追加。没有新词时不改写输入框。"""
        p = self._preset_row_sel(row)
        if not p:
            self.set_status("请先选择一个预设")
            return
        row = self._preset_rows[0] if row is None else row
        self._preset_last_row = row                 # 记最后一次成功选中的行（第一页「删除」按钮已移除，保留给测试 / 旧调用）
        tier = self.preset_weight()
        group = _preset_group(p)
        module = _preset_module(group)
        name = str(p.get("name", ""))
        pos0, neg0 = self.pos.get("1.0", "end"), self.neg.get("1.0", "end")
        old = row.get("slot")
        drop_pose = module in PRESET_CLOTHING_MODULES and self._pose_module_held(exclude=row)
        # 「同一条」= 同一个预设对象，或名字 / 分组 / 正反向内容都相同（同名不同内容的两条算改选）
        same = bool(old) and (old.get("preset") is p or (
            old.get("name") == name and old.get("group") == group
            and str((old.get("preset") or {}).get("positive") or "").strip() == str(p.get("positive") or "").strip()
            and str((old.get("preset") or {}).get("negative") or "").strip() == str(p.get("negative") or "").strip()))
        if (same and old.get("tier") == tier
                and bool(old.get("pose_dropped")) == drop_pose
                and self._slot_intact(self.pos, old.get("pos"), old.get("pos_ins"))
                and self._slot_intact(self.neg, old.get("neg"), old.get("neg_ins"))
                and not self._dropped_back_in_box(old.get("dropped"))):
            self.set_status("预设「%s」的这些词已在提示词里，未新增" % name)
            return
        notes = []
        # 1. 先撤回本行上一次的贡献
        if old:
            removed, skipped = self._slot_withdraw_row(row)
            if not same:                             # 同一条重选：撤回又加回去，不用提示
                notes.append(self._slot_replace_note(row, old.get("name", ""), removed, skipped))
        # 2. 互斥
        notes += self._slot_evict(module, row)
        # 3. 选了动作 / 视角 → 衣物行里的姿势 / 构图词撤回
        if module in PRESET_POSE_MODULES:
            notes += self._slot_strip_pose_tags(row)
        # 3.5 预设带 drop：选中期间从正向框里拿掉这些词（基础词 solo 和「两个女」打架），记进本行 slot，撤回时补回
        dropped = self._slot_drop_from_box(self.pos, _preset_drop_tags(p))
        if dropped:
            notes.append("选中期间先拿掉正向里的 %s（取消选择会补回）" % "、".join(r for _k, r in dropped))
        # 4. 追加
        pos_new, pos_ins, (_sk, n_pose) = self._slot_append(self.pos, p.get("positive", ""), p, tier, drop_pose=drop_pose)
        # 反向词撞车判定只看「各预设行加进正向词框的标签」（含本行刚加的），用行记录的 slot 标签按裸标签比较；
        # 基础文字和用户手打的正向词不参与（否则「胸像」这类反向 full body 的预设压不过基础词里的 full body）
        pos_keys = self._slot_positive_keys(pos_new)
        neg_new, neg_ins, (n_conflict, _np) = self._slot_append(self.neg, p.get("negative", ""), None, 0, skip_keys=pos_keys)
        if n_pose:
            notes.append("衣物预设的姿势 / 构图词 %d 个未加（已有%s预设）" % (n_pose, self._held_pose_names(row)))
        if n_conflict:
            notes.append("反向 %d 个词与正向撞车，未加" % n_conflict)
        # 5. 记录本行的贡献（0 新增也记：这一行当前持有这个模块的预设）
        row["slot"] = {"name": name, "group": group, "module": module, "preset": p, "tier": tier, "pose_dropped": drop_pose,
                       "pos": pos_new, "neg": neg_new, "pos_ins": pos_ins, "neg_ins": neg_ins, "dropped": dropped}
        # 「新增」按相对操作前文本的净变化算（撤回又加回的不算新词）
        keys0 = {_bare_tag_key(t) for t in self._split_tags(pos0)}
        nkeys0 = {_bare_tag_key(t) for t in self._split_tags(neg0)}
        n_pos = sum(1 for t in pos_new if _bare_tag_key(t) not in keys0)
        n_neg = sum(1 for t in neg_new if _bare_tag_key(t) not in nkeys0)
        if not n_pos and not n_neg:
            head = "预设「%s」的这些词已在提示词里，未新增" % name
            if self.pos.get("1.0", "end") != pos0 or self.neg.get("1.0", "end") != neg0:
                notes.insert(0, "已按当前设置重新加入")
        else:
            parts = []
            parts.append("正向新增 %d 词" % n_pos if n_pos else "正向词已在提示词里")
            if p.get("negative", "").strip():
                parts.append("反向新增 %d 词" % n_neg if n_neg else "反向词已在提示词里")
            if n_pos and _priority_params(tier)[0] > 0:
                parts.append("已按优先级加权（%s，上限 %s）" % (PRESET_PRIORITY_OPTIONS[_priority_index(tier)][0], _fmt_weight(_priority_params(tier)[1])))
            head = "已追加预设「%s」（%s）· %s" % (name, group, " · ".join(parts))
        self.set_status(" · ".join([head] + notes))

    # ---------- 槽位模型：每行记住自己加了什么，改选 / 删行 / 被替换时撤回 ----------
    def _slot_withdraw_row(self, row):
        """撤回 row 这一行的全部贡献（正向 + 负向），并清掉记录。返回 (实际撤回的词数, 没匹配上、原样保留的词数)。
        这一行选中期间按 drop 从正向框拿掉的词在这里补回（slot["dropped"]）——改选 / 删行 / 被同模块顶掉 / 整套 ↔ 单品互斥
        / 换分类都走这一个入口；只有 _preset_slots_reset（清场）不补。补回的词不计入返回的词数。"""
        s = row.get("slot")
        if not s:
            return 0, 0
        rp, sp, _pi = self._slot_take_back(self.pos, s.get("pos"), s.get("pos_ins"))
        rn, sn, _ni = self._slot_take_back(self.neg, s.get("neg"), s.get("neg_ins"))
        self._slot_restore_dropped(s.get("dropped"))
        row["slot"] = None
        return rp + rn, sp + sn

    @staticmethod
    def _slot_drop_from_box(widget, tags):
        """预设带 drop 时：从 widget（正向提示词框）里拿掉 tags 各一处（_drop_tags_from_text：按裸标签匹配，`(solo:1.2)` 也算），
        改写输入框，返回 [(归一键, 实际拿掉的那段原文), ...]——框里没有的词不记。tags 为空 / 一个都没拿掉 → 不改写输入框、返回 []。"""
        if not tags:
            return []
        cur = widget.get("1.0", "end")
        new, dropped = _drop_tags_from_text(cur, tags)
        if dropped:
            _set_text(widget, (new[:-1] if new.endswith("\n") else new) if new.strip() else "")   # get 自带收尾换行：去掉再写回才逐字节一致
        return dropped

    def _dropped_back_in_box(self, dropped):
        """这一行选中期间拿掉的词里，有没有已经又回到正向框里的（用户手打回来 / 别的行加进来）→ True（此时重选同一条要重新拿掉）。"""
        if not dropped:
            return False
        have = {_bare_tag_key(t) for t in self._split_tags(self.pos.get("1.0", "end"))}
        return any(k in have for k, _r in dropped)

    def _slot_restore_dropped(self, dropped):
        """把这一行选中期间从正向框拿掉的词补回正向词末尾：框里已经有同一个标签（按归一键，`(solo:1.2)` 与 `solo` 算同一个）就不重复加；
        有原文形式（如 (solo:1.2)）就用原文形式，没有就用归一键。返回实际补回的个数；没有要补的 → 不改写输入框。"""
        if not dropped:
            return 0
        cur = self.pos.get("1.0", "end")
        have = {_bare_tag_key(t) for t in self._split_tags(cur)}
        add = []
        for k, raw in dropped:
            if k in have:
                continue
            have.add(k)
            add.append(raw or k)
        if not add:
            return 0
        new, _n = App._append_prompt_texts(cur, add)
        _set_text(self.pos, new)
        return len(add)

    @staticmethod
    def _slot_intact(widget, tags, ins):
        """这一行加进 widget 的词是否还一字不差地在原处（快路径成立；这一行没加过词也算）。"""
        if not list(tags or []):
            return True
        return bool(ins) and widget.get("1.0", "end") == ins[0].rstrip() + ins[1] + "\n"   # Text 框 get 自带收尾换行

    def _slot_take_back(self, widget, tags, ins, keep=()):
        """把这一行加进 widget 的 tags 撤回（keep = 按位置保留下来的下标，保留下来的词重新接回原位）。
        返回 (实际删掉的个数, 没匹配上的个数, 新的插入块信息 or None)。
        * 快路径：文本框当前内容 == 插入前文本 + 插入块（原文一字不差）→ 直接还原成插入前文本；
        * 否则（用户之后又改过文字）逐个标签删（_tag_remove_once：只删「前面紧跟分隔符且后面是分隔符 / 结尾」的那一次
          完整匹配，行首删标签和后面的一个分隔符），匹配不上就跳过；除被删标签外，用户文字的任何字符、空格、换行原样保留。"""
        tags = list(tags or [])
        keep_set = set(keep)
        drop = [t for i, t in enumerate(tags) if i not in keep_set]
        keep_tags = [t for i, t in enumerate(tags) if i in keep_set]
        if not drop:
            return 0, 0, ins
        cur = widget.get("1.0", "end")
        if App._slot_intact(widget, tags, ins):                     # 快路径：当前内容 = 插入前文本 + 插入块
            before = ins[0]
            if keep_tags:
                new, _n = App._append_prompt_texts(before, [", ".join(keep_tags)])
                _set_text(widget, new)
                return len(drop), 0, (before, new[len(before.rstrip()):])
            _set_text(widget, before[:-1] if before.endswith("\n") else before)   # Text 框 get 自带收尾换行：去掉再写回才逐字节一致
            return len(drop), 0, None
        removed = skipped = 0
        hint = len(ins[0]) if ins else None
        for t in drop:
            cur, hit = _tag_remove_once(cur, t, hint)
            if hit:
                removed += 1
            else:
                skipped += 1
        if removed:
            _set_text(widget, (cur[:-1] if cur.endswith("\n") else cur) if cur.strip() else "")   # get 自带收尾换行：去掉再写回才逐字节一致
        return removed, skipped, (ins if not removed else None)

    def _slot_append(self, widget, text, preset, tier, skip_keys=None, drop_pose=False):
        """把一条预设的词接到 widget 现有内容之后，返回 (新加的标签列表, 插入块信息 or None, (因 skip_keys 跳过的词数, 因 drop_pose 跳过的词数))。
        * 加权 + 去重沿用现有规则：tier 档位增量 > 0 且给了 preset → _weighted_preset_tags；去重按裸标签，保留先出现的
          （`(smile:1.2)` 与 `smile` 算同一个词）；已有文字原文一字不动，接法同 _append_prompt_texts；
        * skip_keys：裸标签在这个集合里的词不加（负向词与正向撞车）；drop_pose：裸标签在姿势 / 构图词表里的不加（衣物行）；
        * 0 新增时不改写输入框（光标不动）。"""
        if preset is not None and _priority_params(tier)[0] > 0:
            tags = _weighted_preset_tags(preset, tier)
        else:
            tags = self._split_tags(text)
        before = widget.get("1.0", "end")
        seen = {_bare_tag_key(t) for t in self._split_tags(before)}
        new, n_skip, n_pose = [], 0, 0
        for t in tags:
            k = _bare_tag_key(t)
            if k in seen:
                continue
            if skip_keys and k in skip_keys:
                n_skip += 1
                seen.add(k)
                continue
            if drop_pose and _is_pose_view_tag(t):
                n_pose += 1
                continue
            seen.add(k)
            new.append(t)
        if not new:
            return [], None, (n_skip, n_pose)
        joined, _n = App._append_prompt_texts(before, [", ".join(new)])
        _set_text(widget, joined)
        return new, (before, joined[len(before.rstrip()):]), (n_skip, n_pose)

    def _slot_replace_note(self, row, old_name, removed, skipped):
        k = self._preset_rows.index(row) + 1 if row in self._preset_rows else 0
        if not removed:
            return "已替换第 %d 行的「%s」（它加的词已不在提示词里）" % (k, old_name)
        tail = "（另 %d 个词已被改动，原样保留）" % skipped if skipped else ""
        return "已替换第 %d 行的「%s」，撤回 %d 个词%s" % (k, old_name, removed, tail)

    def _pose_module_held(self, exclude=None):
        """是否有任何一行（除 exclude 外）当前持有姿势类模块（PRESET_POSE_MODULES：动作 / 视角）的预设。"""
        return any((r.get("slot") or {}).get("module") in PRESET_POSE_MODULES
                   for r in self._preset_rows if r is not exclude)

    def _held_pose_names(self, exclude=None):
        """其它行当前持有的姿势类模块名（动作 / 视角，去重），给状态条文案用；没有 → 空串。"""
        held = {(r.get("slot") or {}).get("module") for r in self._preset_rows if r is not exclude} & set(PRESET_POSE_MODULES)
        return "、".join(m for m in PRESET_POSE_MODULES if m in held)

    def _slot_evict(self, module, row):
        """互斥（对 row 以外的行生效）：上衣 / 下装 / 鞋子 ↔ 整套 互斥；同一模块（PRESET_MODULES）同类只留一个。
        命中的行：撤回它的贡献并清空它的下拉（恢复未选）。返回状态条要显示的说明列表。"""
        notes = []
        for r in list(self._preset_rows):
            s = r.get("slot")
            if r is row or not s:
                continue
            sm = s.get("module")
            if module in ("上衣", "下装", "鞋子") and sm == "整套":
                head = "已替换整套衣物「%s」" % s.get("name", "")
            elif module == "整套" and sm in ("上衣", "下装", "鞋子"):
                head = "已移除%s「%s」（与整套衣物不同时用）" % (PRESET_MODULE_LABEL.get(sm, sm), s.get("name", ""))
            elif module in PRESET_MODULES and sm == module:      # 同模块（动作 / 表情 / 整套 / 上衣 / 下装 / 鞋子 / 视角 / 场景 / 人数，见 PRESET_MODULES）同类只留一个
                head = "已替换第 %d 行的「%s」（同类只留一个）" % (self._preset_rows.index(r) + 1, s.get("name", ""))
            else:
                continue
            removed, _skipped = self._slot_withdraw_row(r)
            r["var"].set("")
            notes.append(head + ("，撤回 %d 个词" % removed if removed else ""))
        return notes

    def _slot_strip_pose_tags(self, exclude=None):
        """选中动作预设时：其它行里衣物类模块（整套 / 上衣 / 下装 / 鞋子）已经加进去的、裸标签在姿势 / 构图词表里的标签
        逐个撤回，并更新那一行的记录（衣物里的其它词保留；动作预设自己的词不受影响）。"""
        notes = []
        for r in list(self._preset_rows):
            s = r.get("slot")
            if r is exclude or not s or s.get("module") not in PRESET_CLOTHING_MODULES:
                continue
            tags = list(s.get("pos") or [])
            keep = [i for i, t in enumerate(tags) if not _is_pose_view_tag(t)]
            if len(keep) == len(tags):
                continue
            removed, _skipped, ins = self._slot_take_back(self.pos, tags, s.get("pos_ins"), keep)
            s["pos"], s["pos_ins"] = [tags[i] for i in keep], ins
            if removed:
                notes.append("已去掉衣物预设「%s」里的姿势 / 构图词 %d 个" % (s.get("name", ""), removed))
        return notes

    def _preset_slots_reset(self):
        """提示词框被整体清空 / 替换时调用：所有行的记录清掉，加过词的行下拉恢复未选。
        不补回各行按 drop 拿掉的词（slot["dropped"]）——框是被清空 / 整个重写的，补回去反而多出词。"""
        for r in self._preset_rows:
            if r.get("slot"):
                r["var"].set("")
            r["slot"] = None

    def _slot_negative_tags(self):
        """当前由预设行加进负向词框的标签（按行、按加入顺序）。"""
        out = []
        for r in self._preset_rows:
            s = r.get("slot")
            if s:
                out += list(s.get("neg") or [])
        return out

    def _slot_positive_keys(self, extra=None):
        """各预设行加进正向词框的标签的裸标签键（按行记录的 slot 标签算，不读输入框；extra = 本行刚加、还没记进 slot 的标签）。
        基础文字和用户手打的正向词不在这里面 —— 反向词撞车判定只用这个集合。"""
        keys = {_bare_tag_key(t) for t in (extra or [])}
        for r in self._preset_rows:
            s = r.get("slot")
            if s:
                keys.update(_bare_tag_key(t) for t in (s.get("pos") or []))
        return keys

    def _held_preset_modules(self):
        """当前各预设行持有的模块集合（整套 / 上衣 / 动作 / 视角 / 场景 / 体型 …）；没有行持有预设 → 空集合。"""
        return {(r.get("slot") or {}).get("module") for r in self._preset_rows} - {None}

    def _slot_negative_conflicts(self, neg, pos=None):
        """生成时兜底：预设行加进负向词框的标签，裸标签出现在「各预设行加进正向词框的标签」里 → 从发给 ComfyUI 的负向词里去掉它。
        只和行记录的 slot 正向标签比（_slot_positive_keys）：基础文字和用户手打的正向词不参与判定；
        负向词框显示不变；不是预设行加的（用户手打的）负向词永远不动。pos 参数保留兼容，不再参与判定。"""
        keys = self._slot_positive_keys()
        out = str(neg or "")
        if not out or not keys:
            return out
        for r in self._preset_rows:
            s = r.get("slot")
            if not s:
                continue
            ins = s.get("neg_ins")
            hint = len(ins[0]) if ins else None
            for t in s.get("neg") or []:
                if _bare_tag_key(t) in keys:
                    out, _hit = _tag_remove_once(out, t, hint)
        return out

    def preset_weight(self):
        """当前「预设优先级」的档位下标（0 普通 / 1 强（推荐）/ 2 最强）；下拉显示文案查不到时按 0（不加权）。
        返回值同时作为第 2 页快照的 preset_w，不再是倍率。"""
        return self._preset_weight_from_text(self.preset_weight_var.get())

    @staticmethod
    def _preset_weight_from_text(text):
        for i, (t, _b, _cap) in enumerate(PRESET_PRIORITY_OPTIONS):
            if str(text) == t:
                return i
        return 0

    @staticmethod
    def _append_prompt_texts(base, additions, tier=0, presets=None):
        """把预设带来的词接到已有文字末尾，返回 (新文本, 新增词数)。
        * 已有文字原文一字不动：换行、中文逗号、分号、有意重复的标签都保留；
        * 只对预设的新词去重（已在原文里出现过 / 多个预设之间重复，忽略大小写与空格），
          去重键 = 裸标签（_bare_tag_key）：`(smile:1.2)` 与 `smile` 算同一个词，保留先出现的；
        * tier ≠ 0 时正向词按新规则加权（_weighted_preset_tags；presets 是与 additions 一一对应的预设 dict，
          用来按 group 取模块系数；不传 presets 就不加权）；反向词调用时不传 tier，原样追加；
        * 已有文字末尾是逗号 / 分号：直接接在后面，不补逗号；末尾的换行 / 空白（Text 框自带的收尾换行）接之前去掉；
        * 已有文字为空（或全是空白）：直接写新词。"""
        base = str(base or "")
        if not base.strip():
            new = App._fresh_prompt_tags([], additions, tier, presets)
            return ", ".join(new), len(new)
        new = App._fresh_prompt_tags(App._split_tags(base), additions, tier, presets)
        if not new:
            return base, 0
        head = base.rstrip()
        if head and head[-1] in ",;":
            joined = head + " " + ", ".join(new)
        elif head and head[-1] in "，；":
            joined = head + ", ".join(new)
        else:
            joined = head + ", " + ", ".join(new)
        return joined, len(new)

    @staticmethod
    def _fresh_prompt_tags(existing_tags, additions, tier=0, presets=None):
        """additions 里 existing_tags 还没有的标签（按裸标签比较，忽略大小写与空格），按出现顺序，内部也去重。
        tier ≠ 0 且给了 presets 时先按新规则加权（_weighted_preset_tags）再去重；去重键 = 裸标签归一（小写、去空格）。"""
        seen = {_bare_tag_key(t) for t in existing_tags}
        out = []
        for i, x in enumerate(additions):
            p = presets[i] if presets and i < len(presets) and presets[i] else None
            if p is not None and _priority_params(tier)[0] > 0:
                tags = _weighted_preset_tags(p, tier)
            else:
                tags = App._split_tags(x)
            for t in tags:
                k = _bare_tag_key(t)
                if k not in seen:
                    seen.add(k)
                    out.append(t)
        return out

    def _preset_rows_layout(self):
        """第 2 行起每行两个并排（省高度）：第 k 个额外行放第 k//2 行、k%2 列。"""
        for k, r in enumerate(self._preset_rows[1:]):
            r["frame"].grid(row=k // 2, column=k % 2, sticky="ew",
                            padx=(0, 4) if k % 2 == 0 else (0, 0), pady=2)
        for c in (0, 1):
            self.preset_more.columnconfigure(c, weight=1, uniform="preset_row")

    def _preset_row_add(self):
        """点「＋」：在下方新增一行（分类下拉 + 下拉 + ×），只存内存不写文件；到上限时「＋」置灰并提示。"""
        if len(self._preset_rows) >= PRESET_MAX_ROWS:
            self.set_status("预设行最多 %d 行" % PRESET_MAX_ROWS)
            self._preset_rows_set_enabled()
            return
        f = tk.Frame(self.preset_more, bg=BG)
        btn = tk.Button(f, text="×", bg=BG, fg=GRAY, relief="solid", bd=1, highlightthickness=0,
                       font=("Microsoft YaHei UI", 9), cursor="hand2", width=2, padx=2, pady=1)
        btn.pack(side="left")
        # 分类只读窄下拉（每行独立、只在内存；默认「全部」）：放在预设下拉前面
        cat_var = tk.StringVar(value=PRESET_CATEGORY_ALL)
        cat_combo = ttk.Combobox(f, textvariable=cat_var, state="readonly",
                                 values=list(PRESET_CATEGORY_OPTIONS), width=PRESET_CATEGORY_WIDTH)
        cat_combo.pack(side="left", padx=(2, 2))
        var = tk.StringVar()
        combo = ttk.Combobox(f, textvariable=var, state="readonly",
                             values=[], width=PRESET_COMBO_WIDTH)
        combo.pack(side="left", fill="x", expand=True, padx=(2, 0))
        row = {"frame": f, "var": var, "combo": combo, "btn": btn, "slot": None,
               "cat_var": cat_var, "cat_combo": cat_combo, "choices": None,
               "ctx": getattr(self, "_swap_ctx", None),
               "search_var": getattr(self, "preset_search_var", None)}
        btn.configure(command=lambda r=row: self._row_call(r, self._preset_row_remove, r))
        combo.bind("<<ComboboxSelected>>", lambda e, r=row: self._row_call(r, self._apply_preset, r))
        cat_combo.bind("<<ComboboxSelected>>", lambda e, r=row: self._row_call(r, self._preset_row_set_category, r))
        self._preset_rows.append(row)
        self._preset_row_show_choices(row, self._preset_row_choices(row))
        self._preset_rows_layout()
        self._preset_rows_set_enabled()
        self.set_status("已加一行预设（第 %d / %d 行）· 在这一行选的预设会追加到提示词后面"
                        % (len(self._preset_rows), PRESET_MAX_ROWS))

    def _preset_row_remove(self, row):
        """点「×」删掉这一行：先撤回这一行加进正 / 反向词框的词（用户后来改过的词匹配不上就原样保留），再删行。
        其它行的记录跟着各自的行走，不用挪。"""
        if len(self._preset_rows) <= 1:
            return
        if row.get("btn") is None:      # 第 1 行没有 ×（它的框里是 ＋ 按钮），界面上删不到；被代码调用时也不动
            return
        removed, skipped = self._slot_withdraw_row(row)
        if row in self._preset_rows:
            self._preset_rows.remove(row)
        row["frame"].destroy()
        self._preset_rows_layout()
        self._preset_rows_set_enabled()
        if removed:
            tail = "已撤回这一行加的 %d 个词" % removed + ("（另 %d 个词已被改动，原样保留）" % skipped if skipped else "")
        elif skipped:
            tail = "这一行加的词已被改动，提示词没动"
        else:
            tail = "这一行没有加过词"
        self.set_status("已删一行预设（剩 %d 行）· %s" % (len(self._preset_rows), tail))

    def _preset_rows_set_enabled(self):
        """整块加号行的可用状态：下拉 / 分类下拉固定 readonly、× 固定 normal；到行数上限「＋」置灰，删行后恢复。"""
        full = len(self._preset_rows) >= PRESET_MAX_ROWS
        for r in self._preset_rows:
            r["combo"].configure(state="readonly")
            if r.get("cat_combo") is not None:
                r["cat_combo"].configure(state="readonly")
            if r.get("btn") is not None:
                r["btn"].configure(state="normal")
        self.preset_add_btn.configure(state="disabled" if full else "normal")

    # ---------- 提示词预设多选组合（第一页已不再显示入口，函数保留可调） ----------
    @staticmethod
    def _split_tags(text):
        return [t.strip() for t in re.split(r"[,，;；\n]+", text or "") if t.strip()]

    def _merge_prompt_texts(self, base, additions):
        """按出现顺序合并提示词，重复标签（忽略大小写/空格）只保留第一个。"""
        seen, out = set(), []
        for t in self._split_tags(base) + [t for x in additions for t in self._split_tags(x)]:
            k = t.lower().replace(" ", "")
            if k not in seen:
                seen.add(k)
                out.append(t)
        return ", ".join(out)

    def _preset_combine_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("多选组合提示词预设")
        win.configure(bg=BG)
        win.geometry("560x520")
        win.transient(self.root)
        tk.Label(win, text="多选组合提示词预设（按住 Ctrl 多选，按列表顺序合并，重复标签自动去重）",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=12, pady=(10, 4))
        sf = tk.Frame(win, bg=BG); sf.pack(fill="x", padx=12)
        tk.Label(sf, text="搜索", bg=BG, fg=FG, font=("Microsoft YaHei UI", 10)).pack(side="left")
        q_var = tk.StringVar()
        q = _entry(sf, q_var, 30); q.pack(side="left", padx=(6, 0))
        lf = tk.Frame(win, bg=BG); lf.pack(fill="both", expand=True, padx=12, pady=6)
        sb = tk.Scrollbar(lf); sb.pack(side="right", fill="y")
        lb = tk.Listbox(lf, selectmode="extended", bg=BG, fg=FG, relief="solid", bd=1,
                        highlightthickness=0, font=("Microsoft YaHei UI", 10),
                        yscrollcommand=sb.set, activestyle="none")
        lb.pack(side="left", fill="both", expand=True)
        sb.config(command=lb.yview)
        all_names = list(self.preset_map.keys())
        shown = []

        def refill(*_):
            nonlocal shown
            kw = q_var.get().strip().lower()
            shown = [n for n in all_names if kw in n.lower()] if kw else list(all_names)
            lb.delete(0, "end")
            for n in shown:
                lb.insert("end", n)
        q_var.trace_add("write", refill)
        refill()

        def picked():
            return [shown[i] for i in lb.curselection()]

        def do_merge(append):
            names = picked()
            if not names:
                messagebox.showinfo("多选组合", "请先在列表里选中要组合的预设。", parent=win)
                return
            ps = [self.preset_map[n] for n in names]
            base_pos = self.pos.get("1.0", "end").strip() if append else ""
            base_neg = self.neg.get("1.0", "end").strip() if append else ""
            pos = self._merge_prompt_texts(base_pos, [p.get("positive", "") for p in ps])
            neg = self._merge_prompt_texts(base_neg, [p.get("negative", "") for p in ps])
            _set_text(self.pos, pos)
            _set_text(self.neg, neg)
            if not append:
                self._preset_slots_reset()  # 组合替换 = 整框重写：各行加过词的记录作废
            self.set_status("已%s %d 个预设：%s（去重后正向 %d 词）"
                            % ("追加" if append else "组合", len(names),
                               "、".join(names[:3]) + ("…" if len(names) > 3 else ""),
                               len(self._split_tags(pos))))
            win.destroy()

        bf = tk.Frame(win, bg=BG); bf.pack(fill="x", padx=12, pady=(0, 12))
        for text, cmd in (("组合并替换提示词", lambda: do_merge(False)),
                          ("追加到现有提示词", lambda: do_merge(True)),
                          ("取消", win.destroy)):
            tk.Button(bf, text=text, command=cmd, bg=BG, fg=FG, relief="solid", bd=1,
                      highlightthickness=0, font=("Microsoft YaHei UI", 9), cursor="hand2",
                      padx=8, pady=2).pack(side="left", padx=(0, 6))

    def _refresh_preset_counts(self):
        """两页预设计数标签都刷新（当前页直接刷，另一页借上下文刷）。"""
        n = "%d 条" % len(self.presets)
        self.preset_count.config(text=n)
        for c in (getattr(self, "_p1ctx", None), getattr(self, "_p2ctx", None)):
            if c is not None and getattr(self, "_swap_ctx", None) is not c:
                with self._use_ctx(c):
                    self.preset_count.config(text=n)

    def _refresh_presets(self):
        self.presets = load_presets()
        self.preset_map = {_field(p, "name"): p for p in self.presets}
        self._sync_preset_choices()
        self._refresh_preset_counts()

    @staticmethod
    def _preset_card(name, positive, negative, old=None, group=None, drop=None):
        """写库前拼一条预设卡：group 透传；没给时沿用同名旧卡的分组，再没有就按名字推断。
        写入前统一过 _preset_group 归一（「动作 · 常规」→「动作·常规」），文件里只出现标准写法。
        drop = 「选中时拿掉的词」（第五页编辑区 / 新建时给）：规范化（去空、按裸标签键去重、", " 连接）后非空才写这个字段，
        留空 → 不写（旧预设卡的字段一个不多）。"""
        g = group or (old or {}).get("group") or ""
        card = {"name": name, "positive": positive, "negative": negative,
                "group": _preset_group({"name": name, "group": g})}
        d = ", ".join(_preset_drop_tags({"drop": drop}))
        if d:
            card["drop"] = d
        return card

    def _add_preset(self, name, positive, negative, group=None, drop=None):
        """加 / 覆盖一条预设，写进预设库。写入失败返回 False（已弹错误提示），原文件不动。"""
        raw = _read_presets_raw()
        old = next((p for p in raw.get("presets", []) if p.get("name") == name), None)
        presets = [p for p in raw.get("presets", []) if p.get("name") != name]
        presets.append(self._preset_card(name, positive, negative, old, group, drop))
        if not self._write_presets(presets, raw):
            return False
        self._refresh_presets()
        return True

    def _write_presets(self, presets, raw=None):
        """四处写库的统一入口：成功返回 True；失败时弹错误提示、状态条提示并返回 False（原文件不动、无半截临时文件）。"""
        try:
            _write_presets_raw(presets, PRESET_FILE, raw)
            return True
        except Exception as e:
            messagebox.showerror("写入预设库失败", "预设库没有改动（原文件完好）：\n%s" % e, parent=self.root)
            self.set_status("预设库写入失败：%s" % e)
            return False

    def _add_presets_batch(self, items):
        """一次性写入多条预设（同名覆盖），只刷一次界面，返回 (新增, 覆盖)；写入失败返回 (0, 0)。
        items 元素为 (name, pos, neg) 或 (name, pos, neg, group)，group 透传；覆盖时没带 group 就沿用旧卡的。
        第 5 个元素（可选）= 这条预设的 drop（「选中时拿掉的词」，JSON 导入时 _preset_items_from_data 才带）。"""
        raw = _read_presets_raw()
        presets = list(raw.get("presets", []))
        index = {p.get("name"): i for i, p in enumerate(presets)}
        added = updated = 0
        for it in items:
            name, pos, neg = it[0], it[1], it[2]
            group = it[3] if len(it) > 3 else None
            drop = it[4] if len(it) > 4 else None
            old = presets[index[name]] if name in index else None
            card = self._preset_card(name, pos, neg, old, group, drop)
            if old is not None:
                presets[index[name]] = card
                updated += 1
            else:
                index[name] = len(presets)
                presets.append(card)
                added += 1
        if not self._write_presets(presets, raw):
            return 0, 0
        self._refresh_presets()
        return added, updated

    def _save_preset(self):
        pos = self.pos.get("1.0", "end").strip()
        neg = self.neg.get("1.0", "end").strip()
        if not pos and not neg:
            self.set_status("提示词是空的：先在预设行选几条追加进来，再点「保存」")
            return
        # 加号行是「追加」语义：提示词框里往往是多条预设拼起来的一套，不再按第 1 行选中的那条覆盖
        # （否则会把拼好的整套词写进那一条预设）；改成起名另存，重名时确认后才覆盖
        cur = self._preset_row_sel()
        name = simpledialog.askstring("保存预设", "给这组提示词起个名字：", parent=self.root,
                                      initialvalue=cur.get("name", "") if cur else "")
        if not name or not name.strip():
            return
        name = name.strip()
        if name in self.preset_map and not messagebox.askyesno(
                "保存预设", "已存在同名预设「%s」，覆盖更新它吗？" % name):
            return
        old = self.preset_map.get(name)
        if not self._add_preset(name, pos, neg, old.get("group") if old else None):
            return
        self._preset_row_show(name)
        self.set_status("已保存预设「%s」" % name)

    # ---------- 提示词预设组（2026-12-06）：第一页「存为组」/ 选中套用 + 第五页「预设组」管理 ----------
    # 第一页原来的「新建 / 删除 / 导入」三个按钮已随页面重排移除：清空提示词直接改框；删除 / 导入在第五页「单条预设」
    def _preset_group_names(self):
        """各组名字（按名字排序），给第一页下拉 / 第五页列表用。"""
        return sorted(str(g.get("name") or "") for g in self.preset_groups)

    def _preset_group_find(self, name):
        return next((g for g in self.preset_groups if g.get("name") == name), None)

    def _preset_group_refresh(self, select=None):
        """刷新第一页预设组下拉：首项空 = 未选，之后是各组名字。select = 要保持选中的组名（None = 保持当前显示的组名；
        当前组已不存在 → 回到空）。不触发 <<ComboboxSelected>>（current / var.set 都不触发事件）。"""
        cur = self.preset_group_var.get() if select is None else select
        names = [""] + self._preset_group_names()
        self.preset_group_combo.configure(values=names)
        if cur and cur in names:
            self.preset_group_combo.current(names.index(cur))
        else:
            self.preset_group_var.set("")
        self.preset_group_count.config(text="共 %d 组" % len(self.preset_groups))

    def _preset_group_collect(self):
        """存组第 1 / 3 步（不弹窗）：按第一页行顺序收集持有预设的行 → presets、叠加清单副本、手打词正 / 反向。
        返回 dict（还没起名）。手打词 = 提示词框当前全文去掉各预设行贡献的标签（各 slot 的 pos / neg，带插入位置提示）。"""
        rows = [r for r in self._preset_rows if r.get("slot")]
        presets = [{"name": s["name"], "group": s.get("group", ""), "tier": s.get("tier", 0)}
                   for s in (r["slot"] for r in rows)]
        slots = [r["slot"] for r in rows]
        extra_pos = _group_strip_extra(self.pos.get("1.0", "end"), slots, "pos")
        extra_neg = _group_strip_extra(self.neg.get("1.0", "end"), slots, "neg")
        return {"presets": presets,
                "stack": [dict(x) for x in self.lora_stack],
                "extra_pos": extra_pos[:-1] if extra_pos.endswith("\n") else extra_pos,
                "extra_neg": extra_neg[:-1] if extra_neg.endswith("\n") else extra_neg,
                "tier": self.preset_weight()}

    def _preset_group_write(self, groups, raw=None):
        """预设组写库的统一入口（照 _lora_catalog_save_one：先备份 → 临时文件 + os.replace → 失败回滚原文件）。
        成功返回 True；失败时弹错误提示、状态条提示并返回 False（原文件不动）。"""
        path = PRESET_GROUPS_FILE
        existed = os.path.exists(path)
        info = {}
        self._groups_backup_note = ""              # 每次写入重记：上一次另存的说明不串到别的提示后面
        if raw is None:
            try:
                raw = _read_groups_raw(path, info=info)       # 损坏文件在这里先另存为 preset_groups_损坏_时间戳.json
            except Exception as e:
                messagebox.showerror("预设组", "预设组文件损坏，且备份失败，没有保存：\n%s" % e, parent=self.root)
                self.set_status("预设组写入失败：损坏文件备份失败，未保存")
                return False
            self._groups_backup_note = _groups_backup_note(info)   # 另存了损坏副本 → 调用方在成功提示后面追加一句
        try:
            bak = self._backup_catalog(path) if existed else None
        except Exception as e:
            messagebox.showerror("预设组", "备份预设组文件失败，未保存：\n%s" % e, parent=self.root)
            self.set_status("预设组写入失败：备份失败，未保存")
            return False
        try:
            _write_groups_raw(groups, path, raw)
        except Exception as e:
            try:
                if bak and os.path.exists(bak):
                    shutil.copy2(bak, path)
            except Exception:
                pass
            messagebox.showerror("预设组", "写入预设组文件失败，已恢复到保存前：\n%s" % e, parent=self.root)
            self.set_status("预设组写入失败，已回滚：%s" % str(e)[:60])
            return False
        self.preset_groups = list(groups)
        self._preset_group_refresh()
        for c in (getattr(self, "_p1ctx", None), getattr(self, "_p2ctx", None)):
            if c is not None and getattr(self, "_swap_ctx", None) is not c:
                with self._use_ctx(c):
                    self._preset_group_refresh()
        self._groups_refresh()
        return True

    def _preset_group_save(self):
        """第一页「存为组」：
          1. 收集各行持有预设的（按行顺序记 name / group / tier）+ 叠加清单副本 + 全局档位；
          2. 一条预设都没有且清单为空 → 状态条提示、不弹窗；
          3. 手打词 = 提示词框全文去掉各预设行贡献的标签（套用时先写这段、再让各行照常追加，能还原同样的提示词框）；
          4. 起名（初始值 = 预设组下拉当前显示的组名），取消不存；重名 → 确认后覆盖（覆盖保留原 created）；
          5. 成功后刷新下拉并选中该组。返回 True = 已存。"""
        data = self._preset_group_collect()
        if not data["presets"] and not data["stack"]:
            self.set_status("先选几条预设或 LoRA 再存成组")
            return False
        cur = self.preset_group_var.get()
        name = simpledialog.askstring("存为预设组", "给这一套提示词起个组名：", parent=self.root, initialvalue=cur)
        if not name or not name.strip():
            return False
        name = name.strip()
        old = self._preset_group_find(name)
        if old is not None and not messagebox.askyesno(
                "存为预设组", "已存在同名预设组「%s」，覆盖它吗？" % name, parent=self.root):
            return False
        group = dict(data)
        group["name"] = name
        group["created"] = old.get("created") if old is not None and old.get("created") else time.strftime("%Y-%m-%d %H:%M")
        groups = [g for g in self.preset_groups if g.get("name") != name] + [group]
        if not self._preset_group_write(groups):
            return False
        self._preset_group_refresh(select=name)
        n_p, n_l = len(group["presets"]), len(group["stack"])
        note = self._take_groups_backup_note()
        self.set_status("已存为预设组「%s」（%d 条预设 · %d 个 LoRA）%s" % (name, n_p, n_l, note))
        self._groups_set_status("✓ 已存为预设组「%s」（%d 条预设 · %d 个 LoRA）%s" % (name, n_p, n_l, note))
        return True

    def _preset_group_apply(self, name=None):
        """第一页预设组下拉选中（<<ComboboxSelected>>，不弹确认框，直接套用）：
          1. 清场：正向框 = extra_pos、反向框 = extra_neg（存的是空串就写空串）、行记录清掉、额外行删到只剩第 1 行且下拉清空、
             叠加清单 = 组里的 stack；
          2. 逐条填进行里（顺序 = 存时行顺序）：分类下拉设成该预设分组对应的分类名、调 _preset_row_set_category、
             按预设名定位下标 current(j)、全局档位设成该行 tier、调 _apply_preset(row)；
             current() / var.set() 不触发 <<ComboboxSelected>>，没有重复追加；
          3. 全部加完后全局档位设成组的 tier；
          4. 状态条：已套用预设组「X」（N 条预设 · M 个 LoRA）——N = 最终持有预设的行数（被互斥替换的行不算），
             其中有行因同类互斥被替换时追加「其中 K 行因同类互斥被替换」；之后是已不存在 / 不在目录里 / 超过 8 条的提示。
        返回 True = 已套用；False = 没选 / 取消。"""
        name = (self.preset_group_var.get() if name is None else name) or ""
        if not name:
            return False
        group = _group_clean(self._preset_group_find(name))     # 套用前清洗：手改过的 JSON 缺字段也补齐（_group_clean）
        if group is None:
            self.set_status("预设组「%s」不存在，可能已在第五页被删除" % name)
            self._preset_group_refresh(select="")
            return False
        # 1. 清场（先写 extra 再让各行追加；_preset_slots_reset 只清记录不动框里的词；
        #    _set_text 只做 delete / insert、不发按键事件，清场写空手打词这一步不会触发 _pos_on_key 的重置）
        _set_text(self.pos, group["extra_pos"])
        _set_text(self.neg, group["extra_neg"])
        self._preset_slots_reset()
        for r in list(self._preset_rows)[1:]:
            self._preset_row_remove(r)
        self._preset_rows[0]["var"].set("")
        self.lora_stack = _group_clean_stack(group.get("stack"))
        self._stack_refresh()
        # 2. 逐条填进行里
        steps, missing, overflow = _group_plan_steps(group, self.preset_map)
        evicted = self._preset_group_apply_steps(steps)
        # 3. 全局档位
        tier = group.get("tier")
        self.preset_weight_combo.current(tier if isinstance(tier, int) and 0 <= tier < len(PRESET_PRIORITY_OPTIONS) else 0)
        # 4. 状态条
        held = sum(1 for r in self._preset_rows if r.get("slot"))     # 条数 = 最终持有预设的行数，不按 len(steps)
        notes = ["已套用预设组「%s」（%d 条预设 · %d 个 LoRA）" % (name, held, len(self.lora_stack))]
        if evicted:
            notes.append("其中 %d 行因同类互斥被替换" % evicted)
        if missing:
            notes.append("其中 %d 条预设已不存在，未套用（%s）" % (len(missing), "、".join(missing[:3]) + ("…" if len(missing) > 3 else "")))
        if overflow:
            notes.append("组里预设超过 %d 条，只套用了前 %d 条" % (PRESET_MAX_ROWS, PRESET_MAX_ROWS))
        avail = set(self._list_lora_files_all()) if hasattr(self, "_list_lora_files_all") else set()
        gone = [it for it in self.lora_stack if it.get("file") and it["file"] not in avail]
        if gone:
            notes.append("%d 个 LoRA 文件不在目录里（清单项已保留）" % len(gone))
        self.set_status(" · ".join(notes))
        return True

    def _preset_group_apply_steps(self, steps):
        """把 _group_plan_steps 的结果填进第一页各行：第 i 条用第 i 行（i > 0 先 _preset_row_add）。
        分类下拉设成该预设分组对应的分类名 → _preset_row_set_category 重建本行候选 → 按预设名定位 current(j) →
        全局档位设成该行 tier → _apply_preset(row)。全部 current() / var.set()，不触发 <<ComboboxSelected>>。
        返回：填进去之后又被后面的行互斥替换掉（行被清空）的行数。"""
        landed = []
        for i, (p, tier, cat) in enumerate(steps):
            if i >= len(self._preset_rows):
                self._preset_row_add()
            row = self._preset_rows[i]
            row["cat_var"].set(cat)
            self._preset_row_set_category(row)
            j = next((k for k, (_d, q) in enumerate(row["choices"] or []) if q.get("name") == p.get("name")), None)
            if j is None:                       # 搜索把这条过滤掉了 → 临时补进本行候选，组照常整组落行（不清空）
                j = self._preset_row_force_show(row, p)
            if j is None:
                continue
            row["combo"].current(j)
            self.preset_weight_combo.current(tier)
            self._apply_preset(row)
            if row.get("slot"):
                landed.append(row)
        return sum(1 for r in landed if not r.get("slot"))

    # ---------- 第五页 · 预设组子标签 ----------
    def _groups_set_status(self, text):
        self.group_status.config(text=text)

    @staticmethod
    def _group_line(g):
        return "%s  （%d 条预设 · %d 个 LoRA · %s）" % (
            g.get("name", ""), len(g.get("presets") or []), len(g.get("stack") or []), g.get("created") or "")

    def _groups_refresh(self, keep=None):
        """按搜索框（按名字过滤）刷新第五页预设组列表；列表每行 = 组名（N 条预设 · M 个 LoRA · 日期），按名字排序。
        keep = 刷新后要保持选中的组名（None = 当前选中项的名字）；它已不存在 → 清空详情。"""
        if keep is None:
            sel = list(self.group_list.curselection())
            keep = self.group_items[sel[0]]["name"] if sel and sel[0] < len(self.group_items) else None
        kw = (self.group_search_var.get() or "").strip().lower()
        self.group_items = sorted([g for g in self.preset_groups if kw in str(g.get("name") or "").lower()],
                                  key=lambda g: str(g.get("name") or ""))
        self.group_list.delete(0, "end")
        for g in self.group_items:
            self.group_list.insert("end", self._group_line(g))
        self.group_count.config(text="筛出 %d / %d 组" % (len(self.group_items), len(self.preset_groups)) if kw
                                else "共 %d 组" % len(self.preset_groups))
        names = [g["name"] for g in self.group_items]
        if keep in names:
            self.group_list.selection_clear(0, "end")
            self.group_list.selection_set(names.index(keep))
            self.group_list.activate(names.index(keep))
            self._groups_show_detail(self.group_items[names.index(keep)])
        else:
            self.group_list.selection_clear(0, "end")
            self._groups_show_detail(None)

    def _groups_show_detail(self, g):
        try:
            files = set(self._list_lora_files_all())
        except Exception:
            files = None
        text = _group_detail_text(g, self.preset_map, files) if g else "（未选中）"
        self.group_detail.configure(state="normal")
        self.group_detail.delete("1.0", "end")
        self.group_detail.insert("1.0", text)
        self.group_detail.configure(state="disabled")

    def _groups_on_select(self):
        sel = list(self.group_list.curselection())
        if not sel or sel[0] >= len(self.group_items):
            return
        self._groups_show_detail(self.group_items[sel[0]])

    def _groups_selected(self):
        sel = list(self.group_list.curselection())
        return self.group_items[sel[0]] if sel and sel[0] < len(self.group_items) else None

    def _groups_rename(self):
        g = self._groups_selected()
        if g is None:
            messagebox.showinfo("预设组", "请先在列表里点选一个预设组再改名。", parent=self.root)
            return False
        old = g.get("name", "")
        new = simpledialog.askstring("预设组改名", "给预设组「%s」起个新名字：" % old, parent=self.root, initialvalue=old)
        if not new or not new.strip() or new.strip() == old:
            return False
        new = new.strip()
        if self._preset_group_find(new) is not None:
            messagebox.showwarning("名字重复", "已存在同名预设组「%s」，请换一个名字。" % new, parent=self.root)
            return False
        groups = [dict(x, name=new) if x is g else x for x in self.preset_groups]
        was = self.preset_group_var.get()          # 写库会先刷新一次下拉（旧名字已不在 → 回到空），所以先记下
        if not self._preset_group_write(groups):
            return False
        # 第一页下拉：当前选中的正是这个组 → 保持选中新名字；否则保持原选中
        self._preset_group_refresh(select=new if was == old else None)
        self._groups_refresh(keep=new)
        self._groups_set_status("✓ 已改名：「%s」→「%s」%s" % (old, new, self._take_groups_backup_note()))
        return True

    def _groups_delete(self):
        g = self._groups_selected()
        if g is None:
            messagebox.showwarning("预设组", "请先在列表里点选要删除的预设组。", parent=self.root)
            return None
        name = g.get("name", "")
        if not messagebox.askyesno("删除预设组", "确定删除预设组「%s」吗？（第一页各行已填好的内容不受影响）" % name,
                                   parent=self.root):
            return None
        groups = [x for x in self.preset_groups if x is not g]
        was = self.preset_group_var.get()
        if not self._preset_group_write(groups):
            return False
        # 第一页下拉：当前选中的组被删 → 回到空；否则保持
        self._preset_group_refresh(select="" if was == name else None)
        self._groups_refresh(keep=None)
        self._groups_set_status("✓ 已删除预设组「%s」%s" % (name, self._take_groups_backup_note()))
        return True

    def _groups_export(self):
        path = filedialog.asksaveasfilename(
            title="导出预设组备份", defaultextension=".json", filetypes=[("JSON 文件", "*.json")],
            initialdir=os.path.dirname(PRESET_GROUPS_FILE),
            initialfile="预设组_备份_%s.json" % time.strftime("%Y%m%d"), parent=self.root)
        if not path:
            return False
        info = {}
        try:
            # 顶层 version / 说明 的拼装、临时文件 + os.replace、失败清 .tmp 全在 _write_groups_raw 里（不再重复拼一遍表头）
            raw = _read_groups_raw(PRESET_GROUPS_FILE, info=info) if os.path.exists(PRESET_GROUPS_FILE) else {}
            _write_groups_raw(self.preset_groups, path, raw)
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=self.root)
            return False
        self._groups_set_status("✓ 已导出 %d 组预设组到：%s%s" % (len(self.preset_groups), path, _groups_backup_note(info)))
        return True

    def _groups_import(self, paths=None):
        """导入合并（askopenfilenames 可多选）：每份文件取 groups 列表；同名组问是否覆盖（否则跳过）；导入后刷新。
        返回 (新增, 覆盖, 跳过)；没有读到可用组 → (0, 0, 0)。"""
        if paths is None:
            paths = filedialog.askopenfilenames(
                title="导入预设组（按名字合并）", filetypes=[("JSON 文件", "*.json")],
                initialdir=os.path.dirname(PRESET_GROUPS_FILE), parent=self.root)
            paths = list(paths or [])
        incoming = []
        for path in paths:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                messagebox.showerror("导入失败", "文件 %s 解析失败：%s" % (os.path.basename(path), e), parent=self.root)
                return (0, 0, 0)
            items = data.get("groups") if isinstance(data, dict) else data
            # 清洗（_group_clean）：没 name 的组丢弃；组里缺 name 的预设 / 缺 file 的清单条目丢弃，缺的字段补默认值
            incoming += [g for g in (_group_clean(x) for x in (items or [])) if g]
        if not incoming:
            messagebox.showwarning("导入失败", "文件里没有可用的预设组（需要 name）。", parent=self.root)
            return (0, 0, 0)
        existing = {g.get("name"): g for g in self.preset_groups}
        dup = [g["name"] for g in incoming if g["name"] in existing]
        skipped = 0
        if dup and not messagebox.askyesno(
                "同名处理", "共读到 %d 组，其中 %d 组与现有同名（%s）。\n\n「是」= 用导入的覆盖\n「否」= 保留现有的、跳过同名"
                % (len(incoming), len(dup), "、".join(dup[:5])), parent=self.root):
            incoming = [g for g in incoming if g["name"] not in existing]
            skipped = len(dup)
            if not incoming:
                self._groups_set_status("导入：同名组全部跳过，没有新增")
                return (0, 0, skipped)
        merged = dict(existing)
        n_new = n_ov = 0
        for g in incoming:
            if g["name"] in merged:
                n_ov += 1
            else:
                n_new += 1
            merged[g["name"]] = g
        groups = list(self.preset_groups)
        seen = {g.get("name") for g in groups}
        for n, g in merged.items():
            if n in seen:
                groups = [g if x.get("name") == n else x for x in groups]
            else:
                groups.append(g)
        if not self._preset_group_write(groups):
            return (0, 0, 0)
        self._groups_refresh(keep=None)
        self._groups_set_status("✓ 导入预设组：新增 %d · 覆盖 %d · 跳过 %d%s" % (n_new, n_ov, skipped, self._take_groups_backup_note()))
        return (n_new, n_ov, skipped)

    def _groups_startup_hint(self):
        """启动时预设组文件损坏：状态条用中文提示一次（__init__ 里用 after 排到状态条建好之后；只在启动时排一次）。"""
        note, self._groups_startup_note = getattr(self, "_groups_startup_note", ""), ""
        if note:
            self.set_status(note)

    def _comfy_startup_hint(self):
        """没检测到 ComfyUI 安装目录时，状态条提示一次就够（顶部副标题也写着）：
        模型下拉是空的，但浏览预设、编辑档案、整理出图这些功能照常用；真要出图时点「生成」会给完整配置说明。"""
        self.set_status("没检测到 ComfyUI，模型列表是空的 —— 出图前请先在程序目录的 settings.json 里填 comfy_dir（点「生成」会给出完整说明）")

    def _take_groups_backup_note(self):
        """取走「写组 / 导出时另存了损坏副本」的说明（_preset_group_write 记下的），给成功提示追加在后面；取过即清。"""
        note, self._groups_backup_note = getattr(self, "_groups_backup_note", ""), ""
        return note

    def _pos_on_key(self, _event=None):
        """正向提示词框 <KeyRelease>：用户亲手把正向框删空（strip 后为空）且有行持有预设 → 清掉各行的记录
        （加过词的行下拉恢复未选），状态条提示「提示词已清空，预设行已重置」——之后生成时的压制 / LoRA 拆分
        不再按这些预设算，「存为组」也不会再记下它们。
        只绑键盘事件、不绑 <<Modified>>：程序自己改框（_set_text、套用组时清场、_apply_preset 的追加 / 撤回）
        只做 delete / insert、不发按键事件，所以不会被程序自己的写入触发；用户 Ctrl+A + Delete / Backspace /
        剪切 / 粘贴空内容把框清空都会发 KeyRelease。叠加清单不清（原「新建」也不清它）。"""
        if not any(r.get("slot") for r in self._preset_rows):
            return
        if self.pos.get("1.0", "end").strip():
            return
        self._preset_slots_reset()
        self.set_status("提示词已清空，预设行已重置")

    def set_status(self, text):
        target = getattr(self, "_status_target", None) or self.status
        self._ui(lambda: target.config(text=text))

    # ---------- 两页上下文（第二页与第一页同构、各自独立） ----------
    @contextlib.contextmanager
    def _use_ctx(self, ctx):
        """临时把一页自己的控件引用换上 self.*（键名与第一页属性名一致），退出时还原；支持嵌套。"""
        saved = {k: getattr(self, k) for k in self._CTX_ATTRS}
        prev = getattr(self, "_swap_ctx", None)
        prev_target = getattr(self, "_status_target", None)
        for k in self._CTX_ATTRS:
            if k in ctx:
                setattr(self, k, ctx[k])
        self._swap_ctx = ctx
        self._status_target = ctx.get("status_label")
        try:
            yield
        finally:
            for k, v in saved.items():
                setattr(self, k, v)
            self._swap_ctx = prev
            self._status_target = prev_target

    def _p2_call(self, fn, *a, **k):
        """在第二页上下文里调第一页那套方法（预设行 / 叠回清单 / 保存预设等）。"""
        with self._use_ctx(self._p2ctx):
            return fn(*a, **k)

    def _row_call(self, row, fn, *a, **k):
        """预设行自身的回调：按这一行建在哪一页，切到那一页上下文再执行。"""
        ctx = row.get("ctx")
        if ctx is None:
            return fn(*a, **k)
        with self._use_ctx(ctx):
            return fn(*a, **k)

    # ---------- 生成 ----------
    def on_generate(self):
        if self.btn["state"] == "disabled":
            return
        if getattr(self, "_p2_running", False) or any(
                not it.get("finished") for it in getattr(self, "p2_queue", [])):
            messagebox.showinfo("单张生成", "连续生成正在出图，请先停止", parent=self.root)
            return
        self._p1_generating = True
        threading.Thread(target=self._generate, daemon=True).start()

    def _collect_gen_state(self, ctx=None):
        """读一页控件，拍出整套出图状态（主线程调用）。参数不合法抛异常（调用方给中文提示）。
        返回的 pos / neg 是最终要发给 ComfyUI 的全文：预设行负向撞车兜底、角色档案旧词压制、
        LoRA 拆分（默认服装 / 年龄风格词）、叠加清单触发词都已并进去；chain = 叠加清单快照（顺序 = 生效顺序）。"""
        if ctx is not None:
            with self._use_ctx(ctx):
                return self._collect_gen_state()
        pos = self.pos.get("1.0", "end").strip()
        neg = self.neg.get("1.0", "end").strip()
        w, h = SIZES[self.size_var.get()]
        steps = int(self.steps_var.get())
        cfg = float(self.cfg_var.get())
        denoise = float(self.denoise_var.get())
        sampler = self.sampler_var.get()
        scheduler = self.sched_var.get()
        seed_txt = self.seed_var.get().strip()
        seed = int(seed_txt) if seed_txt.isdigit() else None
        chain = []
        for it in self.lora_stack:
            chain.append({"file": it["file"], "w": it["weight"], "trigger": it["trigger"],
                          "escape": it["escape"], "label": it["label"]})
        # 槽位模型兜底：预设行加进负向词框的词，若与「各预设行加进正向词框的标签」撞车，发给 ComfyUI 的负向词里去掉它
        neg = self._slot_negative_conflicts(neg, pos)
        # 角色 LoRA 档案里的「要压制的旧词」：生成时合并进实际发给 ComfyUI 的负向词（界面负向词框里的文字不动）
        neg, suppressed = _merge_negative_with_suppress(neg, self._active_suppress_tags())
        suppress_txt = (" · 已压制 LoRA 旧词：%s" % ", ".join(suppressed)) if suppressed else ""
        any_suppressed = bool(suppressed)
        # 触发词依次加到正向词最前（角色类档案触发词括号转义为字面字符；导入类原样，允许 (tag:1.2) 写法）
        for item in chain:
            trig = item["trigger"]
            if trig:
                if item["escape"]:
                    trig = trig.replace("(", "\\(").replace(")", "\\)")
                pos = trig + ", " + pos
        # LoRA 拆分（2026-12-06）：持有衣物类模块预设 → outfit 并入负向；持有体型模块预设 → age 并入负向
        held = self._held_preset_modules()
        parts = self._active_parts_tags()
        sup_outfit, sup_age = [], []
        if held & set(PRESET_CLOTHING_MODULES):
            neg, sup_outfit = _merge_negative_with_parts(neg, pos, parts["outfit"])
        if "体型" in held:
            neg, sup_age = _merge_negative_with_parts(neg, pos, parts["age"])
        suppress_txt += (" · 已压制 LoRA 默认服装：%s" % ", ".join(sup_outfit)) if sup_outfit else ""
        suppress_txt += (" · 已压制 LoRA 年龄风格词：%s" % ", ".join(sup_age)) if sup_age else ""
        any_suppressed = any_suppressed or bool(sup_outfit) or bool(sup_age)
        return {"ckpt": self.ckpt_var.get(), "pos": pos, "neg": neg, "chain": chain,
                "w": w, "h": h, "steps": steps, "cfg": cfg, "denoise": denoise,
                "sampler": sampler, "scheduler": scheduler, "seed": seed, "seed_txt": seed_txt,
                "suppress_txt": suppress_txt, "any_suppressed": any_suppressed,
                "held": held, "parts": parts, "out_dir": DRAW_DIR}

    @staticmethod
    def _build_workflow(state, seed):
        """纯函数：出图状态 + 种子 → ComfyUI 工作流。第一页 / 第二页共用，两边设置相同则产物完全相同。"""
        wf = {
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": state["ckpt"]}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {"width": state["w"], "height": state["h"], "batch_size": 1}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": state["pos"], "clip": ["4", 1]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": state["neg"], "clip": ["4", 1]}},
            "3": {"class_type": "KSampler", "inputs": {
                "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                "latent_image": ["5", 0], "seed": seed, "steps": state["steps"], "cfg": state["cfg"],
                "sampler_name": state["sampler"], "scheduler": state["scheduler"], "denoise": state["denoise"]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "draw", "images": ["8", 0]}},
        }
        # LoRA 逐个串联：节点10、11、12…按叠加清单顺序依次相接，采样器/CLIP 接最后一个
        model_src, clip_src = ["4", 0], ["4", 1]
        for i, item in enumerate(state["chain"]):
            nid = str(10 + i)
            wf[nid] = {"class_type": "LoraLoader", "inputs": {
                "model": model_src, "clip": clip_src,
                "lora_name": item["file"], "strength_model": item["w"], "strength_clip": item["w"]}}
            model_src, clip_src = [nid, 0], [nid, 1]
        wf["6"]["inputs"]["clip"] = clip_src
        wf["7"]["inputs"]["clip"] = clip_src
        wf["3"]["inputs"]["model"] = model_src
        return wf

    def _run_generate(self, state, seed=None, status=None, show=True, out_dir=None, popup=True, fname=None):
        """单张出图（不读控件、不碰按钮，可在后台线程调用）：检查服务 → 提交 → 轮询 → 保存。
        status = 状态回调（默认第一页状态条）；show = 出图后画到第一页画布；popup = 出错弹对话框。
        seed 不给时用 state["seed"]（空 = 随机）；out_dir / fname 不给时用出图目录与「图_<种子>.png」。
        返回 {"ok", "seed", "path", "error"}。"""
        status = status or self.set_status
        out_dir = out_dir or state.get("out_dir") or DRAW_DIR
        seed = state.get("seed") if seed is None else seed
        if seed is None:
            seed = random.randint(1, 2**31)
        status("检查本地服务...")
        if not server_alive():
            status("正在启动 ComfyUI（首次约 15 秒）...")
            start_comfy()
            for _ in range(60):
                time.sleep(1)
                if server_alive():
                    break
            if not server_alive():
                if popup:
                    self._ui(lambda: messagebox.showerror(
                        "错误", comfy_connection_hint()))
                status("启动失败")
                return {"ok": False, "seed": seed, "path": None, "error": "无法连接本地 ComfyUI"}
        # 文件被删（移入归档）时提前报错，别让用户空等 ComfyUI 400
        avail = set(self._list_lora_files_all())
        missing = ["%s → %s" % (item["label"], item["file"]) for item in state["chain"]
                   if item["file"] not in avail]
        if missing:
            if popup:
                self._ui(lambda: messagebox.showerror(
                    "错误", "以下 LoRA 文件不存在（可能已被删除、在归档里），请移回或从叠加清单移除：\n"
                    + "\n".join(missing)))
            return {"ok": False, "seed": seed, "path": None, "error": "LoRA 文件缺失"}
        if not state.get("ckpt"):
            if popup:
                self._ui(lambda: messagebox.showerror("错误", "模型列表是空的，检查一下 ComfyUI 的 models\\checkpoints 目录。\n%s" % comfy_connection_hint()))
            return {"ok": False, "seed": seed, "path": None, "error": "没找到模型"}
        wf = self._build_workflow(state, seed)
        lora_txt = (" · LoRA×%d" % len(state["chain"])) if state["chain"] else ""
        status("正在生成（约 20~40 秒）%s%s...  种子 %s" % (lora_txt, state["suppress_txt"], seed))
        try:
            r = http_json(SERVER + "/prompt", {"prompt": wf})
            pid = r["prompt_id"]
        except Exception as e:
            if popup:
                self._ui(lambda: messagebox.showerror("错误", "提交失败：%s" % e))
            status("提交失败")
            return {"ok": False, "seed": seed, "path": None, "error": str(e)}
        img_path = None
        err = None
        for _ in range(300):
            time.sleep(1.5)
            try:
                h = http_json(SERVER + "/history/" + pid, timeout=10)
            except Exception:
                continue
            if pid in h:
                st = h[pid].get("status", {})
                if st.get("status_str") == "error":
                    err = st.get("messages", [["未知错误"]])
                    break
                if st.get("completed"):
                    for _nid, o in h[pid].get("outputs", {}).items():
                        for img in o.get("images", []):
                            img_path = os.path.join(OUTPUT_DIR, img.get("subfolder", ""), img["filename"])
                    break
        if err:
            if popup:
                self._ui(lambda: messagebox.showerror("错误", "生成出错：%s" % err))
            status("生成出错")
            return {"ok": False, "seed": seed, "path": None, "error": str(err)}
        if img_path and os.path.exists(img_path):
            try:
                os.makedirs(out_dir, exist_ok=True)
                fname = fname or ("图_%d.png" % seed)
                dst = os.path.join(out_dir, fname)
                shutil.copy2(img_path, dst)
                if show:
                    self._ui(lambda: self._show_image(img_path))
                status(("完成！%s · 种子：%s，图片已存到 %s" % (state["suppress_txt"], seed, out_dir))
                       if state["any_suppressed"]
                       else ("完成！种子：%s，图片已存到 %s" % (seed, out_dir)))
                return {"ok": True, "seed": seed, "path": dst, "error": None}
            except Exception:
                if show:
                    self._ui(lambda: self._show_image(img_path))
                status("完成！种子：%s" % seed)
                return {"ok": True, "seed": seed, "path": img_path, "error": None}
        status("未获取到结果")
        return {"ok": False, "seed": seed, "path": None, "error": "未获取到结果"}

    def _generate(self):
        self._ui(lambda: self.btn.config(state="disabled"))
        try:
            try:
                state = self._collect_gen_state()
            except Exception:
                self._ui(lambda: messagebox.showerror("错误", "步数/CFG/去噪 填得不对"))
                return
            # 第一页自己的落盘位置与文件名（第二页用 _run_generate 默认：出图目录 / 图_<种子>.png）
            seed = state.get("seed")
            if seed is None:
                seed = random.randint(1, 2**31)
            out_dir = DRAW_DIR
            fname = "图_%d.png" % seed
            self._run_generate(state, seed=seed, out_dir=out_dir, fname=fname)
        finally:
            self._p1_generating = False
            self._ui(lambda: self.btn.config(state="normal"))


    def _active_clora_entries(self):
        """当前生效的角色 LoRA 档案条目：「角色 LoRA」下拉当前选中的那条 + 叠加清单里角色类条目对应的档案条目
        （按 file 对上档案；对不上的条目跳过）。同一档案条目只算一次。"""
        out, seen = [], set()

        def add(cl):
            if cl is None:
                return
            k = cl.get("file") or id(cl)
            if k in seen:
                return
            seen.add(k)
            out.append(cl)
        add(self._current_clora())
        for it in self.lora_stack:
            if it.get("kind") == "char":
                add(next((x for x in self.char_loras if x.get("file") == it.get("file")), None))
        return out

    def _active_suppress_tags(self):
        """当前生效的角色 LoRA 档案条目的「要压制的旧词」汇总：按逗号切分、去空、去重（忽略大小写与空格），保持出现顺序。"""
        out, seen = [], set()
        for cl in self._active_clora_entries():
            for t in _suppress_tags(cl.get("suppress", "")):
                k = _tag_key(t)
                if k not in seen:
                    seen.add(k)
                    out.append(t)
        return out

    def _active_parts_tags(self, entries=None):
        """当前生效的角色 LoRA 档案条目的 parts 词汇总：{"outfit": [...], "age": [...]}（按逗号切分、去空、去重，保持出现顺序）。
        entries 不传 = _active_clora_entries()（第 2 页批量传那一张用的单条档案）。"""
        out = {k: [] for k in LORA_PARTS_KEYS}
        seen = {k: set() for k in LORA_PARTS_KEYS}
        for cl in (self._active_clora_entries() if entries is None else entries):
            parts = _lora_parts(cl)
            for k in LORA_PARTS_KEYS:
                for t in _suppress_tags(parts.get(k, "")):
                    key = _tag_key(t)
                    if key not in seen[k]:
                        seen[k].add(key)
                        out[k].append(t)
        return out

    def _show_image(self, path):
        try:
            from PIL import Image, ImageTk
        except Exception:
            return
        img = Image.open(path)
        cw = self.canvas.winfo_width() or 700
        ch = self.canvas.winfo_height() or 300
        ratio = min((cw - 20) / img.width, (ch - 20) / img.height, 1.0)
        if ratio < 1.0:
            img = img.resize((int(img.width * ratio), int(img.height * ratio)), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, image=self._photo)

    # ---------- 连续生成（第二页，2026-12-06 第一阶段） ----------
    def _build_p2_ui(self, page2):
        """第二页「连续生成」：与第一页同构的一套独立控件（预设组 / 预设行 / 优先级 / 提示词 / 参数 / 三行 LoRA /
        叠加清单）+ 生成次数 + 待生成队列。控件对象存 self._p2ctx（键名与第一页属性名一致），
        切页操作靠 _use_ctx 换上下文，两页设置互不影响。"""
        ctx = self._p2ctx = {}
        self.p2_queue = []
        self._p2_running = False
        self._p2_stop_flag = threading.Event()
        self.p2_images = []          # 程序启动以来第二页出过的全部图（按出图顺序）
        self.p2_index = 0
        tk.Label(page2, text="连续生成", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(pady=(10, 2))
        tk.Label(page2, text="设置与第一页相同、两页各自独立；填好生成次数后每点一次「生成」排一项，按顺序一项一项出图",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(pady=(0, 4))

        # ---- 预设组 / 提示词预设行（与第一页同构） ----
        pr = tk.Frame(page2, bg=BG)
        pr.pack(fill="x", pady=(2, 0))
        pgr = tk.Frame(page2, bg=BG)
        pgr.pack(fill="x", pady=(2, 0), before=pr)
        _label(pgr, "预设组").pack(side="left")
        ctx["preset_group_var"] = tk.StringVar(value="")
        ctx["preset_group_combo"] = ttk.Combobox(pgr, textvariable=ctx["preset_group_var"], state="readonly",
                                                 values=[""], width=PRESET_GROUP_COMBO_WIDTH)
        ctx["preset_group_combo"].pack(side="left", padx=(6, 4))
        ctx["preset_group_combo"].bind("<<ComboboxSelected>>", lambda e: self._p2_preset_group_apply())
        tk.Button(pgr, text="存为组", command=self._p2_preset_group_save,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=5, pady=1).pack(side="left", padx=(0, 8))
        ctx["preset_group_count"] = tk.Label(pgr, text="", bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        ctx["preset_group_count"].pack(side="left")

        # 预设搜索行（与第一页同构；两页搜索词各自独立）：只过滤本页各行预设下拉，不动已选 / 手打词 / 叠加清单
        sr2 = tk.Frame(page2, bg=BG)
        sr2.pack(fill="x", pady=(2, 0), before=pr)
        _label(sr2, "搜索预设").pack(side="left")
        ctx["preset_search_var"] = tk.StringVar()
        ctx["preset_search_entry"] = _entry(sr2, ctx["preset_search_var"], 20)
        ctx["preset_search_entry"].pack(side="left", padx=(6, 8))
        ctx["preset_search_var"].trace_add("write", lambda *a: self._preset_search_refresh(ctx))
        ctx["preset_search_count"] = tk.Label(sr2, text="", bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        ctx["preset_search_count"].pack(side="left")

        _label(pr, "提示词预设").pack(side="left")
        ctx["preset_cat_var"] = tk.StringVar(value=PRESET_CATEGORY_ALL)
        ctx["preset_cat_combo"] = ttk.Combobox(pr, textvariable=ctx["preset_cat_var"], state="readonly",
                                               values=list(PRESET_CATEGORY_OPTIONS), width=PRESET_CATEGORY_WIDTH)
        ctx["preset_cat_combo"].pack(side="left", padx=(6, 2))
        ctx["preset_cat_combo"].bind("<<ComboboxSelected>>",
                                     lambda e: self._p2_call(self._preset_row_set_category, ctx["_preset_rows"][0]))
        ctx["preset_var"] = tk.StringVar()
        ctx["preset_combo"] = ttk.Combobox(pr, textvariable=ctx["preset_var"], state="readonly",
                                           values=[], width=PRESET_COMBO_WIDTH)
        ctx["preset_combo"].pack(side="left", padx=(4, 4))
        ctx["preset_combo"].bind("<<ComboboxSelected>>",
                                 lambda e: self._p2_call(self._apply_preset, ctx["_preset_rows"][0]))
        ctx["_preset_rows"] = [{"frame": pr, "var": ctx["preset_var"], "combo": ctx["preset_combo"],
                                "btn": None, "slot": None, "cat_var": ctx["preset_cat_var"],
                                "cat_combo": ctx["preset_cat_combo"], "choices": None, "ctx": ctx,
                                "search_var": ctx["preset_search_var"]}]
        ctx["preset_add_btn"] = tk.Button(pr, text="＋", command=lambda: self._p2_call(self._preset_row_add),
                                          bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                          font=("Microsoft YaHei UI", 9), cursor="hand2",
                                          padx=5, pady=1)
        ctx["preset_add_btn"].pack(side="left", padx=(0, 8))
        ctx["preset_more"] = tk.Frame(page2, bg=BG)
        ctx["preset_more"].pack(fill="x", pady=(0, 2), after=pr)
        pwr = tk.Frame(page2, bg=BG)
        pwr.pack(fill="x", pady=(0, 2), after=ctx["preset_more"])
        _label(pwr, "预设优先级").pack(side="left")
        ctx["preset_weight_var"] = tk.StringVar(value=PRESET_PRIORITY_OPTIONS[PRESET_PRIORITY_DEFAULT][0])
        ctx["preset_weight_combo"] = ttk.Combobox(pwr, textvariable=ctx["preset_weight_var"], state="readonly",
                                                  values=[t for t, _b, _cap in PRESET_PRIORITY_OPTIONS], width=10)
        ctx["preset_weight_combo"].pack(side="left", padx=(6, 8))
        ctx["preset_weight_combo"].current(PRESET_PRIORITY_DEFAULT)
        tk.Label(pwr, text="选中的预设词按此优先级加权（只抬关键标签，画质词 / 人物词不加权）", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        tk.Button(pr, text="保存", command=lambda: self._p2_call(self._save_preset),
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=5, pady=1).pack(side="left", padx=(0, 4))
        ctx["preset_count"] = tk.Label(pr, text="%d 条" % len(self.presets),
                                       bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9))
        ctx["preset_count"].pack(side="left", padx=(4, 0))
        self._sync_preset_choices()
        self._p2_call(self._preset_group_refresh)

        # ---- 提示词 ----
        _label(page2, "正向提示词（选预设会按优先级加权后追加到末尾，不覆盖已有内容）").pack(anchor="w")
        ctx["pos"] = tk.Text(page2, height=4, bg=BG, fg=FG, wrap="word",
                             relief="solid", bd=1, highlightthickness=0,
                             font=("Microsoft YaHei UI", 9), padx=8, pady=6)
        ctx["pos"].pack(fill="x", pady=(4, 8))
        ctx["pos"].insert("1.0", BASE_POSITIVE)
        ctx["pos"].bind("<KeyRelease>", lambda e: self._p2_call(self._pos_on_key, e))
        _label(page2, "反向提示词").pack(anchor="w")
        ctx["neg"] = tk.Text(page2, height=2, bg=BG, fg=GRAY, wrap="word",
                             relief="solid", bd=1, highlightthickness=0,
                             font=("Microsoft YaHei UI", 9), padx=8, pady=6)
        ctx["neg"].pack(fill="x", pady=(4, 8))
        ctx["neg"].insert("1.0", BASE_NEGATIVE)

        # ---- 参数 ----
        r1 = tk.Frame(page2, bg=BG); r1.pack(fill="x", pady=3)
        _label(r1, "模型").pack(side="left")
        ctx["ckpt_var"] = tk.StringVar()
        ckpts = list_checkpoints()
        ctx["ckpt"] = ttk.Combobox(r1, textvariable=ctx["ckpt_var"], state="readonly", values=ckpts, width=26)
        ctx["ckpt"].pack(side="left", padx=(6, 16))
        if ckpts:
            ctx["ckpt"].current(0)
        _label(r1, "尺寸").pack(side="left")
        ctx["size_var"] = tk.StringVar(value="832 x 1216（竖屏）")
        ctx["size"] = ttk.Combobox(r1, textvariable=ctx["size_var"], state="readonly",
                                   values=list(SIZES.keys()), width=15)
        ctx["size"].pack(side="left", padx=(6, 0))

        r2 = tk.Frame(page2, bg=BG); r2.pack(fill="x", pady=3)
        _label(r2, "采样器").pack(side="left")
        ctx["sampler_var"] = tk.StringVar(value="euler_ancestral")
        ctx["sampler"] = ttk.Combobox(r2, textvariable=ctx["sampler_var"], state="readonly",
                                      values=SAMPLERS, width=15)
        ctx["sampler"].pack(side="left", padx=(6, 16))
        _label(r2, "调度器").pack(side="left")
        ctx["sched_var"] = tk.StringVar(value="normal")
        ctx["sched"] = ttk.Combobox(r2, textvariable=ctx["sched_var"], state="readonly",
                                    values=SCHEDULERS, width=14)
        ctx["sched"].pack(side="left", padx=(6, 0))

        r3 = tk.Frame(page2, bg=BG); r3.pack(fill="x", pady=3)
        _label(r3, "步数").pack(side="left")
        ctx["steps_var"] = tk.StringVar(value="28")
        ctx["steps"] = _entry(r3, ctx["steps_var"], 6); ctx["steps"].pack(side="left", padx=(6, 16))
        _label(r3, "CFG").pack(side="left")
        ctx["cfg_var"] = tk.StringVar(value="6.0")
        ctx["cfg"] = _entry(r3, ctx["cfg_var"], 6); ctx["cfg"].pack(side="left", padx=(6, 16))
        _label(r3, "去噪").pack(side="left")
        ctx["denoise_var"] = tk.StringVar(value="1.0")
        ctx["denoise"] = _entry(r3, ctx["denoise_var"], 6); ctx["denoise"].pack(side="left", padx=(6, 0))

        r4 = tk.Frame(page2, bg=BG); r4.pack(fill="x", pady=3)
        _label(r4, "种子(留空=每张随机)").pack(side="left")
        ctx["seed_var"] = tk.StringVar(value="")
        ctx["seed"] = _entry(r4, ctx["seed_var"], 14); ctx["seed"].pack(side="left", padx=(6, 0))

        r5 = tk.Frame(page2, bg=BG); r5.pack(fill="x", pady=3)
        _label(r5, "角色LoRA").pack(side="left")
        ctx["clora_var"] = tk.StringVar()
        ctx["clora"] = ttk.Combobox(r5, textvariable=ctx["clora_var"], state="readonly",
                                    values=[NO_CHAR_LORA] + list(self.clora_map.keys()), width=30)
        ctx["clora"].current(0)
        ctx["clora"].pack(side="left", padx=(6, 10))
        ctx["clora"].bind("<<ComboboxSelected>>", lambda e: self._p2_call(self._on_clora_change))
        tk.Label(r5, text="选中即加入叠加清单 · 可多选 · 触发词进正向词 · 旧词自动进负向词", bg=BG, fg=GRAY,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")

        r6 = tk.Frame(page2, bg=BG); r6.pack(fill="x", pady=3)
        _label(r6, "风格LoRA").pack(side="left")
        ctx["lora_var"] = tk.StringVar()
        ctx["lora"] = ttk.Combobox(r6, textvariable=ctx["lora_var"], state="readonly",
                                   values=self._style_lora_values(), width=30)
        ctx["lora"].current(0)
        ctx["lora"].pack(side="left", padx=(6, 10))
        ctx["lora"].bind("<<ComboboxSelected>>", lambda e: self._p2_call(self._on_slora_change))
        _label(r6, "权重").pack(side="left")
        ctx["lora_w_var"] = tk.StringVar(value="1.0")
        ctx["lora_w"] = _entry(r6, ctx["lora_w_var"], 6); ctx["lora_w"].pack(side="left", padx=(6, 10))
        tk.Button(r6, text="导入LoRA", command=self._import_lora_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=1).pack(side="left")
        tk.Button(r6, text="LoRA管理", command=self._lora_manager_dialog,
                  bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                  font=("Microsoft YaHei UI", 9), cursor="hand2",
                  padx=8, pady=1).pack(side="left", padx=(6, 0))

        r7 = tk.Frame(page2, bg=BG); r7.pack(fill="x", pady=3)
        _label(r7, "导入LoRA").pack(side="left")
        ctx["ilora_var"] = tk.StringVar()
        ctx["ilora"] = ttk.Combobox(r7, textvariable=ctx["ilora_var"], state="readonly",
                                    values=self._import_lora_values(), width=30)
        ctx["ilora"].current(0)
        ctx["ilora"].pack(side="left", padx=(6, 10))
        ctx["ilora"].bind("<<ComboboxSelected>>", lambda e: self._p2_call(self._on_ilora_change))
        _label(r7, "权重").pack(side="left")
        ctx["ilora_w_var"] = tk.StringVar(value="0.8")
        ctx["ilora_w"] = _entry(r7, ctx["ilora_w_var"], 6); ctx["ilora_w"].pack(side="left", padx=(6, 10))
        _label(r7, "触发词").pack(side="left")
        ctx["ilora_trig_var"] = tk.StringVar(value="")
        ctx["ilora_trig"] = _entry(r7, ctx["ilora_trig_var"], 16)
        ctx["ilora_trig"].pack(side="left", padx=(6, 0))

        r8 = tk.Frame(page2, bg=BG); r8.pack(fill="x", pady=(3, 0))
        _label(r8, "叠加清单").pack(side="left", anchor="n", pady=2)
        slf = tk.Frame(r8, bg=BG); slf.pack(side="left", fill="x", expand=True, padx=(6, 6))
        ssb = tk.Scrollbar(slf); ssb.pack(side="right", fill="y")
        ctx["stack_list"] = tk.Listbox(slf, height=3, selectmode="extended", bg=BG, fg=FG,
                                       relief="solid", bd=1, highlightthickness=0,
                                       font=("Microsoft YaHei UI", 9), activestyle="none",
                                       yscrollcommand=ssb.set)
        ctx["stack_list"].pack(side="left", fill="x", expand=True)
        ssb.config(command=ctx["stack_list"].yview)
        ctx["stack_list"].bind("<Double-Button-1>", lambda e: self._p2_call(self._stack_edit))
        sbf = tk.Frame(r8, bg=BG); sbf.pack(side="left", anchor="n")
        ctx["stack_btn_rm"] = tk.Button(sbf, text="移除选中", command=lambda: self._p2_call(self._stack_remove),
                                        bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                        font=("Microsoft YaHei UI", 9), cursor="hand2", padx=8, pady=1)
        ctx["stack_btn_rm"].pack(fill="x", pady=(0, 2))
        ctx["stack_btn_cl"] = tk.Button(sbf, text="清空", command=lambda: self._p2_call(self._stack_clear),
                                        bg=BG, fg=FG, relief="solid", bd=1, highlightthickness=0,
                                        font=("Microsoft YaHei UI", 9), cursor="hand2", padx=8, pady=1)
        ctx["stack_btn_cl"].pack(fill="x")
        tk.Label(r8, text="三行下拉选中即加入 · 顺序=生效顺序 · 双击改权重/触发词",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(side="left", anchor="n", padx=(4, 0))
        ctx["lora_stack"] = []

        # ---- 生成次数 + 生成 / 停止 ----
        rc = tk.Frame(page2, bg=BG); rc.pack(fill="x", pady=(6, 2))
        _label(rc, "生成次数（1～99）").pack(side="left")
        self.p2_count_var = tk.StringVar(value="1")
        self.p2_count = _entry(rc, self.p2_count_var, 6)
        self.p2_count.pack(side="left", padx=(6, 10))
        tk.Label(rc, text="每点一次「生成」就把当时的整套设置（含次数）排进待生成队列，按顺序出图",
                 bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9)).pack(side="left")

        br = tk.Frame(page2, bg=BG); br.pack(fill="x", pady=(6, 6))
        self.p2_btn = tk.Button(br, text="生成", command=self._p2_enqueue,
                                bg=ACCENT, fg="#ffffff", activebackground="#333333",
                                activeforeground="#ffffff", relief="flat",
                                font=("Microsoft YaHei UI", 13, "bold"),
                                cursor="hand2", padx=10, pady=6)
        self.p2_btn.pack(side="left", fill="x", expand=True)
        self.p2_stop_btn = tk.Button(br, text="停止", state="disabled",
                                     command=self._p2_stop,
                                     bg=BG, fg=GRAY, relief="solid", bd=1, highlightthickness=0,
                                     font=("Microsoft YaHei UI", 11), cursor="hand2", padx=10, pady=6)
        self.p2_stop_btn.pack(side="left", padx=(8, 0))

        # ---- 待生成队列（只读） ----
        self.p2_queue_label = tk.Label(page2, text="待生成 0 项", bg=BG, fg=FG, anchor="w", justify="left",
                                       font=("Microsoft YaHei UI", 9))
        self.p2_queue_label.pack(fill="x", pady=(2, 4))

        # ---- 预览：下方一次一张，◀ ▶ 切换；新图存好自动跳到最新 ----
        self.p2_canvas = tk.Canvas(page2, bg="#f5f5f5", height=150, highlightthickness=0)
        self.p2_canvas.pack(fill="both", expand=True, pady=(0, 2))
        pv = tk.Frame(page2, bg=BG); pv.pack(fill="x", pady=(0, 2))
        self.p2_prev_btn = tk.Button(pv, text="◀", state="disabled", command=self._p2_prev,
                                     bg=BG, fg=GRAY, relief="solid", bd=1, highlightthickness=0,
                                     font=("Microsoft YaHei UI", 9), cursor="hand2", padx=8, pady=1)
        self.p2_prev_btn.pack(side="left")
        self.p2_page_label = tk.Label(pv, text="第 0 / 0 张", bg=BG, fg=GRAY,
                                      font=("Microsoft YaHei UI", 9), width=14)
        self.p2_page_label.pack(side="left", padx=8)
        self.p2_next_btn = tk.Button(pv, text="▶", state="disabled", command=self._p2_next,
                                     bg=BG, fg=GRAY, relief="solid", bd=1, highlightthickness=0,
                                     font=("Microsoft YaHei UI", 9), cursor="hand2", padx=8, pady=1)
        self.p2_next_btn.pack(side="left")

        self.p2_status = ctx["status_label"] = tk.Label(page2, text="就绪：设置好参数与生成次数后点「生成」",
                                                       bg=BG, fg=GRAY, font=("Microsoft YaHei UI", 9), anchor="w")
        self.p2_status.pack(fill="x", pady=(0, 4))
        self.p2_photo = None

    def _p2_preset_group_apply(self):
        """第二页选中预设组 → 在第二页上下文套用（第一页不受影响）。"""
        with self._use_ctx(self._p2ctx):
            self._preset_group_apply()

    def _p2_preset_group_save(self):
        """第二页「存为组」：存的是第二页这几行的预设 + 本页叠加清单 + 本页手打词；成功后两页下拉都刷新。"""
        with self._use_ctx(self._p2ctx):
            ok = self._preset_group_save()
        if ok:
            self._preset_group_refresh()
            self._p2_call(self._preset_group_refresh)
        return ok

    # ---- 待生成队列：点「生成」只入队（按钮不锁），空闲时后台按 FIFO 一张一张出 ----
    @staticmethod
    def _p2_parse_count(text):
        t = (text or "").strip()
        if not t.isdigit():
            return None
        n = int(t)
        return n if 1 <= n <= 99 else None

    def _p2_enqueue(self):
        """点第二页「生成」：校验次数 → 拍整套设置 → 入队（最多 30 项）→ 空闲就开跑。按钮不置灰。"""
        if getattr(self, "_p1_generating", False):
            messagebox.showinfo("连续生成", "单张生成正在出图，请等它完成再排队", parent=self.root)
            return
        count = self._p2_parse_count(self.p2_count_var.get())
        if count is None:
            messagebox.showerror("连续生成", "生成次数只能填 1～99 的整数", parent=self.root)
            return
        pending = sum(1 for it in self.p2_queue if not it.get("finished"))
        if pending >= 30:
            messagebox.showinfo("连续生成", "待生成已满（最多 30 项），等前面的出完再排", parent=self.root)
            return
        try:
            state = self._collect_gen_state(self._p2ctx)
        except Exception:
            messagebox.showerror("连续生成", "步数/CFG/去噪 填得不对", parent=self.root)
            return
        label = (self._p2ctx["preset_group_var"].get() or "").strip() or "自定义"
        folder = self._p2_save_folder()
        if not pending and not getattr(self, "_p2_running", False):
            # 上一批已经全部结束：新的一批从空队列开始（待生成区与「共 N 项」只数本批）
            self.p2_queue = []
        self.p2_queue.append({"label": label, "count": count, "state": state,
                              "folder": folder, "started": False, "finished": False,
                              "ok": None, "images": [], "failed": 0, "attempts": 0})
        self._p2_refresh_queue()
        self._p2_start_worker()

    def _p2_save_folder(self):
        """旧连续生成的落盘文件夹规则：用了角色 LoRA → 角色名，否则「预设」（非法文件名字符换成 _）。"""
        char = ""
        for it in (self._p2ctx.get("lora_stack") or []):
            if it.get("kind") == "char":
                char = (it.get("label") or "").split(" · ")[-1].strip()
                if char:
                    break
        return re.sub(r'[\\/:*?"<>|]', "_", char or "预设")

    def _p2_refresh_queue(self):
        """待生成区：第一行「待生成 N 项」，之后每个待出项一行「① 组名/自定义 · 10 张」，出过错再接「 · K 张失败」。
        只读，不能单独取消某一项。"""
        pending = [it for it in self.p2_queue if not it.get("finished")]
        circ = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔㉕㉖㉗㉘㉙㉚"
        lines = ["待生成 %d 项" % len(pending)]
        for i, it in enumerate(pending):
            num = circ[i] if i < len(circ) else "(%d)" % (i + 1)
            line = "%s %s · %d 张" % (num, it.get("label") or "自定义", it.get("count", 0))
            if it.get("failed"):
                line += " · %d 张失败" % it["failed"]
            lines.append(line)
        self.p2_queue_label.config(text="\n".join(lines))

    def _p2_start_worker(self):
        """有没开始的项就起后台线程串行出图，同时点亮「停止」；已经在跑就什么都不做。"""
        if getattr(self, "_p2_running", False):
            return
        if not any(not it.get("finished") and not it.get("started") for it in self.p2_queue):
            return
        self._p2_stop_flag.clear()
        self._p2_running = True
        self._p2_set_stop_enabled(True)
        threading.Thread(target=self._p2_worker, daemon=True).start()

    def _p2_worker(self):
        """纯后台：FIFO 逐项出图，一项 = 生成次数张，一张一张来。
        停止只置标记：当前这张照常出完、存好，然后取消队列里还没开始的项；绝不直接碰 Tk 控件。"""
        final = ""
        try:
            while not self._p2_stop_flag.is_set():
                item = self._p2_take_next()
                if item is None:
                    break
                n = item.get("count", 1)
                item_total = len(self.p2_queue)
                item_idx = self.p2_queue.index(item) + 1
                base_seed = item["state"].get("seed")
                folder = item.get("folder") or "预设"
                out_dir = os.path.join(DRAW_DIR, "连续生成", folder)
                stamp = time.strftime("%m%d_%H%M%S")
                safe = re.sub(r'[\\/:*?"<>|]', "_", item.get("label") or "自定义")[:60]
                for k in range(n):
                    if self._p2_stop_flag.is_set():
                        break
                    item["attempts"] = item.get("attempts", 0) + 1
                    seq = sum(it.get("attempts", 0) for it in self.p2_queue)
                    # 种子：空 = 每张随机；填了 = 本项第一张用它，之后每张 +1
                    seed = (base_seed + k) if base_seed is not None else random.randint(1, 2**31)
                    fname = "%03d_%s_%s_seed%d.png" % (seq, safe, stamp, seed)
                    self._p2_set_status("第 %d / %d 项 · 正在出第 %d / %d 张" % (item_idx, item_total, k + 1, n))
                    res = self._run_generate(item["state"], seed=seed, status=lambda _t: None,
                                             show=False, popup=False, out_dir=out_dir, fname=fname)
                    if res.get("ok"):
                        item["images"].append(res.get("path"))
                        self._ui(lambda p=res.get("path"): self._p2_add_image(p))
                    else:
                        item["failed"] = item.get("failed", 0) + 1
                        self._ui(self._p2_refresh_queue)
                self._p2_finish(item, not item.get("failed"))
        finally:
            if self._p2_stop_flag.is_set():
                unstarted = [it for it in self.p2_queue if not it.get("started") and not it.get("finished")]
                self.p2_queue = [it for it in self.p2_queue if it.get("started") or it.get("finished")]
                produced = sum(len(it.get("images") or []) for it in self.p2_queue)
                final = "已停止：已出 %d 张，取消 %d 项" % (produced, len(unstarted))
            else:
                final = "全部完成：共 %d 项，成功 %d 张，失败 %d 张" % (
                    len(self.p2_queue),
                    sum(len(it.get("images") or []) for it in self.p2_queue),
                    sum(it.get("failed", 0) for it in self.p2_queue))
            self._p2_running = False
            self._ui(lambda: self._p2_after_worker(final))

    def _p2_after_worker(self, final=""):
        """主线程收尾：刷新待生成区、关停止、写最终状态；跑的过程中又排进来的项接着跑。"""
        self._p2_refresh_queue()
        self._p2_set_stop_enabled(False)
        if final:
            self.p2_status.config(text=final)
        elif not any(not it.get("finished") for it in self.p2_queue):
            self.p2_status.config(text="就绪")
        self._p2_stop_flag.clear()
        if any(not it.get("finished") and not it.get("started") for it in self.p2_queue):
            self._p2_start_worker()

    def _p2_take_next(self):
        """取下一项还没开始的（按入队顺序）；没有就 None。"""
        for it in self.p2_queue:
            if not it.get("started") and not it.get("finished"):
                it["started"] = True
                return it
        return None

    def _p2_finish(self, item, ok):
        """一项结束：标记完成（ok=False 表示有失败的图，已出的张数保留）。"""
        item["finished"] = True
        item["ok"] = bool(ok)
        self._ui(self._p2_refresh_queue)

    def _p2_set_status(self, text):
        """第二页状态条（后台线程可调，走 _ui 队列）。"""
        self._ui(lambda: self.p2_status.config(text=text))

    def _p2_set_stop_enabled(self, enabled):
        self._ui(lambda: self.p2_stop_btn.config(state="normal" if enabled else "disabled",
                                                 fg=FG if enabled else GRAY))

    def _p2_stop(self):
        """停止：只置标记、不改界面；当前这张出完存好，再取消队列里没开始的项（见 _p2_worker）。"""
        self._p2_stop_flag.set()

    # ---- 预览：下方的图 + ◀ ▶ 单张切换 ----
    def _p2_add_image(self, path):
        """新图存好后追加进预览列表并自动跳到最新一张（主线程调用）。"""
        if not path:
            return
        self.p2_images.append(path)
        self._p2_preview_show(len(self.p2_images))

    def _p2_preview_show(self, idx=None):
        """画第 idx 张（从 1 起）；不传 = 保持当前张。到头 / 到尾按钮置灰，点了不换。"""
        m = len(self.p2_images)
        if m == 0:
            self.p2_index = 0
            self.p2_photo = None
            self.p2_canvas.delete("all")
            self.p2_page_label.config(text="第 0 / 0 张")
            self.p2_prev_btn.config(state="disabled", fg=GRAY)
            self.p2_next_btn.config(state="disabled", fg=GRAY)
            return
        if idx is None:
            idx = self.p2_index or 1
        idx = max(1, min(m, int(idx)))
        self.p2_index = idx
        self.p2_page_label.config(text="第 %d / %d 张" % (idx, m))
        self.p2_prev_btn.config(state="normal" if idx > 1 else "disabled", fg=FG if idx > 1 else GRAY)
        self.p2_next_btn.config(state="normal" if idx < m else "disabled", fg=FG if idx < m else GRAY)
        self._p2_render(self.p2_images[idx - 1])

    def _p2_prev(self):
        if self.p2_index > 1:
            self._p2_preview_show(self.p2_index - 1)

    def _p2_next(self):
        if self.p2_index < len(self.p2_images):
            self._p2_preview_show(self.p2_index + 1)

    def _p2_render(self, path):
        """把一张图缩放画进第二页画布（与第一页 _show_image 同一套缩放规则）。"""
        try:
            from PIL import Image, ImageTk
            img = Image.open(path)
            cw = self.p2_canvas.winfo_width() or 700
            ch = self.p2_canvas.winfo_height() or 150
            ratio = min((cw - 20) / img.width, (ch - 20) / img.height, 1.0)
            if ratio < 1.0:
                img = img.resize((max(1, int(img.width * ratio)), max(1, int(img.height * ratio))), Image.LANCZOS)
            self.p2_photo = ImageTk.PhotoImage(img)
            self.p2_canvas.delete("all")
            self.p2_canvas.create_image(cw // 2, ch // 2, image=self.p2_photo)
        except Exception:
            pass

    def _on_archive_list_select(self, event=None):
        """第三页：点列表项显示对应的完整提示词。"""
        sel = self.archive_list.curselection()
        if not sel:
            return
        i = sel[0]
        if i < len(self.pending_presets):
            p = self.pending_presets[i]
            lines = []
            lines.append("【预设】" + p.get("name", ""))
            if p.get("positive"):
                lines.append("【正向】" + p["positive"])
            if p.get("negative"):
                lines.append("【负向】" + p["negative"])
            _set_text(self.archive_prompt_preview, "\n".join(lines), lock=True)

    # ---------- 单条预设管理（2026-12-06 起在第五页「提示词管理 › 单条预设」，原第四页；前面几页逻辑完全不动） ----------
    @staticmethod
    def _mgmt_tags(text):
        """逗号或换行都算分隔符，切成 tag 列表。"""
        return [t.strip() for t in str(text or "").replace("\n", ",").split(",") if t.strip()]

    def _mgmt_set_status(self, text):
        self.mgmt_status.config(text=text)

    def _mgmt_write(self, presets):
        """整库写回 presets.json（原子写、损坏文件先备份、保留 version / 说明 等顶层字段），并同步刷新第一 / 二页的预设。
        写入失败返回 False（已弹错误提示），调用方不要再报成功。"""
        raw = _read_presets_raw()
        if not self._write_presets(presets, raw):
            return False
        self._refresh_presets()
        self._mgmt_refresh()
        return True

    def _mgmt_filter_groups(self):
        """筛选下拉的候选：「全部」+ 库里当前出现过的分组（PRESET_GROUPS 固定分组按固定顺序在前，自定义分组字典序在后）。
        当前选中的分组在库里已没有条目时仍保留在列表里（筛选值不丢）。"""
        present = {_preset_group(p) for p in self.presets}
        groups = [g for g in PRESET_GROUPS if g in present] + sorted(present - set(PRESET_GROUPS))
        cur = (self.mgmt_filter_var.get() or "").strip()
        if cur and cur != MGMT_FILTER_ALL and cur not in groups:
            groups.append(cur)
        return [MGMT_FILTER_ALL] + groups

    def _mgmt_refresh(self):
        """按「搜索关键词（名字 / 正文 / 所属分组名包含）」且「分组筛选」刷新列表；全选 / 反选 / 批量操作都只作用于这里显示的条目。
        显示顺序（2026-12-06）：按 PRESET_GROUPS 的固定分组顺序归类排，库里的自定义分组按字典序排在固定分组之后，
        同一分组内部保持库里的原顺序（不按名字排——每组里的先后是人工整理过的）；筛选「全部」和筛选某个分组都按这个规则。"""
        kw = (self.mgmt_search_var.get() or "").strip().lower()
        grp = (self.mgmt_filter_var.get() or "").strip()
        if grp == MGMT_FILTER_ALL:
            grp = ""
        # 分组下拉：PRESET_GROUPS 已知值 + 库里当前出现的自定义值；custom 同时用作列表的分组排序依据
        custom = sorted({_preset_group(p) for p in self.presets} - set(PRESET_GROUPS))
        rank = {g: i for i, g in enumerate(PRESET_GROUPS)}
        rank.update({g: len(PRESET_GROUPS) + i for i, g in enumerate(custom)})
        items = []
        for p in self.presets:
            g = _preset_group(p)
            if grp and g != grp:
                continue
            blob = "%s %s %s %s" % (p.get("name", ""), p.get("positive", ""), p.get("negative", ""), g)
            if kw in blob.lower():
                items.append((rank.get(g, len(rank)), p))
        items.sort(key=lambda t: t[0])     # 稳定排序：同一分组内部保持库里的原顺序
        items = [p for _k, p in items]
        self.mgmt_items = items
        self.mgmt_list.delete(0, "end")
        for p in items:
            self.mgmt_list.insert("end", "%s   [正 %d 词 / 负 %d 词]   · %s" % (
                p.get("name", ""), len(self._mgmt_tags(p.get("positive"))),
                len(self._mgmt_tags(p.get("negative"))), _preset_group(p)))
        self.mgmt_group.configure(values=list(PRESET_GROUPS) + custom)
        # 筛选下拉：只列库里出现过的分组（没有条目的固定分组不出现）
        self.mgmt_filter.configure(values=self._mgmt_filter_groups())
        self.mgmt_count.config(text="%d / %d 条" % (len(items), len(self.presets)))

    def _mgmt_group_get(self):
        """编辑区「分组」下拉的当前值（可下拉也可手输）：去首尾空格、归一（「动作 · 常规」→「动作·常规」）；
        空 → 空串（保存时按名字推断）。"""
        g = (self.mgmt_group_var.get() or "").strip()
        return _preset_group({"name": "", "group": g}) if g else ""

    def _mgmt_select_all(self):
        self.mgmt_list.selection_set(0, "end")

    def _mgmt_clear_sel(self):
        self.mgmt_list.selection_clear(0, "end")

    def _mgmt_invert(self):
        sel = set(self.mgmt_list.curselection())
        self.mgmt_list.selection_clear(0, "end")
        for i in range(self.mgmt_list.size()):
            if i not in sel:
                self.mgmt_list.selection_set(i)

    def _mgmt_on_select(self):
        sel = list(self.mgmt_list.curselection())
        if not sel:
            return
        i = sel[-1]
        if i >= len(self.mgmt_items):
            return
        p = self.mgmt_items[i]
        name = p.get("name", "")
        self.mgmt_edit_origin = name
        self.mgmt_name_var.set(name)
        self.mgmt_edit_name.set("正在编辑：%s" % name)
        self.mgmt_group_var.set(_preset_group(p))
        _set_text(self.mgmt_pos, p.get("positive", ""))
        _set_text(self.mgmt_neg, p.get("negative", ""))
        self.mgmt_drop_var.set(p.get("drop") if isinstance(p.get("drop"), str) else "")   # 没有 drop 字段的预设回显空

    def _mgmt_drop_get(self):
        """编辑区「选中时拿掉的词」的当前值：逗号分隔 → 去空、按裸标签键去重、", " 连接的标准写法；留空 / 全是空 → 空串（不写 drop 字段）。"""
        return ", ".join(_preset_drop_tags({"drop": self.mgmt_drop_var.get()}))

    def _mgmt_save_one(self):
        origin = getattr(self, "mgmt_edit_origin", None)
        if not origin or origin not in self.preset_map:
            messagebox.showwarning("预设管理", "请先在列表里点选一条预设再编辑。", parent=self.root)
            return
        name = (self.mgmt_name_var.get() or "").strip()
        pos = self.mgmt_pos.get("1.0", "end").strip()
        neg = self.mgmt_neg.get("1.0", "end").strip()
        group = self._mgmt_group_get()
        drop = self._mgmt_drop_get()
        if not name:
            messagebox.showwarning("预设管理", "预设名不能为空。", parent=self.root)
            return
        if name != origin and name in self.preset_map:
            if not messagebox.askyesno("名字重复", "已存在同名预设「%s」，覆盖它吗？" % name,
                                       parent=self.root):
                return
        out, done = [], False
        for p in self.presets:
            n = p.get("name")
            if n == origin:
                q = dict(p); q["name"] = name; q["positive"] = pos; q["negative"] = neg
                q["group"] = group or _preset_group(p)
                if drop:
                    q["drop"] = drop              # 「选中时拿掉的词」有内容才写这个字段；其它字段原样保留
                else:
                    q.pop("drop", None)          # 清空 → 这条预设不再带 drop
                out.append(q); done = True
            elif n == name:
                continue  # 覆盖同名：丢掉旧的那条
            else:
                out.append(p)
        if not done:
            out.append(self._preset_card(name, pos, neg, None, group, drop))
        if not self._mgmt_write(out):
            return
        self.mgmt_edit_origin = name
        self.mgmt_edit_name.set("正在编辑：%s" % name)
        self._mgmt_set_status("✓ 已保存「%s」" % name)
        messagebox.showinfo("保存成功", "预设「%s」已保存。" % name, parent=self.root)

    def _mgmt_new(self):
        # 新建会把编辑区的正向 / 反向清空：里面还有手工拼好的词时先确认，避免一键丢掉
        if (self.mgmt_pos.get("1.0", "end").strip() or self.mgmt_neg.get("1.0", "end").strip()) and \
                not messagebox.askyesno("新建预设", "编辑区里还有内容，点「新建」会把它们清空。\n要先保留请先点「保存这条修改」。\n\n仍要新建吗？",
                                        parent=self.root):
            self._mgmt_set_status("已取消新建：编辑区内容未动")
            return
        name = simpledialog.askstring("新建预设", "给新预设起个名字：", parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        if name in self.preset_map:
            messagebox.showwarning("名字重复", "已存在同名预设「%s」，请换一个名字。" % name,
                                   parent=self.root)
            return
        # 新建：正向 / 反向清空；分组和「选中时拿掉的词」沿用编辑区当前值写进新预设（编辑区这两个框不清空，接着改即可）
        out = list(self.presets) + [self._preset_card(name, "", "", None, self._mgmt_group_get(), self._mgmt_drop_get())]
        if not self._mgmt_write(out):
            return
        self.mgmt_edit_origin = name
        self.mgmt_name_var.set(name)
        self.mgmt_edit_name.set("新建：%s" % name)
        _set_text(self.mgmt_pos, "")
        _set_text(self.mgmt_neg, "")
        self._mgmt_set_status("已新建「%s」，填好正/负向后点「保存这条修改」" % name)
        messagebox.showinfo("新建成功",
                            "已新建空预设「%s」。\n请在下方编辑区填入正向/负向提示词，再点「保存这条修改」。"
                            % name, parent=self.root)

    def _mgmt_targets(self):
        """集体操作的对象：勾选的条目；没勾选时询问是否对「全部」生效——
        列表正按分组筛选时就只问当前显示的这些条目，不碰被筛掉的。"""
        sel = list(self.mgmt_list.curselection())
        if sel:
            return [self.mgmt_items[i]["name"] for i in sel if i < len(self.mgmt_items)]
        if not self.presets:
            return []
        if len(self.mgmt_items) != len(self.presets):
            if messagebox.askyesno("未勾选", "没有勾选任何预设。\n列表正按条件筛选，要对当前显示的 %d 组生效吗？\n（被筛掉的 %d 组不动）"
                                   % (len(self.mgmt_items), len(self.presets) - len(self.mgmt_items)),
                                   parent=self.root):
                return [p["name"] for p in self.mgmt_items]
            return []
        if messagebox.askyesno("未勾选", "没有勾选任何预设。\n要对全部 %d 组生效吗？" % len(self.presets),
                               parent=self.root):
            return [p["name"] for p in self.presets]
        return []

    def _mgmt_ask_two(self, title, l1, l2):
        win = tk.Toplevel(self.root)
        win.title(title); win.geometry("440x180"); win.configure(bg=BG)
        win.transient(self.root); win.grab_set()
        tk.Label(win, text=l1, bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(14, 2))
        v1 = tk.StringVar(); _entry(win, v1, 40).pack(fill="x", padx=16)
        tk.Label(win, text=l2, bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(10, 2))
        v2 = tk.StringVar(); _entry(win, v2, 40).pack(fill="x", padx=16)
        out = {"v": None}
        def ok():
            a = (v1.get() or "").strip()
            if not a:
                return
            out["v"] = (a, (v2.get() or "").strip())
            win.destroy()
        tk.Button(win, text="确定", command=ok, bg=ACCENT, fg="#ffffff", relief="flat",
                  font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2",
                  padx=14, pady=3).pack(pady=14)
        win.wait_window()
        return out["v"]

    def _mgmt_bulk(self, mode):
        names = self._mgmt_targets()
        if not names:
            self._mgmt_set_status("已取消：没有选中任何预设")
            return
        label = {
            "append_pos": "追加正向词", "append_neg": "追加负向词", "remove": "删除指定词",
            "replace": "替换词", "set_neg": "统一负向词", "prefix": "名字加前缀",
            "suffix": "名字加后缀", "rename": "改名替换",
        }.get(mode, mode)
        if mode == "replace":
            val = self._mgmt_ask_two("替换词", "要被替换掉的文字（在正向/负向提示词里查找）：",
                                     "替换成（留空 = 直接删除该文字）：")
            if not val:
                return
        elif mode == "rename":
            val = self._mgmt_ask_two("改名替换", "预设名里要被替换掉的文字：",
                                     "替换成（留空 = 直接删除该文字）：")
            if not val:
                return
        else:
            prompts = {
                "append_pos": "给每条预设的正向末尾追加词（英文逗号分隔，可一次多个）：",
                "append_neg": "给每条预设的负向末尾追加词（英文逗号分隔，可一次多个）：",
                "remove": "删除含有这段文字的 tag（正向和负向都会查）：",
                "set_neg": "把选中预设的负向词统一替换成（英文逗号分隔）：",
                "prefix": "给选中预设的名字统一加上前缀：",
                "suffix": "给选中预设的名字统一加上后缀：",
            }
            val = simpledialog.askstring("集体修改 · %s" % label, prompts.get(mode, "输入内容："),
                                         parent=self.root)
            if not val or not val.strip():
                return
            val = val.strip()
        if not messagebox.askyesno("确认集体修改",
                                   "将对 %d 组预设执行「%s」。\n确定吗？" % (len(names), label),
                                   parent=self.root):
            self._mgmt_set_status("已取消集体修改")
            return

        target = set(names)
        used = {p.get("name") for p in self.presets if p.get("name") not in target}
        changed, renamed, skipped = 0, 0, []
        out = []
        for p in self.presets:
            if p.get("name") not in target:
                out.append(p); continue
            q = dict(p)
            q.setdefault("name", ""); q.setdefault("positive", ""); q.setdefault("negative", "")
            if mode in ("append_pos", "append_neg"):
                field = "positive" if mode == "append_pos" else "negative"
                have = {t.lower() for t in self._mgmt_tags(q[field])}
                fresh = [w for w in self._mgmt_tags(val) if w.lower() not in have]
                if fresh:
                    base = q[field].rstrip().rstrip(",")
                    q[field] = (base + ", " + ", ".join(fresh)) if base else ", ".join(fresh)
            elif mode == "remove":
                key = val.lower()
                for f in ("positive", "negative"):
                    tags = self._mgmt_tags(q[f])
                    kept = [t for t in tags if key not in t.lower()]
                    if len(kept) != len(tags):
                        q[f] = ", ".join(kept)
            elif mode == "set_neg":
                q["negative"] = ", ".join(self._mgmt_tags(val))
            elif mode == "replace":
                a, b = val
                for f in ("positive", "negative"):
                    q[f] = ", ".join(t.replace(a, b) if a in t else t
                                     for t in self._mgmt_tags(q[f]))
            elif mode in ("prefix", "suffix", "rename"):
                old = q["name"]
                if mode == "prefix":
                    nn = val + old
                elif mode == "suffix":
                    nn = old + val
                else:
                    a, b = val
                    nn = old.replace(a, b) if a in old else old
                if nn != old:
                    if not nn or nn in used:
                        skipped.append(old)
                    else:
                        used.add(nn); q["name"] = nn; renamed += 1
            if q != p:
                changed += 1
            out.append(q)
        if not self._mgmt_write(out):
            return
        extra = ""
        if skipped:
            extra = "\n有 %d 组因新名字为空或重名被跳过：%s" % (len(skipped), "、".join(skipped[:8]))
        if renamed:
            extra += "\n其中改名 %d 组" % renamed
        self._mgmt_set_status("✓ %s 完成：影响 %d 组，实际改动 %d 组" % (label, len(names), changed))
        messagebox.showinfo("集体修改完成",
                            "已对 %d 组预设执行「%s」\n实际改动 %d 组%s\n\n第一页 / 第二页的预设已同步刷新。"
                            % (len(names), label, changed, extra), parent=self.root)

    def _mgmt_delete(self):
        sel = list(self.mgmt_list.curselection())
        if not sel:
            messagebox.showwarning("批量删除", "请先在列表里勾选要删除的预设（Ctrl / Shift 多选）。",
                                   parent=self.root)
            return
        names = [_field(self.mgmt_items[i], "name") for i in sel if i < len(self.mgmt_items)]
        preview = "、".join(names[:12])
        if len(names) > 12:
            preview += " 等 %d 组" % len(names)
        if not messagebox.askyesno("批量删除",
                                   "确定删除以下 %d 组预设吗？\n\n%s\n\n删除前会自动备份一份到 %s。"
                                   % (len(names), preview, os.path.dirname(PRESET_FILE)), parent=self.root):
            return
        bak = ""
        try:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            bak = os.path.join(os.path.dirname(PRESET_FILE), "presets_备份_%s.json" % stamp)
            with open(PRESET_FILE, "r", encoding="utf-8") as f:
                data = f.read()
            with open(bak, "w", encoding="utf-8") as f:
                f.write(data)
        except Exception:
            bak = ""
        kill = set(names)
        if not self._mgmt_write([p for p in self.presets if p.get("name") not in kill]):
            return
        self.mgmt_edit_origin = None
        self._mgmt_set_status("✓ 已删除 %d 组预设%s"
                              % (len(names), "（备份：%s）" % bak if bak else ""))
        messagebox.showinfo("删除完成",
                            "已删除 %d 组预设。\n%s\n第一页 / 第二页的预设已同步刷新。"
                            % (len(names), ("备份文件：\n%s" % bak) if bak else ""), parent=self.root)

    def _mgmt_export(self):
        path = filedialog.asksaveasfilename(
            title="导出预设库备份", defaultextension=".json",
            filetypes=[("JSON 文件", "*.json")],
            initialdir=os.path.dirname(PRESET_FILE),
            initialfile="presets_备份.json", parent=self.root)
        if not path:
            return
        try:
            with open(PRESET_FILE, "r", encoding="utf-8") as f:
                data = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(data)
            messagebox.showinfo("导出成功", "已导出 %d 组预设到：\n%s" % (len(self.presets), path),
                                parent=self.root)
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=self.root)

    def _mgmt_import(self):
        path = filedialog.askopenfilename(
            title="导入预设（按名字合并）", filetypes=[("JSON 文件", "*.json")],
            initialdir=os.path.dirname(PRESET_FILE), parent=self.root)
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            incoming = data.get("presets", []) if isinstance(data, dict) else data
            incoming = [p for p in incoming
                        if isinstance(p, dict) and p.get("name") and (str(p.get("positive") or "").strip()
                                                                      or str(p.get("negative") or "").strip())]
        except Exception as e:
            messagebox.showerror("导入失败", "文件解析失败：%s" % e, parent=self.root)
            return
        if not incoming:
            messagebox.showwarning("导入失败", "文件里没有可用的预设（需要 name + 正向或负向）。", parent=self.root)
            return
        overwrite = messagebox.askyesno(
            "同名处理", "共读到 %d 组预设。\n遇到同名时：\n\n「是」= 用导入的覆盖现有\n「否」= 保留现有的、跳过同名"
            % len(incoming), parent=self.root)
        merged = {p["name"]: p for p in self.presets}
        n_new = n_ov = n_skip = 0
        for p in incoming:
            n = p["name"]
            # 分组写入前归一（「动作 · 常规」→「动作·常规」），没有就按名字推断
            item = {"name": n, "positive": p.get("positive", ""), "negative": p.get("negative", ""),
                    "group": _preset_group(p)}
            if _preset_drop_tags(p):       # 导入的那条带 drop → 一起带进来（规范化写法）；没有 → 不写这个字段
                item["drop"] = ", ".join(_preset_drop_tags(p))
            if n in merged:
                if overwrite:
                    merged[n] = item; n_ov += 1
                else:
                    n_skip += 1
            else:
                merged[n] = item; n_new += 1
        if not self._mgmt_write(list(merged.values())):
            return
        self._mgmt_set_status("✓ 导入完成：新增 %d / 覆盖 %d / 跳过 %d" % (n_new, n_ov, n_skip))
        messagebox.showinfo("导入完成",
                            "新增 %d 组，覆盖 %d 组，跳过 %d 组。\n共 %d 组预设。"
                            % (n_new, n_ov, n_skip, len(merged)), parent=self.root)

    # ---------- 批量归档（产物写入提示词预设库） ----------
    def _load_preset_md_dialog(self):
        paths = filedialog.askopenfilenames(
            title="选择批量预设 MD 文件",
            filetypes=[("Markdown 文件", "*.md"), ("所有文件", "*.*")])
        if paths:
            try:
                text = open(paths[0], "r", encoding="utf-8").read()
            except Exception as e:
                messagebox.showerror("加载失败", str(e))
                return
            self._apply_presets(text)

    def _paste_preset_text(self):
        win = tk.Toplevel(self.root)
        win.title("粘贴批量预设文本")
        win.geometry("640x560")
        win.configure(bg=BG)
        tk.Label(win, text="把 AI 生成的批量预设文本粘贴到下面，点「解析」",
                 bg=BG, fg=FG, font=("Microsoft YaHei UI", 11)).pack(pady=(12, 6))
        txt = tk.Text(win, wrap="word", relief="solid", bd=1, highlightthickness=0,
                      font=("Microsoft YaHei UI", 10), padx=10, pady=8)
        txt.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        def do_parse():
            text = txt.get("1.0", "end")
            win.destroy()
            self._apply_presets(text)

        tk.Button(win, text="解析", command=do_parse,
                  bg=ACCENT, fg="#ffffff", activebackground="#333333",
                  activeforeground="#ffffff", relief="flat",
                  font=("Microsoft YaHei UI", 12, "bold"),
                  cursor="hand2", padx=12, pady=4).pack(pady=(0, 14))

    def _apply_presets(self, text):
        presets = parse_preset_md(text)
        if not presets:
            messagebox.showerror("解析失败", "没解析出预设（需含 ## 预设名 和 正向：）")
            return
        self.pending_presets = presets
        self.archive_list.delete(0, "end")
        for p in presets:
            self.archive_list.insert("end", "%s  [正向 %d 词]" % (p["name"], len(p["positive"].split(","))))
        self.archive_list.select_set(0, "end")
        self.archive_status.config(text="解析出 %d 个预设，点「归档到预设库」写入提示词预设" % len(presets))

    def _archive_presets(self):
        if not self.pending_presets:
            self.archive_status.config(text="请先加载/粘贴一批预设")
            messagebox.showwarning("批量归档", "请先「加载 MD 文件」或「粘贴文本」，解析出预设后再归档。",
                                   parent=self.root)
            return
        sel = list(self.archive_list.curselection())
        items = [self.pending_presets[i] for i in sel] if sel else list(self.pending_presets)
        # 归档前快照已有预设名，用来区分「新增」和「覆盖更新」
        existing = set(self.preset_map.keys())
        added = 0
        names = []
        for p in items:
            if not p.get("name") or not p.get("positive"):
                continue
            self._add_preset(p["name"], p["positive"], p.get("negative", ""), p.get("group"))
            added += 1
            names.append(p["name"])
        if added:
            updated = sum(1 for n in names if n in existing)
            new_cnt = added - updated
            self._refresh_presets()
            self.archive_status.config(
                text="✓ 归档成功：已写入 %d 个预设（新增 %d / 覆盖 %d），第一页、第二页已刷新"
                     % (added, new_cnt, updated))
            shown = names[:20]
            name_text = "、".join(shown)
            if len(names) > 20:
                name_text += " 等 %d 个" % len(names)
            messagebox.showinfo(
                "归档成功",
                "已成功归档 %d 个提示词预设（新增 %d 个，覆盖更新 %d 个）\n\n"
                "%s\n\n"
                "现在可在「单张生成」页的预设下拉框直接选用，\n"
                "或在「连续生成」页把预设组排进待生成队列出图。"
                % (added, new_cnt, updated, name_text),
                parent=self.root)
        else:
            self.archive_status.config(text="没有归档任何预设（预设名或正向提示词为空）")
            messagebox.showwarning("归档失败",
                                   "没有归档任何预设。\n请检查每个 ## 块是否都写了「正向：」内容。",
                                   parent=self.root)

    def _ui(self, fn):
        """任意线程安全地把 UI 操作交给主线程：后台线程只入队，不碰 Tk。"""
        if threading.current_thread() is threading.main_thread():
            try:
                fn()
            except Exception:
                pass
            return
        try:
            self._ui_q.put(fn)
        except Exception:
            pass

    def _pump_ui(self):
        """主线程定时泵：执行后台线程投递的 UI 回调。"""
        try:
            while True:
                fn = self._ui_q.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        try:
            self.root.after(80, self._pump_ui)
        except Exception:
            pass


    # ---------- 品牌标志（SEE 图案）----------
    def _setup_brand(self, root):
        """窗口 / 任务栏图标 + 标题行左侧那张图。图是 base64 内嵌的，不读外部文件：
        只拷一个 exe 出去也照样带图标。任何一步失败都只当没图，绝不影响程序启动。 窗口图标一次给 16/24/32/64 四张（小尺寸用纯黑实心，点阵缩到 16px 会糊），由系统挑最合适的。"""
        self._logo_img = None
        try:
            root.iconphoto(True, *[tk.PhotoImage(data=b) for b in LOGO_B64_ICONS])
        except Exception:
            pass
        try:
            self._logo_img = tk.PhotoImage(data=LOGO_B64_ROW)
        except Exception:
            self._logo_img = None


def _style_lora_weight(app, sl):
    """风格 LoRA 选中时真正用的权重：档案里写了 weight 就把它填回第一页的权重输入框（客户还能改），
    没写就沿用框里现值；框里被清空 / 写成乱码时回落到档案值，再没有就 0.8。
    实现单独放这里（而不是改上面那几行），是为了不动任何已有行号——04 文档里有几十处 app.py:NNNN 锚点。"""
    rec = sl.get("weight") if isinstance(sl, dict) else None
    if rec not in (None, ""):
        try:
            app.lora_w_var.set(str(rec))
            return float(rec)
        except Exception:
            pass
    try:
        return float(app.lora_w_var.get())
    except (TypeError, ValueError, AttributeError):
        try:
            return float(rec) if rec not in (None, "") else 0.8
        except Exception:
            return 0.8


# ==================== 品牌标志内嵌图（base64 PNG）====================
# 母图来自 D:\桌面\艺术\final_assets\SEE_multicolor_dots.png；重新生成 / 换图：
#   python _总控\_brand_assets.py  →  python _总控\_brand_patch.py
# 换完这两行不用改别处，但必须重新打包 exe（APP_VERSION 同步 +0.0.1，客户报障时好对上构建）。
LOGO_B64_ROW = "iVBORw0KGgoAAAANSUhEUgAAACwAAAAsCAYAAAAehFoBAAAIvUlEQVR42s1ZbXBU5RV+znnvbhLId/gmiUIC4SsBDCJGIBStigZbCtsiihVoMdQidbTtaJWIooJ26lQ7VKbQitPJtBmVsR1bMTAtaCVRQKCCQiNEAgGTXUJ2YZPde9/39Mfeka98LI5C3pn3x957997nno/nPOdchfgXAWAAyv0t6MGLQAxmC0wMuoJAVPyXCkRMgUBuAmAA+F2r96jFECEvvMM9eeNqp01eHv399FUyqX+fIIAUJsLlBs3dnSdWYhC97cbSionXjv4+9gUO2YFI5B0A7VqE4ohlBmCVotSq8vlUVRWUCLhCKtjnq1JAqeV6+mt5cYti9/nx6hvf1LNGLw4D+Jb7nt09QBExmLuPOiaG6y3uFlC32UYEETmVJZt5REoLZydlH2wINxARdWZdAkBgpcVoiGA8gEnZGZmFAzOoX+9M3TucwHSoPYsQSAqGmuvrI2eC/wLwNjMZY4TdHPlKgIVimEJ9zF6cQdB7tO1opof5WCcWdo+RgdF3p+QXPzA5545r70zsj+vpLTjjDiKxOISPMrLwtH86wvvmYuHhBGTWVT68Yd/6Dz5pbVnERB8b6Rx0HBYGIFbYn9OIXpYm1MCLjm1LgI9RMUroyRXrR857boEvcz5k5zr8N/x3pybLBh0rAgW8ZJNCftSPYHgdPqkLy4I+ftT+Nm9i2QsH3tq2JzRBBAEidGnpTuPQioXgdWuW5smfHh8pAEos7pASFcXidV3Jg7+S21cdjU4cU6ZXPvmYfLhvt4Sitly8HDnc8JncW14ua5YNjPznvSmSnJbwKhHB57sUyj0nH6yYDwpfWj7IvLxurADqRvclVAdg5+XNWSwzng9EbxgxUXbsfv88eMZo0dqJbaPFmLPnymbOkikbf+SMXjLPATCGFMeVhBcBVooAoOCehwrt8hdnCqDKmOlcwCQiBOSnJufmHZu9Zo8eVjRH1364VUREIpGIaK2ls2XbtogYObB7jwz3ldkLnn5Xsjypv4ndutS6VB6GieWRvS2UrmsihQB0gjkvwWAxWwLULSmY89ygQ1v2m8V3DOGJE6bCtm14vV4wd/4Yy7KgtWD42CJck5zNQ2oSMTp76vSYIf6tLxmwi8vm5gLnqpPjwUAChM7mJCtbljuckl+09AZntKSe+Csv/sUjMMbAsqy43ChiICKYVFJEeYEXUZIeGQqgr8VKLmQj7l5AEABEKJgRTfNnwgt4zuVbMToFK+ipoqkPD276tEZmlY3j1JQMGGMQo+o4TEIEIsKQvJGw+FMM6RXqDSDdpdRLAgwSAYBo/hdBe8qRvWgHGAJg1CgCyHgy+r9SvHDDoz88Pck5Uv8Kz16wECICpS4tyUUMnDZBYlEz2oeccABEOmL6brXElqmbrdy0NMrUzSYnqRFgeABB1RP7NCCcO3j8NZPyfqA37F3G8x+cg+z+ORCRuK0LAGIMiBg1m/8pY0dDPviivRHAcelAd3NXRY5I6Zu2TneOtLa2eEP77dyMnQKGIgg2r76PAZiUUyH/yLffVVNmjEF5+f3Qju4yyS5ctm3D8njwt3e2Y0DjX0xbP4veqG15nQhRbcS6ELDVeaaRiGAYJ/KEyRk5pbfdnJhmjWwhGPYCgk3+TQqAfbi17kBh5qbiQOCQOW1rTuJ43C8wxkARwePxYNuOj7FtfbleuSRZ3fpQU6AtGHnedVIcla6iggEgKWfor78zY3W0quxVaZw1V/Y+MUYWzcxyADUtRsPwqpjb57w24xrZtDTfqdq4KVa/bEcc5+JtO45ofbZaRERkQ+VGWTmz2Im8PsIsuHOQALhdcfzNBTEpAEgvGXXv6TfvqpZ5w0s+Gz9gUCVgLQMw5jyGEKFRgLcgJ+PA6V0jpPznk+zN1dUi0nmhEBHxB5tkY3W1PH33T/SWRQW2/9VR8t2b+kQA3NVBFe1S/BDFYiY1V7Q4Ldul8uD7DwB4iwhgArQ5K32ISDFT1DS03H//M6o6bdkt1oOVtc6tVTU0cmI/zhiYC6/ywjg2wmda0XgyKMcb2sRuiMqIo+3qnt5+3pqSyEsq6nYcPHzmp0qh1tFQAHS8gMUNm2By+47wuL7Hk1VSxmzd1rJXBM1aELngem2MMBNt3vCa/7a0jz96aWrhfXljW1NR/L+XESqqgxoXRl2mF6vtqQj7F9LkhgyUNNXgeHAtZn5ev3P34eY/AFivGI7uBmyHXYOIEBHJ+L6Dd+1aNXTc70414o8NeW31G/e/1/L50TKIOCC6UFyyK75TAMy/OuOq75VkJhVm5bT1kr4RarKgt58aFNaNqSftY/UHm0/W74TBFgDbFQNGAJGvJidjbREBYP7Z0rsHyNq1I2Tau4/IsNk+B8BAihUE6rAlYgboS5pIAzAAwEAAfQEkX/gQty36Wvo59wbWdQDWX79srZlc9ssQgGxmqyv+JgBWRUUFKyJYTLAUQSkCMYOY4fP5lBuK6uvuuC3LstCrF26etuhNuXXaoyEAg7sBfHFvd/7+Rtt8qZxVqcJheIs/O4K80/UEgFxtEd/k5eL9zc4l5r42VwOQXGpEbxXoESM1q2ufCgBIAdcilHKCY7MGuaKYre69CgkP9gPRsPSEiSV3zxUK3qvD4MxwbNRKPR6wRnQQ4dOE9Jh+6NEWds15lNNx2hosAESusIm7BKxdc/75TAH2BwoIAPdowF9yfaAAyad6UU/4UBAXYH1iPNIDmeIFePnjjltWS614ZnOXFTC7Va2kqRn5kc8pCrSufEo5YLKBrQ4Ap4fxcGwNCQVNyASUSkpepdv0P4C2Y17mbxuP5wsnElnvatgrztEqpjMxY92UWyS06no59MYweb36Ohn7wnyZ/Ow+yZ0wWwBku4NAvtIWNrYIEbDj2T3vf7SlPSE/oZ8JRwZEeodTs5KDda+gpX7XRgBN8vhjjBUrDC7L97f4P4/1ARB1hXi2+98at0ugyxUSFN/oi4TPUbQGBAhDzOUPXfoK150rxs3lRvx/1lw0ref64MkAAAAASUVORK5CYII="    # 44px，标题行左侧
LOGO_B64_ICON = "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAOAklEQVR42u1be3CUVZb/nXu/fqQ76c6DAAlJIOGRhHdEMAQKEBGBoDIoyOo4rCiOs6gsu467LoMMq4XlUK4DzCiFLA4ioqJDFQ8HcRFBHBSJIG8wPMI7BEJCupPu/r57z/7RHQgsjzwVzJ6qW6GoL1/u+d3z+J1z7gc0c5GN9B4CIJobeATAACCICIIE6NL/NxMRslrfBAA9ATjRDECoVi4RwAsCWBfvSTqbk5zJXqdjN4BOP2eXIACEDh0chmEvaDV8Cj/05Be8ZNRBLpmwquqX6ckMYKIkQsQ9bpnTrLXREwnNrNsmtEw/3O+57SqpuBQtt/7N2FX6Cb74Ye2JygANDCB4iMLv1k20T/7JvF6QAICUtIT2/uUP7OWn7pimAWwD8ASApAbGAIpkJgOAnD4dggiouUAECluYqH6uITGnrmbKzAwAlf7QhYCPbC5vbBoR5FopxAKlTXB4M1yPdMxEQhNIERiaNWbMuML1AAaYOGxZWpDQAIFZgcPvUE0NQPU2qhRXVXVRSxDURWBSCVN1f2MGNhAAsy4WFVFcgQFm3YqBPpGM0sMR5WjtMAyXYSiXJJP82sYMOxmK/X5fRYlmvR/A5wA+E0R+zVxn8OsbqIJBZl8G7UGpPAcAUS9hg1XH90kAioQEa5UP4LG4lh0GZ8b0ictPicUQKkLL23xwdTiJ2BwPbKk+vHBqALYGW8PcnI/AKYk7dm4duqNwzTMFx9YdrrR8L0tBC5VmEQGBm8QFEHYBHVJW5SlRBbsrBBBFRVyDa608kYKdMzio3kjp0Ouetnn/jLy47njwjKFaRhcwH/6B9p8pg0kBOnOyAuyxsMu3F8VRZxEsSkaiqy8PSbmTn0zIplCuSJ/yzd//e9Oh4l5S0CSl2QBgNUUWCGcCQJOM+mrrjOQ84bah578c/JTYHMZhk9a1Up5j+kgEVnQc87tW/Xo/r36xO4DdB2eLPYfn0R6XA6HoGMS1aAOXywObdMDpcMLyl4FVCJXBCyg+cw6hk6fxDyktMPVZp7YSWA2Zddq2YdOpZ4WguVpzvWJCbf0WgH1jwcs9edfcrkx25zoAmH5j8hPmy253V8OGsl6/Hc/DP2Zz1HPbuVtcT769b19+Zc4c3rZzF5umxdcT0wzxV1u+5oEj8nl4jxZsrsrRZTuzrY4pUVWwoxNz05ExKQgAbCs3LujE330+gMkWvTkSfehGKS4hMy+GQPuyHvw3fuSD4+ZjoxezKy6WX33tFdZKX6akUooty2LLstg0zYv/Vkpd9tydd93Pw+9uxXOLnzJHvpTPEvhAhDcpmwYAAQDGso1LU/mrbQMYhmcbhSPA9QCQFP7F2al53fiuJWyOeG47Jwg7r/5kJTMza6XZNE1WSrHWmm8k1c/6LpRzcnI695j/K51fsFC1SO9jAugS+XuiFuZcL1ZWdcAfjyMBN6SUrhcBAQG+RlyRYNYsZQ9HTPSkjAmPq9gTx+VnC0fh1fl/xIjhIxEKhUCCYBgGhBDVZOf6EdwwoLWGO8aDmdOm4uibn1K8ztZdch41ADwGJjSFGxgQBALeypl5P9+9Yh67XWmFAIwwVbsqAIKEBAGrO458nse+wdaw9uN59OjhzMwcCoW4vqK1ZqUUm6Egd+7RnUc/vlEtGvMte92e3QAER1BoTAsAEcBACKgEXBoMcgKwXSfqa9bU253oGZ4y8l/1yVO7ZUH5KsyeMx9aa0hZf1clImitYdjsyB8+EEcKllBLT3ckx2R1ApAhyeDr6SkakAiC/qLeSC4ajDibkpH0eHXfJwHAej4ldzzdd9KrS9+fhid/8xhS2qRAaw0hGmalRAQwY+Bd+Yg6u5H60ALVOxYGgCwKUxNqXCbIBAL87EuF60wmoqWwA7AD5L+CCwkSMsQ6NtnmsUam5j3P5sZNMlD2DaZMWQBmbtDpX6rQBECEztldoRxBxFd8wz2iDQBoeyMA6g09A0G77zy8/lPQHLpWsNSs1a8I51Z26nyvM8uVhLVFf6FhD49EQlw8lFK1Cna1lTivF0aMByG3D24PA4Cdm6IWIGYw4Ot+vAIP2b/FaioTYRfg6vOXREIxU35s64xFmeNex8RzXTn28+30/rFVeP3JTWDmBpv+lRKoDMGw+2AfsRdly30MiEoifV2C3pAdsIIDCtHsCNuxcdnpkwCg7m57z2Rtuy0/WOjbRVPXTcTg+4eha+cujQqA1hrMjC+/3oIUFQCiYsSO44oAfSBCTbhReYB60RIArOTgZrRPWgX2RgCgSzyBIsVRl5M+8cut5XLZtt/hnqfysGjBImitG9X0mRlEhHl/+hMmDDO41HuBNuy9cB7ANh0p3hoKAAEwxowZI3k6q6iXpLYB512hM4h1FCFoMF0j0JxUp4+h42kLHWMS8eK0GXA47KBLXZ0GSyhkwjAMvDp7Hlqf/TvuvDdaLVjnoxNn/B9JgTLmcLOloQAwSFjLli1TNIMcAa27m8BQiney1dKEQQqAkyKlck26uOd41R64nftEolmC9Rs3QWsNrXWjnLppmrDbbfh45WdY9ebvMfffk/iHfRbNmnu+0uvgVyxVr+7U/6W9HeLhMYBfe73epTkpOYWTMnvwslH9ObQoO8TrO1tZWW4TQHLEpUU4NRMAJCd5vZVVjz7Cnz6Rric+8/RFDt8QsaxLleJfPvqY78pJ5aK3s1idyQnl5SYygGcaqRiaLoDOdkdc/Je3j5vFb4zbxpse3sI8diJXPH4ff/H7DH5mZBoLw1gzZgzkFRYlI+3xFQtzB2l+s685sl873rHn4EX6W5uCpybdtWqUyOWVlfzbqf/JD6V2YP+8nqxWdQuNHpHEAN6RsnEqQSlIAsAdXTsM4Xcmnw6tGP6C+U859/GQ9AyVFhtbCMilkW5wzFUaLFKEARiU3SqBg9/dbm38IJ0HDx7KpadLLyt5TdO86rIsi6/EyF9Vxm+9/y7f138gLxzXhvntvurEmixraJ9EBvDR+vXhcV1jTKeMCACPDskerwrGHDQfbJumAEwGkAXAQXSxOXBNEGXYJlZOnZzMrHqE+v9hEPcemstLlr7Np0pO1soCzp47xRs3/Q+//IdZnD9kAr+SOYDPjxylecnt5pqX07l9ew8DmBU5eaqL8kYt6l5hWKXC7jrEUR4veYDFASlL/7FnT9v8ggKbCjcD1TWCDVsalNIm/jczZ5f0csfHJ7X7xSPm7vigfP3PB8W7bzyLdp28SOvSDVGOaNhtNmhTwwxWwldWguLSMhwpLoW/hKGNNuhXGcP/kfCAzhv8OTaf2iFnzT5rLN9yYj9gPicFrVKqbg3RG/UEpSRSinnkqOR2K5c/0Nec9MMG2/I97l+fOVE4X2mgZtS/QeWkHQ5HRjBoLW7T+6G8DrlPY1J5lkpSRznl5DSxUxylQKcTsOJccGeUYb0vlf/m7QJPWT5XBcbyxFKgx1kWKcH/Et8d+isWBoqxdu/pIh1U81oBc0sIfs2NPxeoVu/wEaW16YfsliDxbtn511o6nbln/VV+E1gMYAuu3wzVAEQwGDz04YcYMHbse0+XfPfe5AvJg9IHtc7BwzGEO7M7AjmMULxEVNcoHDvSiuKqEhFVFoJ/94dYXrgZ753YgwO+vaXnz5d8BeB9ACukIF+xZqCeyt/IAogAzu4M++FCV+HBmblJSfeewWd7lfFasDcChyW+fvGjotS0iszCQg7hBpSzGqTIHCAawFAAIyBEb09UVKJiZdgMYs1aVwVViE1UMFvnFHAUwPcAdgDYJolKQIDWXD0N0k05K4z0/2j2iP6teP1fs3j1J7dxn08nhAZ/Ocds0a5XJYDkcL1fq8BTPfuDIIlIkAUANwBPZEUDcNS8gyCEAUGy5kxQ/lh3EAgAeb3eWAAvAfZvCfaSDqMH6jHr13Db9H4hABkkZF3rippD0Ag1rjkAvcxqZGMMQetLhRkAl5eXlwmBaczBXEZoluXrTp5v72FvZbkGoIi5Hu0EqOrpDTMTMy6uGt1lXeM51RSmXutiSGs4hWFTAI5ZHIRygEGGaKRT4ausH0VEHTZoacskADrpdCXy9+2CQ5ZGpi8/2X2FHw2ACDU0GICODgJpxRVwiOAtfyOqXi0Zry0Ad/QJBITCrS6ibilBAwC3Cu1Hl7il4Jjq9lfzsgAG2QDlYg5fRrA1GwuInDRXeU5D5e4l6VRc24sIPxMLCEd76WbI1CBI6Fv+Vqio81AQgMtjh+WN4goLErC5uLllAfJU4lBrOxWplhowA80PAC3hsTvZHe2kGvOAnz8AOqLpNzoBr53IB5XFhTk9U/MAoNrUzwsDm/2JMBATSYPUXFwgoqiVAM/51rCbVc2LCVabur+kPVJ3DkGir0IDsIibWRCEwSgHoIVxLSYobhV+UMdaIHzUnS4IjD90AB5ZzAB8QjB69brYuSESorpPRz8vAKpvP5RbyKxS2kCQ4IgfaCmNggKYEVrMrHUaADtugUZBvVzAY/Mzid3UKpaRlWpbmNG2xfdeb/RqCcyyCdva1pl37DMcUbtsNlvPm/37IaMe5TAlhPZSesIy/daUKOVMcbPOVt3fOZbWfc6hpBHOojy4Wz5hHVv8cMf9G5fmkpDbWSvZiJ/P/GQAaMUMB/D98qJD3LXAsHvLAqiM1kg+yjjiDIDiDchQIoo3rzWKD2wGYBQwK9ysytenkqu+cHAvgHEAHABVRH6mOp1Giha2aLPSf5aBmQhPjsTNDEB9L4pCEkEKXFyRQtEBIA7Tp4vrXJu9pS0AV/nmmC62sgkaoOqpYpN9sHAzAFCb9zH+X25++V8a25f4U/j8TgAAAABJRU5ErkJggg=="    # 64px，窗口 / 任务栏图标
LOGO_B64_S16 = "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABlUlEQVR42pWSsYqTQRSFvzvzR8NGUbbS1doiZZD/CbQykCYv4DaWdml2QREEIZ0PIOoD+Bea2iAR01gkkGYLt7NNIyTun9lj4cwyrivuHrhwh7nnnJl7L/yNG4CPuQFFDB+jOINzQngMfAGuRLJ573HO/VYzS7klYpE5AdwB3gE/gIaZ1SGEh8A9YFvST0kV8CZydFroKbAPWHR61e/3NR6PNZvNNJlMVJalgAfx3ucCBuwBL7z3APfLspSkI0m1pI2k9XQ6Dc6592cJADwCnne73a1Go3EwGo2OQwhhtVppvV4rhLBZLpebVqv1FUCSpf974CZQee+fAdc6nY6ic3KvJdWDwUDAk/jKIgkY8Dn24LaZ0Ww2R8PhUIvFQvP5XFVVqdfrCXjdbrcvAQ4wi8kx8BE4BHaj4NU41rtADXwDPpjZJ0l/7EAa4U4s2jlZDu/J83h2ObnIZvkdOMgKXAjBpfsQQpp7OC2Q4IDLWU8EbPgP8uck9aN8wy4iAHAduAVsc0GkRr4FpsDLfxicC1uxF+fCL7YKn/GneGFzAAAAAElFTkSuQmCC"    # 16px 纯黑实心：标题栏 / 任务栏小图标
LOGO_B64_S24 = "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAACo0lEQVR42rWVv2sUQRTHPzO7e+FymrAcIeFEOFJ7Z3GmEpskEjtJGkEtNaUWFgGb/AOpBIMcIjZpBBtBRCKHhECKWBgPEQVJEWIjKogYbn/Ms5kLk8vtJTH64DGzu/Pe9833/Vj4z+J1PCu7ngFuASeAj4AGxDnjWdWOKudMpmi7vgFawDXH4W5ASik8z9tVrXWn/a74PW72EFiyZxJrnFYqlbDZbE6maXoWCG0A33zff5kkyao9ZzopcR2nwGvgC3DdMTC5XO5yFEX3C4XCqWq1ShiGGGPY3t6m2Wyitb5tjLnn+CHrRi+AZ3afA1R/f38NiKenp2VraysWEVejubk5A7SGh4fLWXS5AE+BZbsPtNYopVar1aqISCQikqapJEkicRyLlbhcLgtw1+bEz0QBdoDA7uMgCC6JyPmFhYUUCOI4RmuN53n4vk+SJABqampKgHMWQLoBeDYvvy01FAqFSqvVejI2NmYmJia0MYYgCPYYGWMARCklXfLaVR4DTQDf9y9orWVjY8PEcSxRFO2hp03R5uZmKwxD0VrfUErtq9D2Ta4C74AYeABQq9UGga+Li4upTahxNBWReG1tLRkdHRXg1ezsbOA03j6AD8Bz4LSNwFNKobW+k8/nZX5+XlZWVmR9fV0ajYbU63WZmZlpU7NULBZPWscqa2Qs29FwxYmiDX4TeAv8BH4B34H3wCNg3OlmldW5CpgEPtsmGXAMlFIK3/cZGhoayefzpVKpVBQR5XkelnN9UILbt7hoq2igIyKvh13Wt32zSNv67xZJ6rx3J2faK+pOAGNVZYBIx8phx3OnE3XYhvkbALcajg2U9T8Q+w+Qo9Bx1BsM2oQP/muAHaAP+AT8AOoHlGlP6cZvHzBu+2AEaNjBp45L13+RP0jwD/rhRaj4AAAAAElFTkSuQmCC"    # 24px 纯黑实心
LOGO_B64_S32 = "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAADc0lEQVR42s2XP2wjRRTGfzO7sYljEmKIIJBQoFAikKJzQ8edjFKgq5LGUtJR0eCClsodIjUUICSKkyhoCDoojMLFSDRIJJCLkBBCKNERBS4OBseZP49m9uRYXmfvSMI9aWTtzO68b7733jfPMNwiHgKbAB6/bKcKyAPvA3cBA8yENZ3yfgTEA4a+X+fJB08DArSAOlAIjtQAxzxoKFXKnACPAfvA18C1Ie9RKpXGvfcvdTqd50VkHBgBurlcbs851+x0OnvhYD4r/YQQHALfDqAyeacYRdE7wG4AM2gcAm+mhW8YAwrYCyy82DevgHGt9Rfe+/L09DSLi4u+XC77yclJlFJ0Oh22trZYXV2NW60WURS95pz7LITDZc2HX4CfB+WI1voTQBYWFrr7+/teUmx9fd3Ecey11rdDaFTKwQcysx3oTSwGdD6fryilZG5uzrTbbREROTk5EWOMWGvvjePjYxERWVlZcYBMTExczaovCYDvgN97YqcBoii6Bfi1tTWbOB9k1lpxzkmj0TCAj+P47Z6DZCrFb4A/A3WE078OyPz8vBcRcc6lsX9vbXd31+TzeQE+UEqdAnCWqJjwmwB4xVr7HuBrtZoC8D69skQE7z1HR0dYa0Updfd+Relz4G9gHKBYLF4HXK1Ws957McYMPX2yXq1WDSCFQqEyLAeS7HwEuA68C/wDdIFHAWZmZuYAW61WvYj4brd7KumMMWKMORWWer3eBURrfTPsnyrNSVzqPSLyfRARDURKKbTWX42MjMjGxkZX0s1vb2/bpaUlG5z/ADw5CIDq02sH3ASuAk8Bf/St+ziOr1hrbxUKhdzy8rKvVCp+amoKYwwHBwdqZ2dHN5tN1Wg0MMYQRdEN59wbYa+hcpww8GEA8hZQDvOqL2lfBppD5PcOcGNsbOzagMpKleIYsEAV+DjM3QGeAzo9UqwBr5SiVCpdabfbLzjnckopG8dxa3R09NfZ2dmfNjc3D0UkcZwAy3QRxcCrwI/AX6Eh6QerM17BD9RRJR99GhgpDrm4BjUhURat5wxJ7EU/bDPHfzQ9ZGOf9ea6CABkTZqLBMD/zQAPCwP6Itk4qzGQcBmRtaM9TwZscPpMeH4idMqXBiAftOB26A1/C1d0ppbqPELwUegDBHg2NKdfXmaJZvkPceEVovvCdO5l+y8ziPwYKz2ETAAAAABJRU5ErkJggg=="    # 32px 纯黑实心：Alt+Tab 列表
LOGO_B64_ICONS = (LOGO_B64_S16, LOGO_B64_S24, LOGO_B64_S32, LOGO_B64_ICON)    # 交给 iconphoto 自己挑

def main():
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        msg = traceback.format_exc()
        try:
            r = tk.Tk(); r.withdraw()
            messagebox.showerror("启动失败", msg)
        except Exception:
            pass
