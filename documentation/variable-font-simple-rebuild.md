# 简化单基础可变文楷重建（WenKai / GB 四家族）

本仓库以单一 Regular 400 轮廓为基础，为 WenKai 与 WenKai GB 各自派生普通版和
Mono 版单轴 `wght` 100–900 可变字体。算法只从固定 Regular 基础轮廓生成 Thin 100
与 Black 900 兼容母版，由默认编译器 `fontc`（可选回退
`fontmake`）插值生成完整可变字体。

## 固定输入与仓库布局

- `sources/shared` 是 Git submodule，固定到
  `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`（2026-12-24 最新 shared），包含
  `lite`、`gblite`、`fulldiff`、`monolgc` 及对应 OpenType
  特性文件。字形与字集来源仅跟随 lxgw 官方 `LxgwWenKai-shared`
  子模块更新，不引入外部字形来源，也不将 Mono 专有字形并入普通/GB
  字集；字集扩充只随上游 shared 更新。
- `sources/fontinfo/` 保存 WenKai 与 GB 固定提交的 fontinfo plist；`licenses/`
  保存三份 OFL 文本。来源 URL、提交与文件 SHA-256 记录在
  `sources/upstream-inputs.json`。
- 构建入口 `sources/build_simple_variable.py` 支持四个家族键：

| 家族键 | 字体名称 | 基础来源 | 输出 |
| --- | --- | --- | --- |
| `wenkai` | WenKai VF | `lite` + `fulldiff` + `features.fea` | `fonts/VF/WenKaiVF[wght].ttf` |
| `wenkai-mono` | WenKai Mono VF | 上述 + `monolgc` + `features_mono.fea` | `fonts/VF/WenKaiMonoVF[wght].ttf` |
| `wenkai-gb` | WenKai GB VF | `gblite` + `fulldiff` + `features.fea` | `fonts/VF/WenKaiGBVF[wght].ttf` |
| `wenkai-mono-gb` | WenKai Mono GB VF | 上述 + `monolgc` + `features_mono.fea` | `fonts/VF/WenKaiMonoGBVF[wght].ttf` |

- 本仓库为独立维护的 Git
  仓库（<https://github.com/Malone-Dev-X/WenKaiVF>）；克隆时使用
  `--recurse-submodules`。

### 上游更新监控

- `.github/workflows/upstream-watch.yml` 每日 UTC 02:17（北京时间 10:17）由
  `schedule` 触发，并支持 `workflow_dispatch` 手动运行。
- `sources/check_upstream_updates.py` 仅依赖 Python 标准库：读取
  `sources/upstream-inputs.json` 与 `sources/shared` gitlink，通过 GitHub API
  比较上游 HEAD 与固定提交，按构建消费路径过滤变更文件。
- `shared` 关注 `lite/`、`gblite/`、`fulldiff/`、`monolgc/` 与 `OFL.txt`；
  `wenkai` / `wenkai-gb` 关注 `sources/fontinfo/` 与 `OFL.txt`；README、
  documentation、`.github` 等无关变更会被忽略。
- 发现更新时自动创建或更新带 `upstream-update` 标签的唯一 Issue，并在 Actions
  Job Summary
  输出结果；若上游历史分叉或回退则标记为需要人工确认；固定点追平上游输入后自动评论并关闭
  Issue。
- 工作流只负责提醒，不会自动提交 PR、修改固定点、构建或发布字体。回归测试位于
  `tests/test_upstream_watch.py`，覆盖路径过滤、gitlink/元数据一致性、Issue
  创建/更新/自动关闭以及 `--dry-run` 不产生写操作。

## 方案与实现

- Regular 400
  是唯一拓扑来源，保持轮廓不变；全部字形、cmap、布局、字宽与合法空白语义来自该基础。
- Thin 100 与 Black 900 由同一基础轮廓通过确定性、带 miter
  限幅的法线笔重变形生成；偏移为 Thin `-15`、Regular `0`、Black `+30`
  字体单位，沿 `wght` 轴线性插值并登记九个命名实例：Thin 100、ExtraLight
  200、Light 300、Regular 400、Medium 500、SemiBold 600、Bold 700、ExtraBold
  800、Black 900。
- Thin 100 对每个非组件字形执行逐字形安全限幅：以基础有向面积的 20%
  为下限二分偏移，避免极细符号和中宫塌陷或反向。
- Black 900 对每个非组件字形执行稀疏度/字腔限幅：按轮廓数量限制名义偏移为
  `min(30, 8 + 108 / 轮廓数)`，并二分保证每个字腔保留至少 20%
  基础面积，避免密集字形笔画粘连；该参数与 v0.1.0 保持一致，v0.2.0 不改变
  任何字重的字形轮廓。实际逐字偏移保存在机器报告与 provenance，
  `report['transform']` 记录 `black_base_offset=8.0`、
  `black_contour_budget=108.0`、`min_hole_ratio=0.2`、`min_thin_ratio=0.2`。
- 基础 UFO 清理 Glyphs 导出的 `com.github.googlei18n.ufo2ft.*` /
  `com.schriftgestaltung.*` 元数据，并写入
  `com.github.googlei18n.cu2qu.curve_type = quadratic`，避免 Mono
  预处理时重写轮廓。
- 每个家族生成 Thin / Regular / Black 三个兼容母版与 designspace。默认使用 Rust
  编译器 `fontc 2.0.1`（`--keep-direction --no-production-names`，避免 Mono
  字形名被生产名归一化，输出 TrueType 可变 TTF）；可用 `--compiler fontmake`
  回退到
  `fontmake -o variable --keep-overlaps --keep-direction --check-compatibility --no-production-names`（需先执行
  `uv sync --extra fontmake`，并默认优化
  `gvar`）。两种编译器都必须通过同一套完整输出校验，并在机器报告/provenance
  中记录实际编译器、命令与工具版本。
- 编译产物在进入校验前执行确定性 STAT 后处理：若 `STAT.AxisValueArray`
  已有记录，`_add_stat_axis_values` 直接报 `ValueError` 拒绝追加（fail-closed，
  同时防止重复后处理）；否则为 `wght` 写入 9 条 Format 1 `AxisValue`（坐标
  100–900，名称复用 `fvar` 九个命名实例的 `subfamilyNameID`，仅 Regular 400 带
  elidable 标志 `0x0002`、其余为 0），保留既有 `DesignAxisRecord` 与
  `ElidedFallbackNameID`；`fontc` 与 `fontmake` 两条编译路径共用该后处理，
  报告 `stat_postprocess` 记录 `axis_values`（固定为 9）、逐条 `values` 与非负
  `seconds` 后处理耗时。
- Thin/Black 母版生成与九字重校验默认并行：`--jobs N` 必须为正整数（`N >= 1`，
  CLI 与 `build_family` 均拒绝非正值），用于设置并行 worker 上限
  （默认自动：仅当 `os.cpu_count() > 1` 且真实字体字形数达到并行阈值时启用，
  Thin/Black 母版以固定 2 进程并发生成，校验最多 4 进程；`--jobs 1` 强制全串行；
  `N >= 2` 显式请求并行，母版仍为 2 进程、校验 worker 不超过 `N`）。
  小字形测试夹具在自动模式下保持串行。并行与串行路径共用同一校验 worker，按固定
  字重顺序汇总错误，校验范围与严格性一致。
- 构建前校验 `sources/upstream-inputs.json` 中固定输入的 SHA-256，以及
  `sources/shared`
  当前提交与固定提交一致；准备、生成、编译、验证各阶段前后重新核对基础输入哈希，防止输入变化。

## 校验范围

`sources/build_simple_variable.py` 在发布前核对：

- 输出仅含 `wght` 轴（100–900，默认 400），轴名称可解析，`fvar`
  恰有九个命名实例且坐标正确；`STAT` 轴标签与 `fvar` 一致、轴/回退名称可解析，
  `AxisValue` 恰有 9 条 Format 1 记录，坐标集合为 `{100..900}`
  且与九个命名实例对应，名称与实例 style 一致，标志逐条严格等于预期（仅
  Regular 400 为 `0x0002`、其余为 0，任何额外标志位均拒绝）；报告
  `checks['stat']['values']` 记录逐条名称与标志。
- 必需表齐全（`GSUB`/`GPOS`/`HVAR`/`VVAR`/`STAT`/`vhea`/`vmtx`/`gasp` 等），默认
  `OS/2.usWeightClass` 为 400；原始版权、许可与许可 URL 的 nameID 0/13/14
  存在，主名称字段不含 OFL 保留名称
  `霞鹜`、`霞鶩`、`落霞孤鹜`、`落霞孤鶩`、`LXGW`。
- 在 100、200、300、400、500、600、700、800、900
  九个位置实际实例化，逐一核对完整字形覆盖、`cmap`、`hmtx` 字宽、`vmtx`
  字高、合法空白和 unitsPerEm；`vhea`/`hhea`/OS/2 typo 度量与源 fontinfo
  一致，`vmtx` 字高逐字形对照基础 glyph height。
- 核对 `cmap` format 4（BMP 子集）与 format
  12（完整映射）各子表与基础映射逐项一致；核对 format 14 Unicode
  变体序列（UVS）：从基础 `public.unicodeVariationSequences`
  读取选择子/码位/目标字形，解析编译结果的 DefaultUVS 与 NonDefaultUVS
  后逐项比对；当前源与四个输出均为 `FE00`/`FE01` 两个选择子、41 个映射（12 个
  default、29 个 non-default）。
- 核对 GSUB/GPOS 布局结构：从 `features.fea` 解析 `languagesystem` 脚本与顶层
  feature 标签，确认输出脚本/特性覆盖完整且无意外特性或脚本；每个 feature
  至少引用一个有效 lookup、每个 lookup 有子表、每个脚本引用的 FeatureIndex
  有效且特性可从脚本到达；报告记录各表脚本、特性、lookup 数量与类型。当前四家族
  GSUB 均为 11 个标签（Mono 含 `hwid`），GPOS 普通/GB 为 5 个、Mono 两个家族为 3
  个；脚本 `DFLT`/`bopo`/`grek`/`hani`/`kana`/`latn`，fontc 与 fontmake 的 GSUB
  语义 XML 一致，Mono GPOS 完全一致，普通版/GB 的 `vchw` PairPos 仅类编号重排且
  500 组有效 pair adjustment 逐一核对相同。
- 核对 `meta` 表存在性与键值：Mono 两个家族匹配源 `public.openTypeMeta` 的
  `dlng: Latn,Hant`、`slng: Latn,Hant,ja,el,Cyrl`；普通版与 GB 与源一致无 `meta`
  表。
- `meta`、九实例化、100/400/900 全字形几何校验；v0.2.0 保持与 v0.1.0 相同的
  字形生成参数（Thin `-15`、Regular `0`、Black 限幅 `8 + 108 / 轮廓数`），
  抽样字形在 100–900 九个位置与 v0.1.0 轮廓/面积一致（见差异 PDF）。
- 在 100、400、900 端点对全部非退化字形检查有向面积符号与相对基础面积比例；400
  接近原基础，100 缩小、900
  增大且无反转/塌陷；九个采样位置抽样字形面积随字重严格递增。
- 分阶段计时：报告 `timings` 记录 `prepare_base`、`collect_base_metrics`、
  `generate_masters`、`designspace`、`compile`、`validate` 及
  `validate_parts`（`instantiate`、`sample_areas`、`full_geometry`）秒数；
  `compile`/`validate` 与 `compile_seconds`/`validation_seconds`
  相等（校验失败时同样记录并在 `validate_parts` 写入已累计的 `instantiate`/
  `sample_areas`/`full_geometry` 秒数），并行校验时 `validate_parts` 为各 worker
  耗时累计，可能大于 `validate` 墙钟耗时。
- 并行一致性：默认自动并行与 `--jobs 1` 串行路径在夹具回归中输出相同的
  `stat`、`sample_areas`、`full_geometry_*`
  检查结果，错误按固定字重顺序汇总；母版元数据
  （`weight`/`style`/`path`/`offset`/`adjusted_offsets`/`seconds`）在
  Regular、Thin、Black 三母版间键集对称；非正 `--jobs` 在 CLI 解析与
  `build_family` 均报错并保留失败报告。
- 每个派生字形相对基础字形的轮廓数、点数、点类型、组件、字宽、编码和锚点结构摘要完全一致。
- 校验全部通过后才原子替换正式 TTF 并复制全部 `licenses/*.txt` 到
  `fonts/VF/licenses/`；失败保留机器报告且不替换已有输出。
- 构建成功后将 provenance、机器报告写入被忽略的
  `sources/build-vf/simple/{stem}/provenance.json` 与
  `sources/build-vf/reports/simple-{stem}.json`。
- 中间产物清理：默认保留 base/Thin/Black UFO 与 designspace（四家族早期 `du`
  估算约 6.5 GiB；2026-12-27 清理实测逻辑文件体积 5,496.8
  MiB，见下）；`--clean-work`
  在成功构建后仅删除该家族的这四个中间产物，`--clean-only`
  清理指定家族已有中间产物而不重建。清理保留 `provenance.json`、报告与最终
  TTF，并将删除路径、释放字节数和错误写入清理记录；失败构建不会触发清理。
- 2026-12-27 全量构建使用 `--clean-work` 在四家族成功后自动清理 base/Thin/Black
  UFO 与 designspace：四家族各删除 4 个路径，合计 568,828 个文件、
  5,763,839,461 字节（5,496.8 MiB 逻辑文件体积，其中 WenKai 1,365.4 MiB、
  WenKai Mono 1,369.1 MiB、WenKai GB 1,379.4 MiB、WenKai Mono GB 1,382.9
  MiB）；四家族报告与 provenance 均记录 `complete=true`，清理后最终四个 TTF 的
  SHA-256 复核不变。

## 特性支持清单

- 可变轴与实例：`wght` 100–900（默认 400）、`fvar`
  九个命名实例、`gvar`/`HVAR`/`VVAR`、`STAT`
  轴记录（`wght`/`Weight`）及 9 条 weight `AxisValue`（Format 1，坐标
  100–900，名称复用九实例，Regular 400 标记 elidable `0x0002`）。
- 轮廓与度量：全字形集 `glyf + gvar`、`hmtx` 横向字宽、`vhea`/`vmtx`
  垂直度量、`OS/2`/`hhea` 指标、`gasp`；横竖排兼容。
- 编码与 Unicode：`cmap` format 4/12 双平台子表、format 14
  UVS（`FE00`/`FE01`，41 项）。
- OpenType 布局：GSUB 四家族各 11 个标签（Mono 含 `hwid`）；GPOS 普通/GB 5
  个标签、Mono/MonoGB 3 个标签；6
  个脚本（`DFLT`/`bopo`/`grek`/`hani`/`kana`/`latn`）；普通/GB 为 15 GSUB + 10
  GPOS lookup，Mono/MonoGB 为 15 GSUB + 3 GPOS lookup；所有源 `languagesystem`
  与 feature 均由编译结果覆盖。
- 名称与元数据：九实例名称、轴名、版权/许可/许可
  URL、设计者/制造商归属、`STAT`、Mono `meta`（`dlng`/`slng`）、OFL
  保留名称安全。
- 边界：输出为 TrueType 可变 TTF（非 CFF2/OTF），无 hinting、无 `GDEF`（当前源无
  mark class 需求）、无 `avar`（线性 `wght` 轴）；UVS
  与布局特性不随实例化重写，名称/时间戳等元数据在不同构建间可能产生字节级差异。

## 实测结果（2026-12-27，默认 fontc）

四个家族均在固定 `sources/shared` `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`
上使用默认 `fontc`、默认自动并行（未指定 `--jobs`，报告记录 `jobs="auto"`）与
`--clean-work` 完成全量构建并通过全部机器检查（`passed=true`、`errors`
均为空、`checks['stat']['axis_values']=9`）；生成后独立复核了输出
SHA-256、字节数、provenance `transform` 参数（`black_base_offset=8.0`、
`black_contour_budget=108.0`）与 `fonts/VF/licenses/` 许可文本哈希。

| 项目 | WenKai VF | WenKai Mono VF | WenKai GB VF | WenKai Mono GB VF |
| --- | --- | --- | --- | --- |
| 基础来源 | `lite` + `fulldiff` | `lite` + `fulldiff` + `monolgc` | `gblite` + `fulldiff` | `gblite` + `fulldiff` + `monolgc` |
| 字形数 | 47,368 | 47,481 | 47,310 | 47,423 |
| 非退化几何检查字形 | 47,349 | 47,462 | 47,291 | 47,404 |
| 编码映射数 | 46,948 | 46,968 | 46,948 | 46,968 |
| 文件大小 | 62,993,296 字节（60.08 MiB） | 63,072,780 字节（60.15 MiB） | 63,582,640 字节（60.64 MiB） | 63,655,636 字节（60.71 MiB） |
| SHA-256 | `27584c076b9eeb61ad3caeea3d2ce1c0569051dd8c23cb26e07ad64fd679fdcb` | `1449d1c8cff74f8a0214a00b35e425b56e58c71249b4f27ee40257b270e5d002` | `913bbf900fd20b08427795ca99270d3225eb9caf49d8f92edb3f6b95f9f1eb24` | `c12024d24065b40d85639a0edd2d349e2de4aba78e5185731aa01ded92ea6d34` |
| fontc 编译 | 24.3 秒 | 20.7 秒 | 24.7 秒 | 24.0 秒 |
| 输出验证 | 58.1 秒 | 49.6 秒 | 58.4 秒 | 58.6 秒 |
| 完整构建（准备+母版+编译+验证） | 561.9 秒 | 540.4 秒 | 559.9 秒 | 589.3 秒 |
| 100/400/900 全字形几何失败 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| 九位置验证 | 通过 | 通过 | 通过 | 通过 |
| 命名实例校验 | 9/9 通过 | 9/9 通过 | 9/9 通过 | 9/9 通过 |
| `STAT` weight `AxisValue` | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） |
| 逐字形限幅（Thin / Black） | 189 / 31,785 | 189 / 31,804 | 160 / 31,925 | 160 / 31,944 |

### 分阶段计时（秒）

| 阶段 | WenKai VF | WenKai Mono VF | WenKai GB VF | WenKai Mono GB VF |
| --- | ---: | ---: | ---: | ---: |
| `prepare_base` | 176.0 | 202.562 | 174.282 | 202.422 |
| `collect_base_metrics` | 59.25 | 59.313 | 58.531 | 57.109 |
| `generate_masters` | 183.016 | 145.109 | 180.812 | 185.609 |
| `designspace` | 0.0 | 0.0 | 0.0 | 0.0 |
| `compile` | 24.3 | 20.7 | 24.7 | 24.0 |
| `validate` | 58.1 | 49.6 | 58.4 | 58.6 |
| `validate_parts.instantiate` | 145.173 | 120.937 | 145.187 | 149.388 |
| `validate_parts.sample_areas` | 0.0 | 0.016 | 0.016 | 0.0 |
| `validate_parts.full_geometry` | 22.908 | 19.952 | 23.124 | 22.796 |
| 完整构建 elapsed | 561.9 | 540.4 | 559.9 | 589.3 |

自动并行下 Thin/Black 母版两个 worker 耗时分别为 160.8/182.0、125.7/144.0、
159.0/179.7、163.5/184.6 秒（与 `generate_masters` 墙钟对应）；`validate_parts`
为九位置校验各 worker 的累计秒数，并行校验时大于墙钟 `validate`（如 WenKai
`validate_parts` 合计 168.1 秒，`validate` 为 58.1 秒）。`compile`/`validate`
分别与报告 `compile_seconds`/`validation_seconds` 相等；STAT 后处理
`stat_postprocess.seconds` 分别为 1.078、0.938、1.078、1.125 秒。

### 字形与 v0.1.0 一致性

v0.2.0 沿用 v0.1.0 的字形生成参数（Thin `-15`、Regular `0`、Black `+30`
且限幅 `min(30, 8 + 108 / 轮廓数)`、字腔 ≥20% 基础面积）与相同固定输入，
因此四家族在 100–900 各字重的字形轮廓与 v0.1.0 保持一致；差异仅在字体表/元数据
（`STAT` 新增 9 条 weight `AxisValue`）与构建流程。逐字形抽样对照见
`documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf`
（四家族 × wght 400/500/700/900 × 12 字形，全部无变化）。

UVS：四个输出的 `cmap` format 14 均包含 `FE00`/`FE01` 两个变体选择子、共 41
个有效映射（12 default + 29 non-default），与 `public.unicodeVariationSequences`
源、fontmake 基线及 fontc A/B 输出逐项一致。

当前固定的 `sources/shared` 包含 2026-12-20 至 12-24 的
`lite`、`gblite`、`fulldiff` 字形调整；GB 两个家族使用 `gblite` 输入并按 GB
fontinfo/OFL 许可构建。四个文件合计 253,304,352 字节（241.57 MiB），默认 fontc
自动并行全量构建合计 2251.5 秒（约 37.5 分钟，本机 Windows 实测）；WenKai 单家族
561.9 秒，较同机 2026-12-26 基线 954.3 秒下降 41.1%（0.589×，满足 ≤0.8× 目标；
基线运行日机器负载不同，绝对值包含环境波动）；2026-12-25 的 fontc 顺序构建为
241.57 MiB / 45.9 分钟，fontmake 历史基线为 241.63 MiB / 65.6 分钟。

- 机器报告：`sources/build-vf/reports/simple-wenkai.json`、
  `simple-wenkai-mono.json`、`simple-wenkai-gb.json`、`simple-wenkai-mono-gb.json`
- provenance：`sources/build-vf/simple/{wenkai,wenkai-mono,wenkai-gb,wenkai-mono-gb}/provenance.json`
- 四个输出与报告中的 SHA-256、字节数及 `fonts/VF/licenses/`
  下三份许可文本哈希均已独立复核一致；全部报告均包含并通过
  `required_tables`、`cmap`、`uvs`、`layout`、`meta`、`vertical`、`stat`、
  `full_geometry_*` 等检查，`transform`、`timings`、 `stat_postprocess`（含
  `seconds`）与清理记录齐全；独立审计结果保存在
  `sources/build-vf/final-audit.json`（`code_revision` 记录构建提交）；
  报告与 provenance 中的 `masters.*.style` 已含 Regular/Thin/Black
  三母版对称字段。

### fontc A/B 验证（2026-12-25）

本节记录 2026-12-25 的 fontc / fontmake A/B 基线：当时尚未加入 STAT `AxisValue`
后处理且未启用并行构建，表中 SHA-256、文件大小与耗时为该历史构建值；2026-12-27
工程版（字形保持 v0.1.0、STAT 后处理与并行提速）后的正式输出见上方实测结果。

在相同固定输入、母版与校验流程下，用 `--compiler fontc` 对四个家族执行了完整构建
A/B（`--clean-work`），四个输出均通过同一套完整校验。初次测试发现 fontc
默认生产名重命名会改动 Mono 的连字符字形名（如 `A-cyrillic` →
`Acyrillic`），加入 `--no-production-names` 后与 fontmake
字形名保持一致（对应提交 `913894c`）。

| 家族 | fontmake 编译 | fontc 编译 | fontmake 总耗时 | fontc 总耗时 | 文件大小变化（fontc - fontmake） | fontc SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| WenKai VF | 328.5 秒 | 21.2 秒 | 1081.8 秒 | 750.0 秒 | -17,488 字节（62,993,156） | `a6f22988ff3360b032425edef97b6b69c4b1875ca8745b82924e2fdd2fefdc81` |
| WenKai Mono VF | 297.4 秒 | 21.5 秒 | 972.7 秒 | 677.4 秒 | -17,524 字节（63,072,652） | `b698bb12610fa3aace88ac506764c594fab856eefdc8e0a5da17bd5b0b751a6e` |
| WenKai GB VF | 304.7 秒 | 21.0 秒 | 961.4 秒 | 653.8 秒 | -15,592 字节（63,582,512） | `0d1642eac9805010285fb11d31d9a588052b9d96db266fe8ef35a0f3cf94eeec` |
| WenKai Mono GB VF | 286.8 秒 | 21.1 秒 | 919.8 秒 | 672.7 秒 | -15,604 字节（63,655,508） | `82ea5c563999121a8e7a25ccdeffd6c7a7da1e880360b65c21d78dc345d5ef46` |

- 四个 fontc 输出均通过 9 位置实例化、100/400/900 全字形几何（失败
  0/0/0）、cmap/字宽/合法空白/特性标签及九个命名实例校验。
- 与 fontmake
  输出对比：字形顺序/字形名、cmap、轴与九个实例、主名称、表集合、GSUB/GPOS
  特性标签全部一致；报告抽样面积相对差异为 `0.0`；fontc 输出略有缩小（约
  15.6–17.5 KB）。
- 四家族总耗时从约 65.6 分钟降至约 45.9 分钟，主要来自编译阶段（四家族合计
  1217.4 秒 → 84.8 秒）。
- 验证完成后默认编译器已切换为 `fontc`，正式 `fonts/VF/` 输出提升为 fontc
  输出（SHA-256 与上表一致；2026-12-26 重建后正式输出哈希见上方实测结果）；fontc
  每次构建会更新 `head.modified` 且实例内部 nameID 顺序可能变化，因此重建间
  SHA-256/大小可能存在极小字节差异，语义、表结构与完整校验结果保持一致；`fontmake`
  降为可选回退依赖（`uv sync --extra fontmake` + `--compiler fontmake`）。A/B
  对比 JSON 保存在被忽略的 `sources/build-vf/ab-fontc/comparison.json`，fontmake
  基线报告保存在 `sources/build-vf/ab-fontmake/reports/` 与
  `simple/`；基线字体可通过 `uv sync --extra fontmake` 重新构建，重复的 A/B
  字体二进制已从工作区清理。

## 许可与命名

- 四套输出主名称为
  `WenKai VF`、`WenKai Mono VF`、`WenKai GB VF`、`WenKai Mono GB VF`
  及各自九个命名实例；PostScript 名称不含保留名称。
- 字体内部保留原始 `LXGW` / `Fontworks Inc.` / `Klee`
  版权与许可归属字段；构建成功将
  `licenses/OFL-WenKai.txt`、`licenses/OFL-WenKaiGB.txt`、`licenses/OFL-shared.txt`
  复制到 `fonts/VF/licenses/`。
- 新派生字体只使用 lxgw shared 输入；GB 家族使用共享仓库的 `gblite`
  输入，并按对应 GB fontinfo 与许可构建。

## HTML 展示与测试页

`documentation/variable-font-demo.html` 直接加载四个输出
TTF，提供字重/字号/文字控件、九个命名实例预设、四个家族实时对比、四套九字重采样格和页面自测。实测页面自测
12/12
通过：四个字体面均显示已加载，九字重驱动、四家族文字同步、字号、九个预设按钮、36
个采样格及点击切换全部正常；并在无头 Chrome 中额外验证 600 预设与 800
采样格切换均正确驱动四家族样式。若浏览器因 `file://`
限制拒绝加载字体，在仓库根目录启动：

```bash
python -m http.server 8080 --bind 127.0.0.1
# 打开 http://127.0.0.1:8080/documentation/variable-font-demo.html
```

## 复现命令

```bash
# 首次同步依赖（离线缓存环境可加 --offline）
uv sync

# 全量构建四个家族（默认自动并行，成功后清理中间产物）
uv run python sources/build_simple_variable.py --clean-work

# 限制校验 worker 上限（母版固定 2 进程；串行对照用 --jobs 1）
uv run python sources/build_simple_variable.py --family wenkai --jobs 2 --clean-work

# 可选 fontmake 回退（先安装 optional extra）
uv sync --extra fontmake
uv run python sources/build_simple_variable.py --compiler fontmake --clean-work

# 构建后自动清理中间产物
uv run python sources/build_simple_variable.py --family wenkai --clean-work

# 清理已有中间产物（不重新构建）
uv run python sources/build_simple_variable.py --clean-only

# 生成版本字形差异 PDF（需准备旧版 v0.1.0 附件目录）
uv run python sources/generate_glyph_diff_pdf.py \
  --old-dir <v0.1.0-assets-dir> \
  --output documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf

# 单独构建 GB Mono
uv run python sources/build_simple_variable.py --family wenkai-mono-gb

# 回归测试
uv run python -m unittest discover -s tests -v
```
