# 简化单基础可变文楷重建（WenKai / GB 四家族）

本仓库以单一 Regular 400 轮廓为基础，为 WenKai 与 WenKai GB 各自派生普通版和
Mono 版单轴 `wght` 100–900 可变字体。算法从固定 Regular 基础轮廓生成 Thin 100、
Medium 500 与 Black 900 母版（4 母版含 Regular 400），经稀疏 `gvar` 重编码后由
默认编译器 `fontc`（可选回退 `fontmake`）生成完整可变字体。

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
- Thin 100 对每个非组件字形执行逐字形安全限幅：以基础有向面积的 20%
  为下限二分偏移，避免极细符号和中宫塌陷或反向。
- Black 900 保留 v0.1.0 的稀疏度/字腔安全偏移：按轮廓数量限制名义偏移为
  `min(30, 8 + 108 / 轮廓数)`，并二分保证每个字腔保留至少 20% 基础面积；
  随后用 `skia-pathops` 检测 400 基线中互不相交、但目标偏移下相交的外轮廓对，
  按 0.85 比例递减卷入碰撞的外轮廓偏移（整条轮廓等比减细，字腔轮廓不缩放），
  最多 8 轮且单轮廓缩放不低于 0.70，以减少密集字形笔画粘连并保持同字重笔画
  粗细一致。Bold 700 不单独生成母版，偏移恒为 `0.6 × Black`，自动继承碰撞回退。
- Medium 500 逐字偏移以固定上游 Medium 墨迹面积比为软目标求解（上游优先级：
  普通/GB 家族 `collection > fulldiff`，Mono 家族
  `monolgc > collection > fulldiff`；组件字形展开后计算复合轮廓面积），约束在
  `[0.2 × Black, 0.5 × Black]` 并为轮廓 ≥5 的字形及参考字形施加
  `hole_floor=0.35`。Medium 同样执行外轮廓碰撞回退（最多 80 轮，重叠收敛），
  逐轮廓偏移限制在 `0.9 × (0.6 × Black)` 以内（10% 余量吸收 TTF 取整与稀疏
  残差误差）。以 v0.1.0 基线（`sources/build-vf/curves/<family>-v0.1.0.ttf`，
  可由既有 `fonts/VF/` 输出自动复制，缺失时显式报错）的 400/500 轮廓内白比为
  基准闭环校准：若 500 内白比 <0.35 且较基线下降 >0.05，则回拉偏移并重新生成
  Medium 母版、重新编译，最多 3 轮。
- 4 母版（Thin 100 / Regular 400 / Medium 500 / Black 900）编译后执行稀疏
  `gvar` 重编码：将 Black tuple 作用区间拓宽为 `(0, 1, 1)` 覆盖 400–900
  线性基线；仅对校准后仍有实质增益的字形保留作用区间 `(0, 0.2, 0.6)`、峰值
  500 的残差 tuple（`iup_delta` 展开后计算并
  `TupleVariation.optimize(tolerance=0.5)` 压缩）；丢弃未变/零/微小残差，
  复合字形与无 Black tuple 的字形保留原始 tuple。稀疏后再次复核内白与 100–900
  九字重严格单调，异常字形移除 500 残差 tuple 回退到受保护 Black 的线性曲线。
  实际参数与统计写入 `report['transform']` 与 provenance。
- 基础 UFO 清理 Glyphs 导出的 `com.github.googlei18n.ufo2ft.*` /
  `com.schriftgestaltung.*` 元数据，并写入
  `com.github.googlei18n.cu2qu.curve_type = quadratic`，避免 Mono
  预处理时重写轮廓。
- 每个家族生成 Thin / Regular / Medium / Black 四个母版与 designspace，默认使用
  Rust 编译器 `fontc 2.0.1`（`--keep-direction --no-production-names`，避免 Mono
  字形名被生产名归一化，输出 TrueType 可变 TTF）；可用 `--compiler fontmake`
  回退到
  `fontmake -o variable --keep-overlaps --keep-direction --check-compatibility --no-production-names`（需先执行
  `uv sync --extra fontmake`，并默认优化
  `gvar`）。两种编译器都必须通过同一套完整输出校验，并在机器报告/provenance
  中记录实际编译器、命令与工具版本（含 `skia-pathops`）。
- 曲线构建为默认路径；`--legacy-glyphs` 保留 v0.1.0 的 3 母版
  Thin/Regular/Black 旧路径供回归对照（`build_family(curve_build=False)`）。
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
  当前提交与固定提交一致；曲线路径同时将 Medium 上游来源
  （`collection/Medium.ufoz`、`fulldiff/Medium.ufoz`，Mono 另加
  `monolgc/Medium.ufo`）纳入 `base_inputs` 哈希，准备、生成、编译、验证各阶段
  前后重新核对基础输入哈希，防止输入变化。曲线构建把输入文件哈希与
  `upstream-inputs.json` 哈希写入 `curve-inputs.json`，下次构建若检测到固定输入
  变化会自动清理旧的曲线中间产物并重建母版与缓存。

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
- `meta`、九实例化、100/400/900 全字形几何校验；100/400 与 v0.1.0 一致，
  500 逐字求解并经内白校准/碰撞回退与稀疏后复核，700/900 叠加有下限的碰撞
  回退；逐字检查 100–900 九个字重面积严格递增，并与 v0.1.0 基线对照 500 内白
  及面积差异（见差异 PDF）。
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
  检查结果，错误按固定字重顺序汇总；旧版 3
  母版路径的母版元数据（`weight`/`style`/`path`/`offset`/`adjusted_offsets`/`seconds`）在
  Regular、Thin、Black 间键集对称，曲线路径在 `transform` 中记录 Medium/Black
  回退与稀疏统计；非正 `--jobs` 在 CLI 解析与 `build_family`
  均报错并保留失败报告。
- 每个派生字形相对基础字形的轮廓数、点数、点类型、组件、字宽、编码和锚点结构摘要完全一致。
- 校验全部通过后才原子替换正式 TTF 并复制全部 `licenses/*.txt` 到
  `fonts/VF/licenses/`；失败保留机器报告且不替换已有输出。
- 构建成功后将 provenance、机器报告写入被忽略的
  `sources/build-vf/simple/{stem}/provenance.json` 与
  `sources/build-vf/reports/simple-{stem}.json`。
- 中间产物清理：默认保留 base/Thin/Black/Medium UFO、曲线缓存 JSON
  （offsets/black-adjusted/black-guard/black-scales/medium-scales/
  upstream-medium）、designspace 与校验子集；`--clean-work`
  在成功构建后删除该家族的这些中间产物，`--clean-only`
  清理指定家族已有中间产物而不重建。清理保留 `provenance.json`、报告与最终
  TTF，并将删除路径、释放字节数和错误写入清理记录；失败构建不会触发清理。
- 曲线路径的 `--clean-work` 清理覆盖 base/Thin/Black/Medium UFO、designspace、
  曲线缓存 JSON 与校验子集（`curve-*`），清理记录写入报告/provenance 的 cleanup
  字段并保留最终 TTF、报告与 provenance；legacy 3 母版路径仍清理 4 个中间路径。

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

## 实测结果（2026-12-29，默认 fontc，4 母版曲线路径）

四个家族均在固定 `sources/shared` `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`
上使用默认曲线构建路径、默认 `fontc` 与默认自动并行完成全量构建并通过全部机器
检查（`passed=true`、`errors` 均为空、`checks['stat']['axis_values']=9`）；
`report['transform']`、provenance 与 `fonts/VF/licenses/` 已核对。校准所需
v0.1.0 基线字体位于 `sources/build-vf/curves/<family>-v0.1.0.ttf`（首次构建可由
既有 `fonts/VF/` 输出自动复制，缺失时显式报错）。

| 项目 | WenKai VF | WenKai Mono VF | WenKai GB VF | WenKai Mono GB VF |
| --- | --- | --- | --- | --- |
| 基础来源 | `lite` + `fulldiff` | `lite` + `fulldiff` + `monolgc` | `gblite` + `fulldiff` | `gblite` + `fulldiff` + `monolgc` |
| 字形数 | 47,368 | 47,481 | 47,310 | 47,423 |
| 非退化几何检查字形 | 47,349 | 47,462 | 47,291 | 47,404 |
| 编码映射数 | 46,948 | 46,968 | 46,948 | 46,968 |
| 文件大小 | 74,453,076 字节 | 74,532,228 字节 | 75,230,128 字节 | 75,302,772 字节 |
| SHA-256 | `e725d9a6facadf75404190013651ed97ef90b66e53bab4db5794e6621a3a0fa6` | `ef62a865e356a4f5a2b9a37ff56ba08097556e6f5ebe65d802d01d4e14e6618c` | `42a65b3b2c00b4996782eb81a638bd013a329e914d168c5e2e5fb8f59535b0ad` | `1a137b53fb6d87a313107d1cc86d32f852b93b943189868bbda5727a55839268` |
| fontc 编译 | 84.7 秒 | 95.6 秒 | 63.7 秒 | 90.2 秒 |
| 输出验证 | 56.2 秒 | 57.3 秒 | 57.0 秒 | 57.1 秒 |
| 完整构建（含基线准备/母版生成与校准/曲线复核） | 2286.5 秒 | 2324.0 秒 | 2292.2 秒 | 2331.3 秒 |
| 100/400/900 全字形几何失败 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| 九位置验证 | 通过 | 通过 | 通过 | 通过 |
| 命名实例校验 | 9/9 通过 | 9/9 通过 | 9/9 通过 | 9/9 通过 |
| `STAT` weight `AxisValue` | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） | 9 条（Regular 400 flags=2） |
| Medium 500 碰撞回退字形 | 16,395 | 16,395 | 16,539 | 16,539 |
| Black 900 碰撞回退字形 | 41,531 | 41,577 | 41,527 | 41,568 |

四家族合计 299,518,204 字节（285.64 MiB），较 v0.1.0 基线 253,304,352 字节
增加 46,213,852 字节（+18.24%）；上游固定输入已更新至 WenKai `b3c80fa`
（fontinfo v1.531）与 WenKai GB `8b36fb7`，仅字体版本/日期元数据变化，字形轮廓
不变；四家族均在生产构建中由 `_validate_compiled`
完成 100–900 九个位置实例化、100/400/900 全字形几何、cmap/UVS/布局/度量/STAT
与 `skia-pathops` 稀疏 `gvar` 等全部校验。

### 分阶段计时（秒）

| 阶段 | WenKai VF | WenKai Mono VF | WenKai GB VF | WenKai Mono GB VF |
| --- | ---: | ---: | ---: | ---: |
| `prepare_base` | 223.828 | 241.75 | 224.359 | 242.719 |
| `collect_base_metrics` | 75.203 | 74.235 | 74.922 | 75.062 |
| `compile`（最终 4 母版编译） | 84.7 | 95.6 | 63.7 | 90.2 |
| `validate` | 56.2 | 57.3 | 57.0 | 57.1 |
| `validate_parts.instantiate` | 136.548 | 141.795 | 139.845 | 142.204 |
| `validate_parts.sample_areas` | 0.015 | 0.0 | 0.016 | 0.015 |
| `validate_parts.full_geometry` | 19.688 | 21.017 | 20.688 | 21.421 |
| 完整构建 elapsed（含母版生成、校准重编译、曲线复核与 provenance） | 2286.5 | 2324.0 | 2292.2 | 2331.3 |

曲线路径的母版准备、碰撞回退、偏移求解/校准与稀疏后复核耗时计入完整构建
`elapsed_seconds`，`generate_masters`/`designspace` 字段在曲线路径保持 0 占位。

### 字形曲线与 v0.1.0 对照

v0.2.0（合入原 v0.2.1 字形方案）在 100/400 与 v0.1.0 保持完全一致，500/700/900
使用新的逐字曲线与笔画碰撞回退：

- Thin 100 / Regular 400 轮廓与 v0.1.0 一致；Bold 700 不生成独立母版，偏移恒为
  `0.6 × Black`，自动继承 Black 的受保护轮廓。
- Medium 500 逐字偏移由固定上游 Medium 墨迹面积比求解（普通/GB：
  `collection > fulldiff`；Mono：`monolgc > collection > fulldiff`；组件展开），
  约束在 `[0.2 × Black, 0.5 × Black]` 与 `hole_floor=0.35`；外轮廓碰撞回退按
  0.85/轮至多 80 轮，并限制在 `0.9 × (0.6 × Black)` 内；相对 v0.1.0 基线完成
  22→2→0 / 22→2→0 / 30→5→1→0 / 30→5→1→0 轮闭环内白校准。
- Black 900 保留 v0.1.0 安全偏移（`min(30, 8 + 108 / 轮廓数)`、字腔 ≥20%），再以
  `skia-pathops` 检测 400 基线不相交而目标偏移相交的外轮廓对，按 0.85/轮递减
  （最多 8 轮、单轮廓缩放下限 0.70、字腔不缩放），平均缩放约 0.825；Bold 700
  继承其结果。四家族稀疏后复核回退 `u22E83`、`u4B1C`、`u608D`（GB/Mono GB 另含
  `u9DBC`），全部 169,475 个受影响字形 × 9 字重严格单调、0 非单调。
- 4 母版编译后稀疏重编码：Black tuple 区间拓宽为 `(0,1,1)`；30,282 / 30,285 /
  30,473 / 30,476 个字形保留 `(0,0.2,0.6)` 的 500 残差 tuple，`gvar` 分别由
  54,490,685 / 54,545,043 / 55,001,280 / 55,048,633 字节压至
  48,515,742 / 48,552,972 / 49,053,230 / 49,085,394 字节。
- 200 字形抽样新增外轮廓重叠面积（v0.1.0 基线 → v0.2.0）：
  - 500：8,591 / 9,470 / 6,561 / 7,775 → 164 / 142 / 184 / 124；
  - 700：290,343 / 311,277 / 276,977 / 318,773 → 90,632 / 100,708 / 80,097 /
    101,765（约 −68%）；
  - 900：1,359,156 / 1,531,289 / 1,374,256 / 1,536,818 → 467,568 / 499,117 /
    450,913 / 532,695（约 −66%）。
- 同 200 抽样墨量中位（相对 400）：500 1.200–1.207、700 1.370–1.378、
  900 1.615–1.632；相对旧版同字重中位 500 1.020–1.023×、700 0.916–0.919×、
  900 0.883–0.887×，同字重笔画粗细波动受控；参考字形 500/400 面积比
  1.149–1.232，`u9B31` 密字 500/700/900 相对旧版为 +4.89% / −10.05% / −13.97%。
- 500 内白比 <0.35/<0.2：WenKai/Mono 55/45（同口径 v0.1.0 基线 57/49），
  GB/Mono GB 46/34（基线 51/39）；新增严重内白塌陷 0。
- 四家族输出体积合计 299,518,204 字节（+18.24%）；WenKai WOFF2 为
  23,877,380 字节（较 v0.1.0 基线 20,038,080 字节 +19.16%，占 TTF 32.1%）。
  逐字形抽样对照见
  `documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf`
  （四家族 × wght 400/500/700/900 × 12 字形，192 组中 84 组变化：500 全部
  48 组变化、700/900 合计 36 组变化、400 全部一致）。

### fontc A/B 验证（2026-12-25）

本节记录 2026-12-25 的 fontc / fontmake A/B 基线：当时尚未加入 STAT `AxisValue`
后处理且未启用并行构建，表中 SHA-256、文件大小与耗时为该历史构建值；v0.2.0
后续合入 4 母版字形曲线后的正式输出见上方实测结果。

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

# 全量构建四个家族（默认曲线路径，自动并行，成功后清理中间产物）
uv run python sources/build_simple_variable.py --clean-work

# 仅构建单家族并限制校验 worker 上限（--jobs 1 强制串行）
uv run python sources/build_simple_variable.py --family wenkai --jobs 2 --clean-work

# 可选 fontmake 回退（先安装 optional extra）
uv sync --extra fontmake
uv run python sources/build_simple_variable.py --compiler fontmake --clean-work

# 兼容对照：临时使用 v0.1.0 的 3 母版 Thin/Regular/Black 旧生成路径
uv run python sources/build_simple_variable.py --legacy-glyphs --family wenkai

# 清理已有中间产物（不重新构建）
uv run python sources/build_simple_variable.py --clean-only

# 生成版本字形差异 PDF（需准备旧版 v0.1.0 附件目录）
uv run python sources/generate_glyph_diff_pdf.py \
  --old-dir <v0.1.0-assets-dir> \
  --new-dir fonts/VF \
  --output documentation/WenKaiVF-v0.1.0-vs-v0.2.0-glyph-diff.pdf

# 单独构建 GB Mono
uv run python sources/build_simple_variable.py --family wenkai-mono-gb

# 回归测试
uv run python -m unittest discover -s tests -v
```
