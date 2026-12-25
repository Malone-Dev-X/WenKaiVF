# WenKai VF / GB

独立仓库，使用固定的 Regular 400 基础与单一轮廓变形算法，为 WenKai（文楷）与 WenKai GB 分别构建普通版和 Mono 版单轴 TrueType 可变字体。

## 字体家族

| 输出文件 | 字体名称 | 基础来源 |
| --- | --- | --- |
| `fonts/VF/WenKaiVF[wght].ttf` | WenKai VF | `sources/shared/lite` + `fulldiff` |
| `fonts/VF/WenKaiMonoVF[wght].ttf` | WenKai Mono VF | `lite` + `fulldiff` + `monolgc` |
| `fonts/VF/WenKaiGBVF[wght].ttf` | WenKai GB VF | `gblite` + `fulldiff` |
| `fonts/VF/WenKaiMonoGBVF[wght].ttf` | WenKai Mono GB VF | `gblite` + `fulldiff` + `monolgc` |

四个字体均为 `wght` 100–900、默认 400 的 `glyf + gvar` 可变 TTF，具备完整的九个命名实例：Thin 100、ExtraLight 200、Light 300、Regular 400、Medium 500、SemiBold 600、Bold 700、ExtraBold 800、Black 900。

## 固定输入

- `sources/shared` 为 Git submodule，固定到 `7ec49cd9538e205f1f849c9eb747dea8c97ded9f`（2026-12-24 最新 shared）；字形与字集来源仅跟随 lxgw 官方 `LxgwWenKai-shared` 子模块更新，不引入外部字形来源，也不把 Mono 专有字形并入普通/GB 字集。
- `sources/fontinfo/` 与 `licenses/` 保存固定来源的 fontinfo 和 OFL 许可文本；来源 URL、提交与文件 SHA-256 记录在 `sources/upstream-inputs.json`，构建前会校验哈希及 Submodule 提交。
- 本仓库使用全新本地提交历史，没有配置主仓库远端；原仓库及其中历史证据保持不动。

## 构建

依赖与 Python 3.12 由 `pyproject.toml`、`.python-version` 和 `uv.lock` 管理（首次同步需要可用包源，已缓存环境可加 `--offline`）：

```bash
uv sync
uv run python sources/build_simple_variable.py
```

可用 `--family wenkai|wenkai-mono|wenkai-gb|wenkai-mono-gb`（可重复）只构建指定家族。默认编译器为 Rust `fontc`（固定 `fontc==2.0.1`，支持 `--keep-direction --no-production-names`，四家族 A/B 已通过）；`fontmake` 为可选回退，需要先执行 `uv sync --extra fontmake` 再传 `--compiler fontmake`。构建成功前只写临时文件，完成全部校验后才原子替换 `fonts/VF/` 中的 TTF，失败会保留机器报告且不替换已有输出。

默认保留生成的母版与 designspace 供审计（四家族约 6.5 GiB 磁盘占用）；成功构建后自动清理中间产物可加 `--clean-work`，清理已有中间产物（不重新构建）可加 `--clean-only`。两种清理都会保留 `provenance.json`、机器报告和最终输出，并在报告/provenance 中记录清理结果；`--clean-work` 在构建失败时不会清理中间产物。生成字体、母版、机器报告与 provenance 位于被忽略的 `fonts/VF/` 和 `sources/build-vf/`。

回归测试：

```bash
uv run python -m unittest discover -s tests -v
```

## 文档与演示

- 设计、算法、校验和实测结果：[`documentation/variable-font-simple-rebuild.md`](documentation/variable-font-simple-rebuild.md)
- 四家族交互展示与页面自测：[`documentation/variable-font-demo.html`](documentation/variable-font-demo.html)
- 许可文本：`licenses/OFL-WenKai.txt`、`licenses/OFL-WenKaiGB.txt`、`licenses/OFL-shared.txt`

输出主名称不含 OFL 保留名称（霞鹜、霞鶩、落霞孤鹜、落霞孤鶩、LXGW），字体内部保留原始版权与许可归属字段，输出目录同步分发全部许可文本。构建发布前自动校验 `fvar`/`gvar`/`HVAR`/`VVAR`、cmap format 4/12/14（含 UVS）、GSUB/GPOS 脚本与特性结构、横竖排度量、`STAT`/`meta` 及命名/许可字段，详见设计文档的「校验范围」与「特性支持清单」。
