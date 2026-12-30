# WenKai VF / GB · 文楷可变字体

[![许可协议](https://img.shields.io/badge/license-SIL%20OFL%201.1-blue.svg)](licenses/OFL-WenKai.txt)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](.python-version)
[![uv](https://img.shields.io/badge/managed%20by-uv-DE5FE9)](pyproject.toml)
[![fontc](https://img.shields.io/badge/compiler-fontc%202.0.1-00A98F)](https://github.com/googlefonts/fontc)

An open-source variable-font derivative based on LXGW WenKai / LXGW WenKai GB
(which are derived from Fontworks' Klee One).  
一款基于[霞鹜文楷](https://github.com/lxgw/LxgwWenKai)与[霞鹜文楷 GB](https://github.com/lxgw/LxgwWenkaiGB)衍生制作的单轴可变字体，使用
SIL Open Font License 1.1 授权。

> [!NOTE]
> 本仓库是独立维护的衍生物，**不是 lxgw 官方发布**；仓库地址为
> <https://github.com/Malone-Dev-X/WenKaiVF>，字形与字集来源只跟随 lxgw 官方
> [`LxgwWenKai-shared`](https://github.com/lxgw/LxgwWenKai-Shared)
> 子模块更新。为遵守 OFL 保留名称条款，输出字体使用新名称
> `WenKai VF`、`WenKai Mono VF`、`WenKai GB VF`、`WenKai Mono GB VF`，同时在字体内部保留原始版权与许可归属。「霞鹜文楷」「霞鹜文楷
> GB」等上游名称仅用于说明来源，不作为本仓库字体名称或品牌使用。

> [!CAUTION]
>
> - 根据
>   [SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/)
>   第 1 条，**禁止单独出售字体文件**（TTF/OTF
>   等）；如遇到单独售卖本字体或其来源字体的店铺，请不要购买。
> - 将多款 OFL
>   字体打包成合集分发属于聚合分发，但购买前请知悉：款项不会流向原作者，也无法获得官方更新或支持。
> - 本字体不是官方版，不提供官方维护渠道、加字服务、Magisk
>   模块或主题商店授权证明；如所在单位法务不认可 OFL
>   1.1，请改用其他可开具授权证明的字体。
> - 本仓库遵循上游的授权与保留名称规则；关于上游字体的正式声明与许可说明，请以
>   [lxgw/LxgwWenKai](https://github.com/lxgw/LxgwWenKai) 与
>   [lxgw/LxgwWenkaiGB](https://github.com/lxgw/LxgwWenkaiGB) 的 README 及 OFL
>   文本为准。

## 项目简介

霞鹜文楷基于 Fontworks（今 Monotype KK）开源的
[Klee One](https://github.com/fontworks-fonts/Klee) 补全中文字符，霞鹜文楷 GB
则进一步按中国大陆 G 源字形规范调整字形与笔形。本仓库在固定版本的官方
`LxgwWenKai-shared` Regular 400
源数据之上，使用**单一 Regular 400 基础拓扑**重建可变字体：

- 以 Regular 400 为唯一拓扑来源，不替换原字形、不引入外部字形来源；
- Thin 100 与 Black 900 由同一基础轮廓通过带 miter
  限幅的法线笔重变形确定性派生，逐字形施加薄细/字腔安全限幅；Black
  在 `min(30, 8 + 108 / 轮廓数)`、字腔 ≥ 基础面积 20% 的安全偏移上再叠加
  外轮廓碰撞回退（参考 LxgwZhenKai，最多 8 轮、单轮廓缩放不低于 0.70），
  减少密集字形笔画粘连并保持同字重笔画粗细一致；
- Medium 500 逐字偏移以固定上游 Medium 墨迹面积比为软目标求解（上游优先
  `collection > fulldiff`，Mono 为
  `monolgc > collection > fulldiff`），经碰撞回退与闭环内白校准，并受
  `0.9 × (0.6 × Black)` 上限约束；
- 由 4 母版（Thin 100 / Regular 400 / Medium 500 / Black 900）经稀疏 `gvar`
  重编码与 `fontc`（默认）或 `fontmake`（可选回退）生成
  `glyf + gvar` TrueType 可变字体；Bold 700 由 `0.6 × Black` 隐式派生；
- 同时提供 WenKai、WenKai Mono、WenKai GB、WenKai Mono GB 四个家族，均支持
  `wght` **100–900**、默认 **400** 以及九个命名实例。

## 字体家族

| 输出文件 | 字体名称 | 字形数 | Unicode 映射 | 基础来源 |
| --- | --- | ---: | ---: | --- |
| `fonts/VF/WenKaiVF[wght].ttf` | WenKai VF | 47,368 | 46,948 | `lite` + `fulldiff` |
| `fonts/VF/WenKaiMonoVF[wght].ttf` | WenKai Mono VF | 47,481 | 46,968 | `lite` + `fulldiff` + `monolgc` |
| `fonts/VF/WenKaiGBVF[wght].ttf` | WenKai GB VF | 47,310 | 46,948 | `gblite` + `fulldiff` |
| `fonts/VF/WenKaiMonoGBVF[wght].ttf` | WenKai Mono GB VF | 47,423 | 46,968 | `gblite` + `fulldiff` + `monolgc` |

四个字体共享相同的九个命名实例：

`Thin 100` · `ExtraLight 200` · `Light 300` · `Regular 400` · `Medium 500` ·
`SemiBold 600` · `Bold 700` · `ExtraBold 800` · `Black 900`

生成字体位于被 `.gitignore` 忽略的 `fonts/VF/`；构建报告与 provenance 位于
`sources/build-vf/reports/` 与 `sources/build-vf/simple/`。

## 字汇

- 完整支持 CJK 统一汉字基本区 `U+4E00–9FFF` 全部 **20,992** 个汉字，以及扩展 A
  区 `U+3400–4DBF` 全部 **6,592** 个汉字。
- 覆盖 GBK 汉字 20,902 个、Big5 汉字 12,935 个；另有上游提供的少量扩展 B–G
  区汉字、谚文音节、日文假名、符号、制表符、Powerline 符号等。
- 普通版与 GB 版统一映射 46,948 个码位；Mono 版额外包含 `monolgc` 的 20 个
  Powerline 码位（`U+E0A0–U+E0BF`），映射 46,968 个码位。
- 支持 Unicode 变体序列（UVS）：`cmap` format 14 包含 `FE00` / `FE01`
  两个变体选择子、共 41 个映射（12 default + 29
  non-default），用于标点宽度/位置及笔画形态变体。
- **字集策略**：只跟随 lxgw 官方 `sources/shared`
  更新，不引入外部字形来源，也不将 Mono 专有字形并入普通/GB 家族；Ext B–G
  极生僻字范围保持与上游一致。

## 特性支持

- **可变轴**：`wght` 100–900，默认 400；`fvar`、`gvar`、`HVAR`、`VVAR`、`STAT`
  齐全；`STAT` 含 9 条 weight `AxisValue`（Format 1，名称复用九个命名实例，
  Regular 400 标记 elidable）；后处理在已有 `AxisValue` 记录时拒绝追加，并在报告
  `stat_postprocess` 记录 `seconds` 耗时。
- **OpenType 布局**：
  - GSUB：`afrc`、`calt`、`ccmp`、`cpct`、`dlig`、`frac`、`fwid`、`salt`、`subs`、`sups`、`vert`（Mono
    家族含 `hwid`，普通/GB 含 `dlig`）
  - GPOS：普通/GB 含 `chws`、`halt`、`vchw`、`vert`、`vhal`；Mono 家族含
    `halt`、`vert`、`vhal`
  - 脚本：`DFLT`、`bopo`、`grek`、`hani`、`kana`、`latn`
- **横竖排度量**：`hmtx`、`vhea`、`vmtx`、`OS/2`、`hhea`、`gasp`；竖排 `vert` /
  `vhal` / `vchw` 特性保留。
- **元数据与归属**：九个实例名称、轴名称、`STAT`（含 9 条 weight
  `AxisValue`）、Mono `meta`（`dlng`/`slng`）、版权/许可/设计者/制造商字段、OFL
  保留名称安全。
- **发布前自动校验**：字形覆盖与结构、`cmap` format 4/12/14、UVS、GSUB/GPOS
  脚本与特性结构（含拒绝意外特性/脚本）、横竖排度量、`STAT`（9 条 weight
  `AxisValue` 坐标/名称/标志，仅 Regular 400 为 `0x0002`、其余必须为 0）、
  `meta`、九实例化、100/400/900 全字形几何；全部通过后才原子替换输出。

完整设计、校验范围与实测数据见
[`documentation/variable-font-simple-rebuild.md`](documentation/variable-font-simple-rebuild.md)。

## 字体预览与测试页

本仓库提供无需构建工具的交互展示页
[`documentation/variable-font-demo.html`](documentation/variable-font-demo.html)，并排展示四个家族、九个命名实例、字重/字号/测试文字控件和四套九字重采样格，页面内自测
12 项全通过。

```bash
# 在仓库根目录启动本地静态服务
python -m http.server 8080 --bind 127.0.0.1
# 打开 http://127.0.0.1:8080/documentation/variable-font-demo.html
```

## 获取字体

### ⅰ. 直接使用

四个正式 TTF 作为 GitHub Release 附件发布：

<https://github.com/Malone-Dev-X/WenKaiVF/releases/latest>

GitHub Release 平台会将本地文件名中的 `[wght]` 规范化为 `.wght`，附件名为：

```text
WenKaiVF.wght.ttf
WenKaiMonoVF.wght.ttf
WenKaiGBVF.wght.ttf
WenKaiMonoGBVF.wght.ttf
```

将对应 TTF 安装到系统字体目录即可。输出文件不纳入 Git 跟踪，本地构建时生成于
`fonts/VF/`，许可文本同步位于
`fonts/VF/licenses/`；分发时请随附全部许可文件并遵守 OFL 1.1 及保留名称条款。

### ⅱ. 从源代码生成

```bash
git clone --recurse-submodules https://github.com/Malone-Dev-X/WenKaiVF.git
cd WenKaiVF
uv sync
uv run python sources/build_simple_variable.py --clean-work
```

默认 4 母版曲线构建需要 v0.1.0 基线字体用于 500 内白校准：放在
`sources/build-vf/curves/<family>-v0.1.0.ttf`，若 `fonts/VF/` 已有旧输出会自动
复制（全新环境需准备 v0.1.0 发布资产，缺失时构建显式报错）。

依赖管理与 Python 3.12 由 `pyproject.toml`、`.python-version`、`uv.lock` 管理。

可用
`--family wenkai|wenkai-mono|wenkai-gb|wenkai-mono-gb`（可重复）只构建指定家族。默认编译器为
Rust `fontc 2.0.1`；如需回退 fontmake：

```bash
uv sync --extra fontmake
uv run python sources/build_simple_variable.py --compiler fontmake --clean-work
```

其他选项：

- `--clean-work`：成功构建并写入报告/provenance 后，删除该家族
  base/Thin/Black/Medium UFO、曲线缓存、校验子集与 designspace，保留最终 TTF
  与证据。
- `--clean-only`：不重新构建，清理指定家族已有中间产物。
- `--legacy-glyphs`：使用 v0.1.0 的 3 母版 Thin/Regular/Black 旧字形路径
  （默认使用 4 母版曲线路径，需要 `sources/build-vf/curves/<family>-v0.1.0.ttf`
  基线字体用于校准）。
- `--jobs N`：设置并行 worker 上限（Thin/Black 母版生成并行时固定 2
  进程，九字重校验 worker 不超过 `N`），`N` 必须为 `>= 1` 的正整数；默认自动
  并行（仅多核且字形数达到阈值时启用，`--jobs 1` 强制串行，`N >= 2`
  显式请求并行）。
- 中间产物包含大量 UFO/缓存文件，建议使用 `--clean-work` 或在构建后执行
  `--clean-only` 清理。

构建分阶段耗时记录在机器报告 `timings` 中（`validate_parts`
为校验各 worker 耗时累计，并行校验时可能大于 `validate` 墙钟耗时；校验失败时
报告仍记录 `validate`/`validation_seconds` 与已累计的 `validate_parts`）。

回归测试：

```bash
uv run python -m unittest discover -s tests -v
```

## 固定输入与更新策略

- `sources/shared` 为 Git submodule，固定到
  `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`（2026-12-24 最新
  `LxgwWenKai-shared`）。
- `sources/fontinfo/` 与 `licenses/` 保存固定提交的 fontinfo 和 OFL 文本；来源
  URL、提交与文件 SHA-256 记录在
  `sources/upstream-inputs.json`，构建前会校验哈希及子模块提交。
- 更新字集或字形时，只更新 `sources/shared` 到新的 lxgw 官方提交，并同步固定
  fontinfo/许可元数据，随后重新全量构建、A/B 校验与独立审计。
- 本仓库为独立维护的 Git 仓库：<https://github.com/Malone-Dev-X/WenKaiVF>。

### 上游更新监控

- `.github/workflows/upstream-watch.yml` 每日 UTC 02:17（北京时间
  10:17）自动运行，并支持 `workflow_dispatch` 手动触发；仅需 `contents: read` 与
  `issues: write` 权限。
- `sources/check_upstream_updates.py` 读取 `sources/upstream-inputs.json` 与
  `sources/shared` gitlink，通过 GitHub API 对比上游
  HEAD；只监控构建消费的路径：`shared` 的
  `lite/`、`gblite/`、`fulldiff/`、`monolgc/`、`OFL.txt`，以及 WenKai / GB 的
  `sources/fontinfo/`、`OFL.txt`，忽略 README、documentation 等非输入变更。
- 发现相关更新时自动创建或更新唯一的 `upstream-update`
  Issue，列出固定/最新提交、变更文件与 compare 链接，并写入 Actions Job
  Summary；固定点追平上游输入后自动关闭 Issue。
- 监控只负责提醒，不自动修改固定点、不自动构建或发布。本地可预演：

```bash
uv run python sources/check_upstream_updates.py --dry-run
```

## 注意事项

1. 本字体通过单一 Regular 400 基础派生全部字重，Thin/Medium/Black
   是算法变形结果，不追求与上游静态 Light/Medium 逐点一致；Black 在
   `min(30, 8 + 108 / 轮廓数)` 与字腔 ≥20% 基础上叠加碰撞回退（缩放不低于
   0.70），Medium 由上游 Medium 墨量目标、碰撞回退与闭环校准生成；100/400
   与 v0.1.0 一致，实际逐字偏移与回退记录在机器报告与 provenance 中。
2. 输出为 TrueType 可变 TTF（`glyf + gvar`），不是 CFF2/OTF；不含 TrueType
   hinting，不包含上游未提供的 `mark`/`mkmk`、Nerd 图标或编程连字特性。
3. 字集完整覆盖 CJK 基本区与扩展 A 区，但扩展 B–G
   仅包含上游已有部分，极生僻字缺字随上游范围，不接受额外加字请求。
4. `fontc` 每次构建会更新 `head.modified`，实例内部 nameID
   顺序也可能变化，因此重建间
   SHA-256/大小可能存在极小字节差异；语义与校验结果保持一致。
5. 上游完整版的字形风格、修订与授权声明请参考
   [霞鹜文楷](https://github.com/lxgw/LxgwWenKai#注意事项) 与
   [霞鹜文楷 GB](https://github.com/lxgw/LxgwWenkaiGB#注意事项)。

## 授权信息

本项目衍生的源字体采用
[SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/)
授权，原始来源为 Fontworks（今
[Monotype KK](https://en.fontworks.co.jp/)）的开源字体
[Klee One](https://github.com/fontworks-fonts/Klee)；Klee 是 Fontworks
的商标。OFL 文本见：

- [`licenses/OFL-WenKai.txt`](licenses/OFL-WenKai.txt)
- [`licenses/OFL-WenKaiGB.txt`](licenses/OFL-WenKaiGB.txt)
- [`licenses/OFL-shared.txt`](licenses/OFL-shared.txt)

### 许可

- 本字体可供个人或企业自由使用，包括商业用途，无需付费或另行知会。
- 可以自由传播、安装、嵌入、与软件捆绑再分发或一并销售；再分发时须附带完整的 OFL
  许可文本与版权声明。
- 可以自由修改、制作衍生字体；衍生字体也必须以 SIL Open Font License 1.1
  授权，并遵守许可条款。

### 限制与保留名称

- 根据 OFL 1.1 第 1 条，**禁止单独出售字体文件**。
- 根据 OFL 1.1 第 3
  条，未经版权方明确书面授权，衍生字体名称不得使用保留名称。上方来源字体的保留名称为：**霞鹜**（**霞鶩**）、**落霞孤鹜**（**落霞孤鶩**）、**LXGW**。
- 本仓库输出使用 `WenKai VF` / `WenKai Mono VF` / `WenKai GB VF` /
  `WenKai Mono GB VF`
  等新名称，不在主名称中使用上述保留名称；字体内部保留原始版权、许可与设计者归属字段。
- 根据 OFL 1.1 第 4 条，未经作者明确书面授权，衍生字体不得以作者名义推广或背书。
- 根据 OFL 1.1 第 5 条，不得以 OFL 1.1
  以外的许可发行，也不得与可能造成许可冲突的字体混合到同一字体文件中。
- 关于上游保留名称、合集销售、主题商店等完整说明，以 lxgw 官方 README
  的「授权信息」章节为准：[LXGW WenKai 授权信息](https://github.com/lxgw/LxgwWenKai#授权信息)
  · [LXGW WenKai GB 授权信息](https://github.com/lxgw/LxgwWenkaiGB#授权信息)。

## 鸣谢

- [Fontworks Inc.（今 Monotype KK）](https://en.fontworks.co.jp/)
  提供原始开源字体 [Klee One](https://github.com/fontworks-fonts/Klee)；
- [lxgw](https://github.com/lxgw) 制作并提供霞鹜文楷、霞鹜文楷 GB 及
  `LxgwWenKai-shared` 源数据；
- 上游 README 所列的原始字体设计师、字形贡献者、反馈者与测试者；
- [Iosevka](https://github.com/be5invis/Iosevka) /
  [Nerd-Fonts](https://github.com/ryanoasis/nerd-fonts) 提供等宽字体的 Powerline
  符号；
- [zi2zi_pytorch](https://github.com/EuphoriaYan/zi2zi-pytorch)
  与深度学习生成字形的源头字体
  [思源宋体](https://github.com/adobe-fonts/source-han-serif)；
- [思源黑体](https://github.com/adobe-fonts/source-han-sans)
  提供制表符、表意文字结构描述符（IDC）等字符；
- [煮豆黑体](https://github.com/Buernia/Zhudou-Sans) 提供吉祥图案、CC
  许可图标等上游字符；
- [Noto Emoji](https://github.com/googlefonts/noto-emoji) 提供缺字标记 `.notdef`
  的外部轮廓；
- [Ysabeau Office](https://github.com/CatharsisFonts/Ysabeau)
  提供带圈无衬线数字序号内部字形；
- Google Fonts
  [fontc / fontations](https://github.com/googlefonts/fontc)、[fontmake](https://github.com/googlefonts/fontmake)、[fontTools](https://github.com/fonttools/fonttools)
  等构建工具。

## 上游与相关项目

- [霞鹜文楷 / LXGW WenKai](https://github.com/lxgw/LxgwWenKai) ·
  [轻便版](https://github.com/lxgw/LxgwWenKai-Lite) ·
  [屏幕阅读版](https://github.com/lxgw/LxgwWenKai-Screen) ·
  [TC 繁体版](https://github.com/lxgw/LxgwWenKaiTC) ·
  [KR 韩文版](https://github.com/lxgw/LxgwWenkaiKR)
- [霞鹜文楷 GB / LXGW WenKai GB](https://github.com/lxgw/LxgwWenkaiGB) ·
  [轻便版](https://github.com/lxgw/LxgwWenKaiGB-Lite)
- [霞鹜文楷共享源数据 / LxgwWenKai-shared](https://github.com/lxgw/LxgwWenKai-Shared)
- lxgw 开源字体组织：[github.com/lxgw](https://github.com/lxgw)

## 文档与仓库结构

- [`documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf`](documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf)：
  四家族 v0.1.0→v0.2.0 字形轮廓对照（wght 400/500/700/900；
  100/400 与 v0.1.0 一致，500/700/900 为新字形曲线，192 组中 84 组变化）
- [`documentation/variable-font-simple-rebuild.md`](documentation/variable-font-simple-rebuild.md)：
  架构、字形曲线算法、校验契约、特性支持与构建/发布流程
- [`documentation/verification-v0.2.0.md`](documentation/verification-v0.2.0.md)：
  v0.2.0 构建验证记录（输出哈希/体积、耗时、字形曲线对照与编译器选择结论）
- [`documentation/variable-font-demo.html`](documentation/variable-font-demo.html)：四家族交互展示与页面自测
- [`sources/build_simple_variable.py`](sources/build_simple_variable.py)：构建、验证、原子发布、清理与
  provenance 入口
- [`sources/glyph_curves.py`](sources/glyph_curves.py)：4 母版逐字权重曲线、上游
  Medium 面积求解、闭环校准、碰撞回退与稀疏 `gvar` 重编码
- [`sources/generate_glyph_diff_pdf.py`](sources/generate_glyph_diff_pdf.py)：版本间字形轮廓差异
  PDF 生成脚本（Chrome 打印）
- [`sources/check_upstream_updates.py`](sources/check_upstream_updates.py)：上游输入更新监控与
  Issue 追踪
- [`.github/workflows/upstream-watch.yml`](.github/workflows/upstream-watch.yml)：上游监控定时与手动触发
- [`tests/test_simple_variable.py`](tests/test_simple_variable.py)：构建、失败保留、UVS/布局/度量/metadata、
  STAT/阶段计时与并行一致性校验回归测试
- [`tests/test_glyph_curves.py`](tests/test_glyph_curves.py)：上游 Medium
  面积优先级、稀疏 `gvar`、碰撞回退与缩放下限回归测试
- [`tests/test_upstream_watch.py`](tests/test_upstream_watch.py)：上游监控路径过滤与
  Issue 状态回归测试
- [`sources/fontinfo/`](sources/fontinfo/) · [`licenses/`](licenses/) ·
  [`sources/upstream-inputs.json`](sources/upstream-inputs.json)：固定
  fontinfo、OFL 文本与来源清单

仓库地址：<https://github.com/Malone-Dev-X/WenKaiVF>。生成字体不纳入 Git
跟踪，版权/许可文件随仓库保留，分发时请遵守 OFL 条款。
