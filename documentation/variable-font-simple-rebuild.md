# 简化单基础可变文楷重建（WenKai / GB 四家族）

本仓库以单一 Regular 400 轮廓为基础，为 WenKai 与 WenKai GB 各自派生普通版和 Mono 版单轴 `wght` 100–900 可变字体。算法只从固定 Regular 基础轮廓生成 Thin 100 与 Black 900 兼容母版，由默认编译器 `fontc`（可选回退 `fontmake`）插值生成完整可变字体；不复用旧四母版几何、臻楷轮廓或旧端点误差预算。

## 固定输入与仓库布局

- `sources/shared` 是 Git submodule，固定到 `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`（2026-12-24 最新 shared），包含 `lite`、`gblite`、`fulldiff`、`monolgc` 及对应 OpenType 特性文件。
- `sources/fontinfo/` 保存 WenKai 与 GB 固定提交的 fontinfo plist；`licenses/` 保存三份 OFL 文本。来源 URL、提交与文件 SHA-256 记录在 `sources/upstream-inputs.json`。
- 构建入口 `sources/build_simple_variable.py` 支持四个家族键：

| 家族键 | 字体名称 | 基础来源 | 输出 |
| --- | --- | --- | --- |
| `wenkai` | WenKai VF | `lite` + `fulldiff` + `features.fea` | `fonts/VF/WenKaiVF[wght].ttf` |
| `wenkai-mono` | WenKai Mono VF | 上述 + `monolgc` + `features_mono.fea` | `fonts/VF/WenKaiMonoVF[wght].ttf` |
| `wenkai-gb` | WenKai GB VF | `gblite` + `fulldiff` + `features.fea` | `fonts/VF/WenKaiGBVF[wght].ttf` |
| `wenkai-mono-gb` | WenKai Mono GB VF | 上述 + `monolgc` + `features_mono.fea` | `fonts/VF/WenKaiMonoGBVF[wght].ttf` |

- 本仓库为全新本地提交历史，主仓库无远端，原仓库保持不动。

## 方案与实现

- Regular 400 是唯一拓扑来源，保持轮廓不变；全部字形、cmap、布局、字宽与合法空白语义来自该基础。
- Thin 100 与 Black 900 由同一基础轮廓通过确定性、带 miter 限幅的法线笔重变形生成；偏移为 Thin `-15`、Regular `0`、Black `+30` 字体单位，沿 `wght` 轴线性插值并登记九个命名实例：Thin 100、ExtraLight 200、Light 300、Regular 400、Medium 500、SemiBold 600、Bold 700、ExtraBold 800、Black 900。
- Thin 100 对每个非组件字形执行逐字形安全限幅：以基础有向面积的 20% 为下限二分偏移，避免极细符号和中宫塌陷或反向。
- Black 900 对每个非组件字形执行稀疏度/字腔限幅：按轮廓数量限制名义偏移为 `min(30, 8 + 108 / 轮廓数)`，并二分保证每个字腔保留至少 20% 基础面积，避免密集字形笔画粘连。实际逐字偏移保存在机器报告与 provenance。
- 基础 UFO 清理 Glyphs 导出的 `com.github.googlei18n.ufo2ft.*` / `com.schriftgestaltung.*` 元数据，并写入 `com.github.googlei18n.cu2qu.curve_type = quadratic`，避免 Mono 预处理时重写轮廓。
- 每个家族生成 Thin / Regular / Black 三个兼容母版与 designspace。默认使用 Rust 编译器 `fontc 2.0.1`（`--keep-direction --no-production-names`，避免 Mono 字形名被生产名归一化，输出 TrueType 可变 TTF）；可用 `--compiler fontmake` 回退到 `fontmake -o variable --keep-overlaps --keep-direction --check-compatibility --no-production-names`（需先执行 `uv sync --extra fontmake`，并默认优化 `gvar`）。两种编译器都必须通过同一套完整输出校验，并在机器报告/provenance 中记录实际编译器、命令与工具版本。
- 构建前校验 `sources/upstream-inputs.json` 中固定输入的 SHA-256，以及 `sources/shared` 当前提交与固定提交一致；准备、生成、编译、验证各阶段前后重新核对基础输入哈希，防止输入变化。

## 校验范围

`sources/build_simple_variable.py` 在发布前核对：

- 输出仅含 `wght` 轴（100–900，默认 400），`fvar` 恰有九个命名实例且坐标正确。
- 在 100、200、300、400、500、600、700、800、900 九个位置实际实例化，逐一核对完整字形覆盖、cmap、字宽、合法空白和 unitsPerEm；默认 400 核对编译后的 GSUB/GPOS 特性标签覆盖基础 `features.fea` 全部顶层标签。
- 核对 `cmap` format 14 Unicode 变体序列（UVS）：从基础 `public.unicodeVariationSequences` 读取选择子/码位/目标字形，解析编译结果的 DefaultUVS 与 NonDefaultUVS 后逐项比对；当前源与四个输出均为 `FE00`/`FE01` 两个选择子、41 个映射（12 个 default、29 个 non-default），现有输出已在补充校验前独立逐项核对一致，后续构建报告包含 `checks.uvs`。
- 在 100、400、900 端点对全部非退化字形检查有向面积符号与相对基础面积比例；400 接近原基础，100 缩小、900 增大且无反转/塌陷；九个采样位置抽样字形面积随字重严格递增。
- 每个派生字形相对基础字形的轮廓数、点数、点类型、组件、字宽、编码和锚点结构摘要完全一致。
- 主名称字段（family、subfamily、unique ID、full name、PostScript name、WWS/typographic family/subfamily）不含 OFL 保留名称 `霞鹜`、`霞鶩`、`落霞孤鹜`、`落霞孤鶩`、`LXGW`。
- 校验全部通过后才原子替换正式 TTF 并复制全部 `licenses/*.txt` 到 `fonts/VF/licenses/`；失败保留机器报告且不替换已有输出。
- 构建成功后将 provenance、机器报告写入被忽略的 `sources/build-vf/simple/{stem}/provenance.json` 与 `sources/build-vf/reports/simple-{stem}.json`。
- 中间产物清理：默认保留 base/Thin/Black UFO 与 designspace（四家族 `du` 占用约 6.5 GiB）；`--clean-work` 在成功构建后仅删除该家族的这四个中间产物，`--clean-only` 清理指定家族已有中间产物而不重建。清理保留 `provenance.json`、报告与最终 TTF，并将删除路径、释放字节数和错误写入清理记录；失败构建不会触发清理。
- 本文完成构建后已执行 `--clean-only` 清理四家族中间母版与 designspace：共释放 5,496.8 MiB 逻辑文件体积（`du` 占用约 6.5 GiB），四家族报告/ provenance 均记录 `complete=true`，最终四个 TTF 的 SHA-256 复核不变。

## 实测结果（2026-12-25，默认 fontc）

四个家族均在固定 `sources/shared` `7ec49cd9538e205f1f849c9eb747dea8c97ded9f` 上使用默认 `fontc` 完成全量构建并通过全部机器检查（`errors` 均为空）；生成后独立复核了输出 SHA-256、九个命名实例、轴范围、字形/映射数、许可文件哈希以及与 fontmake 基线的 A/B 一致性。

| 项目 | WenKai VF | WenKai Mono VF | WenKai GB VF | WenKai Mono GB VF |
| --- | --- | --- | --- | --- |
| 基础来源 | `lite` + `fulldiff` | `lite` + `fulldiff` + `monolgc` | `gblite` + `fulldiff` | `gblite` + `fulldiff` + `monolgc` |
| 字形数 | 47,368 | 47,481 | 47,310 | 47,423 |
| 非退化几何检查字形 | 47,349 | 47,462 | 47,291 | 47,404 |
| 编码映射数 | 46,948 | 46,968 | 46,948 | 46,968 |
| 文件大小 | 62,993,168 字节（60.07 MiB） | 63,072,640 字节（60.15 MiB） | 63,582,524 字节（60.64 MiB） | 63,655,508 字节（60.71 MiB） |
| SHA-256 | `e323017b4b3f132b315d13de7dc83ab0c65f055677fbfba036d7f5ab8050092b` | `e972bc7b025ef50e3a4a4fe9f623e3a6383e852b5e67aef5f0fe72b424be90b0` | `b979a21d3653b06cea0d18ef320d79421b4f345d9bc60422ef7b70e7fd66f5c6` | `eb2108db74454ef023c77701302ec848b464e1d137fb178139e5a0aa682db753` |
| fontc 编译 | 20.5 秒 | 20.1 秒 | 20.1 秒 | 20.1 秒 |
| 输出验证 | 139.5 秒 | 138.8 秒 | 138.7 秒 | 140.3 秒 |
| 完整构建（准备+母版+编译+验证） | 604.9 秒 | 622.8 秒 | 604.2 秒 | 627.7 秒 |
| 100/400/900 全字形几何失败 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| 九位置验证 | 通过 | 通过 | 通过 | 通过 |
| 命名实例校验 | 9/9 通过 | 9/9 通过 | 9/9 通过 | 9/9 通过 |
| 逐字形限幅（Thin / Black） | 189 / 31,785 | 189 / 31,804 | 160 / 31,925 | 160 / 31,944 |

UVS：四个输出的 `cmap` format 14 均包含 `FE00`/`FE01` 两个变体选择子、共 41 个有效映射（12 default + 29 non-default），与 `public.unicodeVariationSequences` 源、fontmake 基线及 fontc A/B 输出逐项一致。

本次 `sources/shared` 相比旧快照包含 2026-12-20 至 12-24 的 `lite`、`gblite`、`fulldiff` 字形调整；GB 两个家族使用 `gblite` 输入并按 GB fontinfo/OFL 许可构建。四个文件合计约 241.57 MiB，默认 fontc 顺序全量构建约 41.0 分钟（本机 Windows 实测；fontmake 基线为 241.63 MiB / 65.6 分钟）。

- 机器报告：`sources/build-vf/reports/simple-wenkai.json`、`simple-wenkai-mono.json`、`simple-wenkai-gb.json`、`simple-wenkai-mono-gb.json`
- provenance：`sources/build-vf/simple/{wenkai,wenkai-mono,wenkai-gb,wenkai-mono-gb}/provenance.json`
- 四个输出与报告中的 SHA-256、字节数及 `fonts/VF/licenses/` 下三份许可文本哈希均已独立复核一致。

### fontc A/B 验证（2026-12-25）

在相同固定输入、母版与校验流程下，用 `--compiler fontc` 对四个家族执行了完整构建 A/B（`--clean-work`），四个输出均通过同一套完整校验。初次测试发现 fontc 默认生产名重命名会改动 Mono 的连字符字形名（如 `A-cyrillic` → `Acyrillic`），加入 `--no-production-names` 后与 fontmake 字形名保持一致（对应提交 `913894c`）。

| 家族 | fontmake 编译 | fontc 编译 | fontmake 总耗时 | fontc 总耗时 | 文件大小变化（fontc - fontmake） | fontc SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| WenKai VF | 328.5 秒 | 20.5 秒 | 1081.8 秒 | 604.9 秒 | -17,476 字节（62,993,168） | `e323017b4b3f132b315d13de7dc83ab0c65f055677fbfba036d7f5ab8050092b` |
| WenKai Mono VF | 297.4 秒 | 20.1 秒 | 972.7 秒 | 622.8 秒 | -17,536 字节（63,072,640） | `e972bc7b025ef50e3a4a4fe9f623e3a6383e852b5e67aef5f0fe72b424be90b0` |
| WenKai GB VF | 304.7 秒 | 20.1 秒 | 961.4 秒 | 604.2 秒 | -15,580 字节（63,582,524） | `b979a21d3653b06cea0d18ef320d79421b4f345d9bc60422ef7b70e7fd66f5c6` |
| WenKai Mono GB VF | 286.8 秒 | 20.1 秒 | 919.8 秒 | 627.7 秒 | -15,604 字节（63,655,508） | `eb2108db74454ef023c77701302ec848b464e1d137fb178139e5a0aa682db753` |

- 四个 fontc 输出均通过 9 位置实例化、100/400/900 全字形几何（失败 0/0/0）、cmap/字宽/合法空白/特性标签及九个命名实例校验。
- 与 fontmake 输出对比：字形顺序/字形名、cmap、轴与九个实例、主名称、表集合、GSUB/GPOS 特性标签全部一致；报告抽样面积相对差异为 `0.0`；fontc 输出略有缩小（约 15.6–17.5 KB）。
- 四家族总耗时从约 65.6 分钟降至约 41.0 分钟，主要来自编译阶段（四家族合计 1217.4 秒 → 80.8 秒）。
- 验证完成后默认编译器已切换为 `fontc`，正式 `fonts/VF/` 输出提升为 fontc 输出（SHA-256 与上表一致）；`fontmake` 降为可选回退依赖（`uv sync --extra fontmake` + `--compiler fontmake`）。A/B 的 fontc 产物、报告、provenance 与对比 JSON 保存在被忽略的 `sources/build-vf/ab-fontc/`，fontmake 基线产物保存在 `sources/build-vf/ab-fontmake/`。

## 许可与命名

- 四套输出主名称为 `WenKai VF`、`WenKai Mono VF`、`WenKai GB VF`、`WenKai Mono GB VF` 及各自九个命名实例；PostScript 名称不含保留名称。
- 字体内部保留原始 `LXGW` / `Fontworks Inc.` / `Klee` 版权与许可归属字段；构建成功将 `licenses/OFL-WenKai.txt`、`licenses/OFL-WenKaiGB.txt`、`licenses/OFL-shared.txt` 复制到 `fonts/VF/licenses/`。
- 新派生字体未使用臻楷轮廓；GB 家族使用共享仓库的 `gblite` 输入，并按对应 GB fontinfo 与许可构建。

## HTML 展示与测试页

`documentation/variable-font-demo.html` 直接加载四个输出 TTF，提供字重/字号/文字控件、九个命名实例预设、四个家族实时对比、四套九字重采样格和页面自测。实测页面自测 12/12 通过：四个字体面均显示已加载，九字重驱动、四家族文字同步、字号、九个预设按钮、36 个采样格及点击切换全部正常；并在无头 Chrome 中额外验证 600 预设与 800 采样格切换均正确驱动四家族样式。若浏览器因 `file://` 限制拒绝加载字体，在仓库根目录启动：

```bash
python -m http.server 8080 --bind 127.0.0.1
# 打开 http://127.0.0.1:8080/documentation/variable-font-demo.html
```

## 复现命令

```bash
# 首次同步依赖（离线缓存环境可加 --offline）
uv sync

# 全量构建四个家族
uv run python sources/build_simple_variable.py

# 可选 fontmake 回退（先安装 optional extra）
uv sync --extra fontmake
uv run python sources/build_simple_variable.py --compiler fontmake --clean-work

# 构建后自动清理中间产物
uv run python sources/build_simple_variable.py --family wenkai --clean-work

# 清理已有中间产物（不重新构建）
uv run python sources/build_simple_variable.py --clean-only

# 单独构建 GB Mono
uv run python sources/build_simple_variable.py --family wenkai-mono-gb

# 回归测试
uv run python -m unittest discover -s tests -v
```
