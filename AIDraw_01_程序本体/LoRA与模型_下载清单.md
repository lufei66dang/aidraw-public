# 底模与 LoRA 下载清单

> **必下的只有一个：第 1 节的底模。** 其余全是可选增强——一条都不下，程序照样出图。
>
> 适用对象：拿到本包、需要在本机跑通出图的新用户。
> 对应数据文件：`data\style_loras.json`（出厂登记 **13 条**风格 / 画质 LoRA）、`data\character_loras.json`（**4 条**角色 LoRA）、
> `data\preset_groups.json`（预设组的 LoRA 叠加清单）。
> 校验日期：2026-12-27，验证机器：Windows 10 + `D:\ComfyUI`（RTX 4060 Ti 8G）。

## 先搞懂「档案」和「权重」是两件事

包里带的 `data\*.json` 只是**名单**：登记了文件名、触发词、推荐权重、训练底模。
**包内不含任何 `.safetensors` 权重文件**（软件与模型分开，也是版权上的划清）。

| 情况 | 程序表现 |
| --- | --- |
| 名单里有、`models\loras` 里也有同名文件 | 风格下拉里出现，选中自动带触发词 + 推荐权重 |
| 名单里有、文件不在 | **风格下拉直接不显示**（不报错、不影响出图）；**角色下拉会显示**，选中后点生成会弹「以下 LoRA 文件不存在…」并停下 |
| 名单里没有、但目录里有文件 | 第 4 页「导入LoRA」的下拉会列出它（列的是你自己 `models\loras` 里的真实文件名），拖进窗口即可登记 |

所以下面第 3 节那 11 条风格、第 4 节那 4 个角色，**你不下也能正常用**；下了就自动生效，不用改代码、不用重新打包。

## 0. 先看清本机网络条件（重要）

本次清单是在这台机器上实测出来的，链接可达性分三种标注：

| 标注 | 含义 |
| --- | --- |
| ✅ 已验证 | 本机 `curl --noproxy '*'` 实测返回 200 / 302，且文件体积、sha256 与本地文件逐字节一致 |
| ⚠️ 同源未直连 | 镜像站已验证，原始站点（huggingface.co / civitai.com）本机直连超时，未能亲自打开 |
| ❌ 未验证 | 本机无法访问，仅作为出处记录，不做可达性承诺 |

本机实测：`huggingface.co`、`civitai.com`、`www.illustrious-xl.ai` 直连全部超时（http=000）；
`hf-mirror.com`、`api.github.com` 可达。所以第 1、2 节**优先给 hf-mirror 直链**，走镜像即可，不必翻墙。

## 1. 底模（必需）：Illustrious-XL v2.0

| 项 | 内容 |
| --- | --- |
| 模型名 | Illustrious XL v2.0（STABLE 版，OnomaAI 官方） |
| 文件名 | `Illustrious-XL-v2.0.safetensors` |
| 体积 | 6,938,040,674 字节 = 6.46 GiB |
| SHA256 | `c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331` |
| 许可证 | CreativeML OpenRAIL-M（HF 仓库元数据 `license: creativeml-openrail-m`） |
| 存放目录 | `D:\ComfyUI\models\checkpoints\`（ComfyUI 默认路径，路径不同就改成你自己的） |

来源与验证状态：

1. ✅ **hf-mirror 直链（推荐，已验证可下载）**
   `https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors`
   实测：HTTP 302 → `cas-bridge.xethub.hf.co`（HF 官方 CDN），文件树 API 返回 size = 6,938,040,674。
2. ✅ **仓库元数据（已验证）** `https://hf-mirror.com/api/models/OnomaAIResearch/Illustrious-XL-v2.0`
   返回 200：仓库 ID `OnomaAIResearch/Illustrious-XL-v2.0`、286 likes、创建于 2025-04-18、
   文件树里 `Illustrious-XL-v2.0.safetensors` 的 LFS oid(sha256) = `c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331`。
   **和本地那个底模算出来的 sha256 一字不差** → 本地底模就是这个官方仓库的原件。
3. ⚠️ 同源原始地址（本机未直连）`https://huggingface.co/OnomaAIResearch/Illustrious-XL-v2.0`
4. ❌ 官方说明页（本机未直连）`https://www.illustrious-xl.ai/updates` —— README 里指向它，实测超时。
5. ❌ Civitai 生态页（本机未直连）`https://civitai.com/ecosystems/illustrious`

下载命令（PowerShell / cmd 用 curl.exe，Git Bash 用 curl）：

```bash
curl --noproxy '*' -L --retry 3 -o "D:/ComfyUI/models/checkpoints/Illustrious-XL-v2.0.safetensors" \
  "https://hf-mirror.com/OnomaAIResearch/Illustrious-XL-v2.0/resolve/main/Illustrious-XL-v2.0.safetensors"

# 校验（Git Bash）
sha256sum "D:/ComfyUI/models/checkpoints/Illustrious-XL-v2.0.safetensors"
# 期望：c2a1a3eaa13d4c107dc7e00c3fe830cab427aa026362740ea094745b3422a331
```

## 2. 有实测下载源的 2 条风格 LoRA（可选，但最推荐先下这两条）

这两条是清单里**唯一逐字节验证过来源**的 LoRA，也是「挂 LoRA 前后差别」最好演的一对：一个管画质、一个管光影。

### 2.1 画质向：`[BSS] Detail Enhancer v3`

| 项 | 内容 |
| --- | --- |
| 档案里的文件名 | `Quality_BSS_DetailEnhancer_v3_Illustrious.safetensors`（**下载后要改成这个名字**，见下方注意） |
| 上游文件名 | `8.BSS_Detail_Enhancer_v3Best.safetensors` |
| 体积 | 17,430,004 字节 = 16.6 MiB（很小，现场补下载也来得及） |
| SHA256 | `55bbaae26de484170528fc5efd292f464e5f98aeac5867ca8cd3fe3049d277a6` |
| 触发词 | 无（勾上就生效） |
| 推荐权重 | **0.7**（作者文档：v3 最佳区间 0.5–1.0；页面另写「推荐 1.0–3.0+」偏激进，这里保守取 0.7 以免过锐） |
| 作用 | 增强细节纹理、线条清晰度、眼睛刻画；不改变画风、不带语义 |
| 基座 | Illustrious / SDXL 系（HF 元数据 `base_model: OnomaAIResearch/Illustrious-xl-early-release-v0`） |
| 许可证 | CDLA-Permissive-2.0（镜像仓库标注） |

1. ✅ **已验证可下载 + 哈希完全一致**
   `https://hf-mirror.com/LyliaEngine/8.BSS_Detail_Enhancer_v3Best/resolve/main/8.BSS_Detail_Enhancer_v3Best.safetensors`
   实测：HTTP 302，`X-Linked-Size: 17430004`；仓库文件树 LFS oid = `55bbaae26de4…49d277a6` = 本地文件 sha256。
2. ✅ 备用同源镜像（**同一个 sha256，可互换**）
   `https://hf-mirror.com/Muapi/bss-detail-enhancer-slider-xl-il-pn/resolve/main/bss-detail-enhancer-slider-xl-il-pn.safetensors`
   实测：HTTP 302，`X-Linked-Size: 17430004`；LFS oid 与第 1 条、本地文件三者一致。
3. ❌ 原作者 Civitai 页（**未验证**，本机 civitai.com 超时；链接取自上面 HF 镜像 README 的 `## Source` 段）
   `https://civitai.com/models/1850267/bss-detail-enhancer-slider-xlilpn`，作者页 `https://civitai.com/user/llikswonskcalb`

⚠️ **改名注意**：档案里写的是 `Quality_BSS_DetailEnhancer_v3_Illustrious.safetensors`。
用 `-o` 直接落成这个名字最省事（下面的命令就是这么写的）；否则就要重命名，
或者把 `data\style_loras.json` 里的 `file` 改成上游文件名（02 演示包里 `data\preset_groups.json` 的叠加清单也引用了它，**两处都要改**）。

### 2.2 光影向：`S1 Dramatic Lighting (Illustrious V2)`

| 项 | 内容 |
| --- | --- |
| 档案里的文件名 | `S1 Dramatic Lighting Illustrious_V2.safetensors`（**文件名里有空格**，命令行记得加引号） |
| 体积 | 228,465,844 字节 = 217.9 MiB |
| SHA256 | `492896be0a480ac1a1f937a7ed6841e9e010bf8d317b142b48a33d83a031249c` |
| 触发词 | `s1_dram`（选中该 LoRA 时程序自动加进正向词） |
| 推荐权重 | **0.6**（作者文档建议 1.0；这里从 0.6 起步，光比不够再加，避免过火） |
| 可选附加词 | 正向可加 `dappled light`（斑驳光），负向可加 `3d` |
| 作用 | 强对比戏剧化打光、轮廓光 |
| 基座 | Illustrious（HF 元数据 `base_model: OnomaAIResearch/Illustrious-xl-early-release-v0`） |
| 许可证 | CDLA-Permissive-2.0（镜像仓库标注） |

1. ✅ **已验证可下载 + 哈希完全一致**
   `https://hf-mirror.com/LyliaEngine/S1_Dramatic_Lighting_Illustrious_V2/resolve/main/S1%20Dramatic%20Lighting%20Illustrious_V2.safetensors`
   实测：HTTP 302，`Accept-Ranges: bytes`，`X-Linked-Size: 228465844`；文件树 oid = `492896be0a48…a031249c` = 本地文件 sha256。
2. ❌ 原作者 Civitai 页（**未验证**；链接取自镜像仓库 README 的 `## Source` 段，作者 `DrPeeHands`）
   `https://civitai.com/models/661736/s1-dramatic-lighting?modelVersionId=2209882`

### 2.3 这两条一起下的命令

```bash
mkdir -p "D:/ComfyUI/models/loras"

curl --noproxy '*' -L --retry 3 -o \
  "D:/ComfyUI/models/loras/Quality_BSS_DetailEnhancer_v3_Illustrious.safetensors" \
  "https://hf-mirror.com/LyliaEngine/8.BSS_Detail_Enhancer_v3Best/resolve/main/8.BSS_Detail_Enhancer_v3Best.safetensors"

curl --noproxy '*' -L --retry 3 -o \
  "D:/ComfyUI/models/loras/S1 Dramatic Lighting Illustrious_V2.safetensors" \
  "https://hf-mirror.com/LyliaEngine/S1_Dramatic_Lighting_Illustrious_V2/resolve/main/S1%20Dramatic%20Lighting%20Illustrious_V2.safetensors"

cd "D:/ComfyUI/models/loras" && sha256sum \
  "Quality_BSS_DetailEnhancer_v3_Illustrious.safetensors" \
  "S1 Dramatic Lighting Illustrious_V2.safetensors"
# 期望：
# 55bbaae26de484170528fc5efd292f464e5f98aeac5867ca8cd3fe3049d277a6 *Quality_BSS...
# 492896be0a480ac1a1f937a7ed6841e9e010bf8d317b142b48a33d83a031249c *S1 Dramatic...
```

## 3. 另外 11 条风格 / 画质档案（**只给清单，不给链接**）

这些是出厂登记好的可选风格。**我不在这里写下载链接**：它们大多只在 Civitai 上按版本号分发，
而本机直连 civitai.com 超时，我没法逐个打开核对——**写一个没核过的链接，比不写更容易害你下错东西**。
要下就用「文件名」去 Civitai 搜（下完把文件重命名成表里的名字，或改档案里的 `file` 对齐）。

| 文件名（要和档案里一字不差） | 界面显示名 | 本机实测体积 | 训练用的底模 | 触发词 | 推荐权重 | 档案备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `anime_screencap-IllustriousV2.safetensors` | 日系动画截图风 | 52.7 MB | Illustrious-XL v2.0（文件名 `illustriousXL20_v20.safetensors`） | `anime screencap, anime coloring` | 0.7 | 底模就是 Illustrious-XL v2.0，最对版的一个；像动画截帧的平涂感。 |
| `AddMicroDetails_Illustrious_v6.safetensors` | 微细节增强 | 217.9 MB | Illustrious-XL v2.0（文件名 `illustriousXL20_v20.safetensors`） | `addmicrodetails` | 0.6 | 只加细节不换画风，和任何风格 LoRA 都能叠。底模 Illustrious-XL v2.0。 |
| `Quality_AestheticMasterpiece_v1_Illustrious.safetensors` | 审美杰作画质 | 217.9 MB | Illustrious-XL v0.1（文件名 `illustriousXL_v01.safetensors`） | `very aesthetic` | 0.5 | 画质补丁。别和下面的「平滑细节强化」同时开满，权重各留一半更稳。 |
| `Quality_SmoothDetailerBooster_v1_Illustrious.safetensors` | 平滑细节强化 | 188.0 MB | SDXL 1.0 底模（非 Illustrious）（文件名 `sdxl_base_v1-0`） | `无` | 0.4 | SDXL 系训的通用增强，权重压到 0.4 左右，开高容易油腻。 |
| `Smooth_Lighting_Enhancer.safetensors` | 柔和打光增强 | 188.0 MB | SDXL 1.0 底模（非 Illustrious）（文件名 `sdxl_base_v1-0`） | `无` | 0.45 | 补光用，让皮肤与背景过渡更柔；和「戏剧光影」二选一。 |
| `ck-nc-cyberpunk-IL-000011_2771204.safetensors` | 赛博朋克场景风 | 217.9 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `cknc` | 0.65 | 霓虹、机械、都市夜景向。配预设「都会·夜景霓虹」「幻想·赛博朋克」。 |
| `retro_scifi_artstyle_illustriousXL-000021.safetensors` | 复古科幻插画风 | 217.9 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `retro_artstyle` | 0.6 | 80 年代科幻海报质感，线条硬、色块大。 |
| `748cmSDXL.safetensors` | 748 平面插画风 | 243.2 MB | noobAI-XL（与 Illustrious 同族不同源）（文件名 `noobaiXLNAIXL_epsilonPred075.safetensors`） | `748cmstyle` | 0.55 | 画风很强，但底模是 noobAI XL 系（和 Illustrious 同族不同源），建议 0.5~0.7，开满会糊。 |
| `USNR_STYLE_ILL_V1_lokr3-000024.safetensors` | 厚涂USNR风 | 873.7 MB | Illustrious-XL v1.0（文件名 `illustriousXL10_v10.safetensors`） | `usnr` | 0.6 | 半厚涂插画。文件 874 MB 偏大，下不动可以直接删掉这条登记，不影响其它功能。 |
| `EVA_v2_illustriousXL.safetensors` | 彩色线稿草图风 | 14.0 MB | Illustrious-XL v0.1（文件名 `illustriousXL_v01.safetensors`） | `color trace` | 0.6 | 想要「草稿 / 色线稿」效果用这个，14 MB 很小。 |
| `illustriousXLv01_stabilizer_v1.198.safetensors` | 画面稳定器 | 43.3 MB | SDXL 系（元数据只写了 sdxl_ 前缀）（文件名 `sdxl_`） | `无` | 0.3 | 救崩坏画面用（手指、肢体结构乱）：权重别超 0.5，也无需触发词。 |

**模型自带元数据里写到的出处线索**（照抄文件头，**我没有验证过这些链接能否打开**，本机直连 civitai.com 超时）：

- `AddMicroDetails_Illustrious_v6.safetensors` → Available on Civitai - https://civitai.com/user/UnholyDesiresStudio


## 4. 4 条角色档案（同样只给清单，不给链接）

角色 LoRA 是**第三方 IP 的训练产物**，本包只登记名单、不含权重；能不能下、许可条款如何，由下载者自己核对。

| 文件名（要和档案里一字不差） | 界面显示名 | 本机实测体积 | 训练用的底模 | 触发词 | 推荐权重 | 档案备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `Furina_GenshinImpact_Illustrious.safetensors` | 原神 · 芙宁娜 | 217.9 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `furina_(genshin_impact)` | 0.8 | 底模对得上（训练用的就是 Illustrious-XL v2）。触发词带括号要原样写，蓝发短发、礼帽造型最稳。 |
| `Ganyu_GenshinImpact_Illustrious.safetensors` | 原神 · 甘雨 | 217.9 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `ganyu_(genshin_impact)` | 0.8 | 同一底模。角与侧发是识别点，配合「镜头·七分身」出全身更好看。 |
| `Kafka_HonkaiStarRail_Illustrious.safetensors` | 崩坏：星穹铁道 · 卡芙卡 | 217.9 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `kafka_honkai` | 0.75 | 这个 LoRA 训练用的是 kafka_honkai（不是 booru 的 kafka (honkai: star rail)），别写错。紫色长发 + 墨镜。 |
| `Hatsune_Miku_MagicalCure_IllustriousXL.safetensors` | VOCALOID · 初音未来 | 73.6 MB | Illustrious-XL v2.0（文件名 `889818.safetensors`） | `hatsune miku` | 0.75 | 自带一套「魔法护士」服装，想要那套加 hmmcls；只写 hatsune miku 就是普通双马尾。 |

⚠️ 角色档案的 `base` 全部是 Illustrious-XL v2.0，和第 1 节的底模对得上；换成别的底模这些档案大概率不生效。

## 5. 下完之后怎么核对名字对不对

文件名必须和档案里**一字不差**（含空格、含大小写）。一条命令列出缺哪些：

```bash
cd "D:/ComfyUI/models/loras"
for f in "anime_screencap-IllustriousV2.safetensors" "AddMicroDetails_Illustrious_v6.safetensors" "Quality_AestheticMasterpiece_v1_Illustrious.safetensors" "Quality_BSS_DetailEnhancer_v3_Illustrious.safetensors" "Quality_SmoothDetailerBooster_v1_Illustrious.safetensors" "Smooth_Lighting_Enhancer.safetensors" "S1 Dramatic Lighting Illustrious_V2.safetensors" "ck-nc-cyberpunk-IL-000011_2771204.safetensors" "retro_scifi_artstyle_illustriousXL-000021.safetensors" "748cmSDXL.safetensors" "USNR_STYLE_ILL_V1_lokr3-000024.safetensors" "EVA_v2_illustriousXL.safetensors" "illustriousXLv01_stabilizer_v1.198.safetensors" "Furina_GenshinImpact_Illustrious.safetensors" "Ganyu_GenshinImpact_Illustrious.safetensors" "Kafka_HonkaiStarRail_Illustrious.safetensors" "Hatsune_Miku_MagicalCure_IllustriousXL.safetensors"; do [ -f "$f" ] && echo "有  $f" || echo "缺  $f"; done
```

缺的那些不会碍事：风格下拉只列有的，角色下拉列全部但选中会提示缺失。

## 6. 装完之后怎么确认（首运顺序）

1. 启动 ComfyUI（默认 `http://127.0.0.1:8188`），浏览器打开 → `Models` 里能看到 `Illustrious-XL-v2.0`。
2. 双击 `AIDraw.exe`，看首屏那行灰字：`本地 ComfyUI：<你的目录> · 图片只存在你自己电脑 · 版本 v1.1.1` = 接线成功。
3. 第 1 页 `预设组` 选「标准美」，底模选 `Illustrious-XL-v2.0.safetensors`，尺寸 768×1024，点 `生成`。
   **一个 LoRA 都不挂也能出图**；挂了第 2 节那两条，画面细节和光比会更立得住。
4. 本机实测：RTX 4060 Ti 8G，768×1024 / steps 28 / cfg 6 / euler_ancestral，挂 2 个 LoRA **18.1 秒一张**。
5. 出图落在程序目录的 `出图\`，文件名 `图_<种子>.png`。

## 7. 明确**不需要**下载的东西

- **不需要第二个底模**。整套出厂数据是按 Illustrious-XL v2.0 调的，多装底模只会让「同一份预设出不同效果」这种售后问题变难查。
- **不需要 ControlNet / IPAdapter / 放大模型**：本程序只走「底模 + LoRA + 提示词」这条最简链路，界面里也没有它们的入口。
- **不要装文件名不适合公开场合的 LoRA**：未登记的 LoRA 文件名会原样出现在「导入LoRA」下拉里，录视频时镜头扫过就是事故。装之前先想一遍这个名字能不能出现在屏幕上。
