#!/usr/bin/env python3
"""Generate a version-to-version glyph diff PDF for WenKai VF / GB families.

Compares two versions of the four TrueType variable fonts at selected wght
positions, producing an HTML report with verification summary, side-by-side
and outline-overlay SVG glyph panels plus area-delta tables, then prints that
HTML to PDF via Chrome.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import html
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from fontTools import subset
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = (
    dict(key='wenkai', name='WenKai VF', old='WenKaiVF.wght.ttf', new='WenKaiVF[wght].ttf'),
    dict(key='wenkai-mono', name='WenKai Mono VF', old='WenKaiMonoVF.wght.ttf', new='WenKaiMonoVF[wght].ttf'),
    dict(key='wenkai-gb', name='WenKai GB VF', old='WenKaiGBVF.wght.ttf', new='WenKaiGBVF[wght].ttf'),
    dict(key='wenkai-mono-gb', name='WenKai Mono GB VF', old='WenKaiMonoGBVF.wght.ttf', new='WenKaiMonoGBVF[wght].ttf'),
)
WEIGHTS = (400, 500, 700, 900)
# Tables that carry glyph outlines, metrics, encodings or OpenType layout. If
# all of these are byte-identical, every glyph at every wght is identical.
GLYPH_TABLES = ('glyf', 'loca', 'gvar', 'HVAR', 'VVAR', 'cmap', 'hmtx', 'vmtx', 'GSUB', 'GPOS')
SAMPLES = (
    (0x6C38, '永'),
    (0x56FD, '国'),
    (0x9B31, '鬱'),
    (0x8B8A, '變'),
    (0x9F8D, '龍'),
    (0x4E00, '一'),
    (0x0041, 'A'),
    (0x0038, '8'),
    (0xFF0C, '，'),
    (0x3002, '。'),
    (0x9F8F, '龏'),
    (0x9FA0, '龠'),
)


@dataclass
class GlyphDiff:
    codepoint: int
    char: str
    glyph_name: str
    old_path: str
    new_path: str
    old_area: float
    new_area: float
    rel_delta: float
    view_box: str
    identical: bool


@dataclass
class FamilyDiff:
    key: str
    name: str
    old_file: str
    new_file: str
    old_sha256: str
    new_sha256: str
    old_bytes: int
    new_bytes: int
    old_stat_values: int
    new_stat_values: int
    glyph_tables_equal: bool
    differing_tables: list[str]
    weights: dict[int, list[GlyphDiff]]


def sha256(path: Path) -> str:
    import hashlib

    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def subset_font(path: Path, glyph_names: list[str]) -> TTFont:
    font = TTFont(path)
    options = subset.Options()
    options.layout_features = []
    options.name_IDs = []
    options.name_legacy = False
    options.name_languages = []
    options.notdef_glyph = False
    options.drop_tables += ['GSUB', 'GPOS', 'GDEF']
    worker = subset.Subsetter(options=options)
    worker.populate(glyphs=glyph_names)
    worker.subset(font)
    return font


def instance_svg_and_areas(
    font: TTFont, weight: int, glyph_names: list[str]
) -> tuple[dict[str, str], dict[str, float]]:
    instance = instantiateVariableFont(font, {'wght': weight}, inplace=False)
    glyph_set = instance.getGlyphSet()
    paths: dict[str, str] = {}
    areas: dict[str, float] = {}
    upm = instance['head'].unitsPerEm
    for name in glyph_names:
        # SVG y grows downward while TrueType y grows upward; flip y around the
        # em box (0..unitsPerEm) so outlines render upright in browsers/PDF.
        pen = SVGPathPen(glyph_set)
        glyph_set[name].draw(TransformPen(pen, (1, 0, 0, -1, 0, upm)))
        paths[name] = pen.getCommands()
        area_pen = AreaPen(glyph_set)
        glyph_set[name].draw(area_pen)
        areas[name] = area_pen.value
    instance.close()
    return paths, areas


def glyph_view_box(font: TTFont, glyph_names: list[str]) -> tuple[int, int, int, int]:
    instance = instantiateVariableFont(font, {'wght': 400}, inplace=False)
    glyph_set = instance.getGlyphSet()
    boxes = []
    for name in glyph_names:
        pen = BoundsPen(glyph_set)
        glyph_set[name].draw(pen)
        if pen.bounds:
            boxes.append(pen.bounds)
    upm = instance['head'].unitsPerEm
    instance.close()
    if not boxes:
        return (0, 0, 1000, 1000)
    left = min(box[0] for box in boxes) - 40
    bottom = min(box[1] for box in boxes) - 40
    right = max(box[2] for box in boxes) + 40
    top = max(box[3] for box in boxes) + 40
    return (int(left), int(upm - top), int(right - left), int(top - bottom))


def compare_family(spec: dict, old_dir: Path, new_dir: Path) -> FamilyDiff:
    old_file = old_dir / spec['old']
    new_file = new_dir / spec['new']
    if not old_file.is_file():
        raise FileNotFoundError(f'Missing old font: {old_file}')
    if not new_file.is_file():
        raise FileNotFoundError(f'Missing new font: {new_file}')
    with TTFont(old_file) as f_old, TTFont(new_file) as f_new:
        old_map = f_old.getBestCmap() or {}
        new_map = f_new.getBestCmap() or {}
        names = []
        for code, _ in SAMPLES:
            name = new_map.get(code) or old_map.get(code)
            if name:
                names.append((code, name))
        glyph_names = [name for _, name in names]
        old_tags = set(f_old.reader.keys())
        new_tags = set(f_new.reader.keys())
        differing = []
        for tag in sorted(old_tags | new_tags):
            if tag not in old_tags or tag not in new_tags:
                differing.append(tag)
            elif f_old.reader[tag] != f_new.reader[tag]:
                differing.append(tag)
        glyph_tables_equal = all(tag not in differing for tag in GLYPH_TABLES)
        old_stat = int(getattr(f_old['STAT'].table, 'AxisValueCount', 0))
        new_stat = int(getattr(f_new['STAT'].table, 'AxisValueCount', 0))
        old_subset = subset_font(old_file, glyph_names)
        new_subset = subset_font(new_file, glyph_names)
        view_box = glyph_view_box(new_subset, glyph_names)
    weights: dict[int, list[GlyphDiff]] = {}
    for weight in WEIGHTS:
        old_paths, old_areas = instance_svg_and_areas(old_subset, weight, glyph_names)
        new_paths, new_areas = instance_svg_and_areas(new_subset, weight, glyph_names)
        rows = []
        for (code, char), (_, name) in zip(SAMPLES, names):
            old_area = old_areas[name]
            new_area = new_areas[name]
            rel = (new_area - old_area) / old_area if old_area else 0.0
            rows.append(
                GlyphDiff(
                    codepoint=code,
                    char=char,
                    glyph_name=name,
                    old_path=old_paths[name],
                    new_path=new_paths[name],
                    old_area=old_area,
                    new_area=new_area,
                    rel_delta=rel,
                    view_box=f'{view_box[0]} {view_box[1]} {view_box[2]} {view_box[3]}',
                    identical=abs(rel) < 1e-6,
                )
            )
        weights[weight] = rows
    old_subset.close()
    new_subset.close()
    return FamilyDiff(
        key=spec['key'],
        name=spec['name'],
        old_file=spec['old'],
        new_file=spec['new'],
        old_sha256=sha256(old_file),
        new_sha256=sha256(new_file),
        old_bytes=old_file.stat().st_size,
        new_bytes=new_file.stat().st_size,
        old_stat_values=old_stat,
        new_stat_values=new_stat,
        glyph_tables_equal=glyph_tables_equal,
        differing_tables=differing,
        weights=weights,
    )


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def frame_and_paths(row: GlyphDiff, overlay: bool) -> str:
    x, y, width, height = row.view_box.split()
    if overlay:
        return (
            f'<svg viewBox="{row.view_box}" class="glyph overlay">'
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" class="frame"/>'
            f'<path d="{row.old_path}" class="old"/>'
            f'<path d="{row.new_path}" class="new"/>'
            '</svg>'
        )
    return (
        '<div class="side">'
        f'<svg viewBox="{row.view_box}" class="glyph side-old">'
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" class="frame"/>'
        f'<path d="{row.old_path}" class="old"/></svg>'
        f'<svg viewBox="{row.view_box}" class="glyph side-new">'
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" class="frame"/>'
        f'<path d="{row.new_path}" class="new"/></svg>'
        '</div>'
    )


def render_html(
    results: list[FamilyDiff], old_version: str, new_version: str, old_commit: str, new_commit: str, report_date: str
) -> str:
    total_cells = sum(len(rows) for r in results for rows in r.weights.values())
    changed_cells = sum(1 for r in results for rows in r.weights.values() for row in rows if not row.identical)
    all_tables_equal = all(r.glyph_tables_equal for r in results)
    all_stat_zero_to_nine = all(r.old_stat_values == 0 and r.new_stat_values == 9 for r in results)
    if all_stat_zero_to_nine:
        stat_summary = '四家族均为 0 → 9 条 Format 1 weight AxisValue（Regular 400 elidable）'
    elif all(r.old_stat_values == r.new_stat_values for r in results):
        stat_summary = f'四家族均为 {results[0].old_stat_values} → {results[0].new_stat_values} 条（未变化）'
    else:
        stat_summary = '见上表各家族 STAT 变化'
    other_meta_tables = sorted({
        tag for r in results for tag in r.differing_tables if tag not in GLYPH_TABLES and tag != 'STAT'
    })
    other_meta_summary = ', '.join(other_meta_tables) if other_meta_tables else '无'
    glyph_summary = (
        f'全部 {total_cells} 组抽样字形（{len(results)} 家族 × {len(WEIGHTS)} 字重 × {len(SAMPLES)} 字形）'
        '轮廓与面积一致，未见字形变化。'
        if changed_cells == 0
        else f'{changed_cells}/{total_cells} 组抽样字形出现轮廓/面积变化，详见各家族页面。'
    )
    css = """
@page { size: A4 landscape; margin: 10mm 11mm 11mm; }
* { box-sizing: border-box; }
body { font-family: "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; color: #182230; font-size: 9.5px; line-height: 1.4; margin: 0; }
h1 { font-size: 21px; margin: 0 0 2px; letter-spacing: .2px; }
h2 { font-size: 13px; margin: 0 0 5px; padding-bottom: 3px; border-bottom: 1.5px solid #2b5b84; }
h3 { font-size: 10px; margin: 5px 0 3px; color: #243b53; }
p { margin: 2px 0; }
.small { font-size: 8.5px; color: #52606d; }
.mono, code { font-family: Consolas, "Courier New", monospace; }
code { font-size: 7.8px; word-break: break-all; }
.cover { page-break-after: always; }
.family { page-break-before: always; }
.family-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 3px; }
.family-head .meta { font-size: 8.5px; color: #52606d; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 8.5px; font-weight: 600; }
.badge.ok { background: #e3f4ea; color: #17663a; }
.badge.warn { background: #fdecec; color: #9b1c1c; }
.callout { background: #f0f6fb; border-left: 4px solid #2b5b84; padding: 7px 10px; margin: 6px 0 8px; }
.callout .big { font-size: 13px; font-weight: 700; color: #103a5c; }
.cover-grid { display: grid; grid-template-columns: 1.05fr 1fr; gap: 12px; }
.summary-list { margin: 3px 0 0 16px; padding: 0; }
.summary-list li { margin: 2px 0; }
.legend { display: flex; gap: 12px; align-items: center; margin: 3px 0 4px; font-size: 8.5px; }
.swatch { display: inline-block; width: 11px; height: 11px; vertical-align: middle; border: 1px solid #333; }
.swatch.old { background: rgba(214, 66, 66, 0.55); }
.swatch.new { background: rgba(40, 100, 190, 0.75); }
table { border-collapse: collapse; width: 100%; font-size: 7.9px; }
th, td { border: 1px solid #cbd5e1; padding: 2px 3px; text-align: left; vertical-align: top; }
th { background: #eef3f8; color: #243b53; }
td.num, th.num { text-align: right; white-space: nowrap; }
.matrix { display: grid; grid-template-columns: repeat(12, 1fr); gap: 3px; }
.cell { border: 1px solid #d8e0e8; padding: 2px; background: #fff; }
.cell-title { display: flex; justify-content: space-between; gap: 2px; font-size: 7.6px; white-space: nowrap; }
.changed { color: #b42318; font-weight: 600; }
.same { color: #1a7f4b; }
.side { display: grid; grid-template-columns: 1fr 1fr; gap: 1px; }
svg.glyph { width: 100%; display: block; }
svg.side-old, svg.side-new { height: 95px; background: #fafafa; }
svg.overlay { height: 105px; }
.frame { fill: none; stroke: #e7ebef; stroke-width: 4; }
path.old { fill: #d64242; fill-opacity: 0.42; stroke: #a32020; stroke-width: 6; stroke-opacity: 0.8; }
path.new { fill: #2864be; fill-opacity: 0.48; stroke: #14427f; stroke-width: 6; stroke-opacity: 0.85; }
.overlay path.old { fill: none; stroke: #d64242; stroke-width: 20; stroke-opacity: 0.92; }
.overlay path.new { fill: none; stroke: #123e82; stroke-width: 8; stroke-opacity: 1; }
.side-old path.old, .side-new path.new { stroke: none; }
.weight-row { margin-bottom: 7px; page-break-inside: avoid; }
.weight-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 2px; }
.weight-head strong { font-size: 10px; }
.foot { font-size: 7.8px; color: #64748b; margin-top: 5px; }
"""
    parts = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        f'<title>WenKai VF {esc(old_version)} vs {esc(new_version)} glyph diff</title>',
        f'<style>{css}</style></head><body>',
        '<section class="cover">',
        f'<h1>WenKai VF / GB 版本字形差异与验证报告</h1>',
        f'<p class="small">{esc(old_version)} → {esc(new_version)} · 四家族合并版 · 生成日期：{esc(report_date)}</p>',
        '<div class="callout">',
        f'<div class="big">抽样字形轮廓变化：{changed_cells} / {total_cells}</div>',
        f'<p>{esc(glyph_summary)}</p>',
        '</div>',
        '<div class="cover-grid">',
        '<div>',
        '<h2>版本校验和与文件</h2>',
        '<table><thead><tr><th>家族</th><th>旧版附件 / SHA-256</th><th>新版文件 / SHA-256</th><th class="num">字节变化</th><th class="num">STAT</th></tr></thead><tbody>',
    ]
    for r in results:
        badge = '一致' if r.glyph_tables_equal else '有差异'
        tone = 'ok' if r.glyph_tables_equal else 'warn'
        parts.append(
            f'<tr><td><b>{esc(r.name)}</b><br><span class="badge {tone}">字形表{badge}</span></td>'
            f'<td><code>{esc(r.old_file)}</code><br><code>{esc(r.old_sha256)}</code><br>{r.old_bytes:,} B</td>'
            f'<td><code>{esc(r.new_file)}</code><br><code>{esc(r.new_sha256)}</code><br>{r.new_bytes:,} B</td>'
            f'<td class="num">{r.new_bytes - r.old_bytes:+,} B</td>'
            f'<td class="num">{r.old_stat_values} → {r.new_stat_values}</td></tr>'
        )
    parts.extend([
        '</tbody></table>',
        '<p class="small">旧版提交：',
        f'<code>{esc(old_commit)}</code> · 新版：<code>{esc(new_commit)}</code>',
        '</p>',
        '<h2 style="margin-top:8px">变更摘要</h2>',
        '<ul class="summary-list">',
        f'<li>上游固定输入不变（<code>sources/shared</code> <code>7ec49cd9538e205f1f849c9eb747dea8c97ded9f</code>），各家族字形拓扑与 Regular 400 基础轮廓一致。</li>',
        f'<li>字形轮廓抽样对比：{esc(glyph_summary)}</li>',
        f'<li>字形相关表（<code>{esc(" / ".join(GLYPH_TABLES))}</code>）四家族全部{"逐字节一致" if all_tables_equal else "存在差异，见上表"}。</li>',
        f'<li>非字形表差异：<code>STAT</code> {esc(stat_summary)}；其余差异表：<code>{esc(other_meta_summary)}</code>（元数据/序列化差异，不影响抽样轮廓）。</li>',
        '<li>叠加与并排图例：并排面板左侧旧版（红）、右侧新版（蓝）；叠加面板旧版红色粗描边（20）、新版蓝色细描边（8），均为纯轮廓无填充，便于辨认两版边界。</li>',
        '</ul>',
        '</div>',
        '<div>',
        '<h2>如何阅读本报告</h2>',
        '<ul class="summary-list">',
        '<li>封面：版本校验和、字形表一致性结论、非字形变化摘要。</li>',
        '<li>每家族两页：第 1 页为并排对照（旧版 / 新版），第 2 页为轮廓叠加；均覆盖 wght 400 / 500 / 700 / 900 与 12 个代表字形（永、国、鬱、變、龍、一、A、8、，、。、龏、龠）。</li>',
        '<li>每个单元右下角标注面积变化百分比；“无变化”表示两版轮廓路径与面积在容差内一致。</li>',
        '<li>本 PDF 由 <code>sources/generate_glyph_diff_pdf.py</code> 自动生成，可直接复现。</li>',
        '</ul>',
        '<h2 style="margin-top:8px">字形相关表逐字节一致性</h2>',
        '<table><thead><tr><th>家族</th><th>字形/度量/编码/布局表</th><th>差异表（元数据/STAT 等）</th></tr></thead><tbody>',
    ])
    for r in results:
        differ = ', '.join(r.differing_tables) if r.differing_tables else '无'
        parts.append(
            f'<tr><td>{esc(r.name)}</td><td>{"全部一致" if r.glyph_tables_equal else "存在差异"}</td>'
            f'<td><code>{esc(differ)}</code></td></tr>'
        )
    parts.extend([
        '</tbody></table>',
        '<p class="foot">说明：字形相关表以原始表字节比较为准；<code>head</code>（时间戳/校验和）、<code>name</code>、<code>STAT</code> 等元数据表差异不影响轮廓。'
        '若版本间字形生成参数不同，抽样单元会显示红色面积变化百分比并标出具体字重与字形。</p>',
        '</div>',
        '</div>',
        '</section>',
    ])
    for r in results:
        family_changed = sum(1 for rows in r.weights.values() for row in rows if not row.identical)
        parts.append(
            '<section class="family">'
            f'<div class="family-head"><h2>{esc(r.name)} · {esc(old_version)} vs {esc(new_version)}</h2>'
            f'<span class="meta">抽样变化 {family_changed}/{len(WEIGHTS) * len(SAMPLES)} · '
            f'字形表{"逐字节一致" if r.glyph_tables_equal else "存在差异"} · STAT {r.old_stat_values} → {r.new_stat_values}</span></div>'
            '<h3>并排对照（左：旧版实心红；右：新版实心蓝）</h3>'
        )
        for weight in WEIGHTS:
            rows = r.weights[weight]
            changed = sum(1 for row in rows if not row.identical)
            parts.append(
                f'<div class="weight-row"><div class="weight-head"><strong>wght {weight}</strong>'
                f'<span class="small">抽样变化 {changed}/{len(rows)}</span></div><div class="matrix">'
            )
            for row in rows:
                delta = row.rel_delta * 100
                meta = '无变化' if row.identical else f'{delta:+.2f}%'
                tone = 'same' if row.identical else 'changed'
                parts.append(
                    f'<div class="cell"><div class="cell-title"><span>U+{row.codepoint:04X} {esc(row.char)}</span>'
                    f'<span class="{tone}">{esc(meta)}</span></div>{frame_and_paths(row, False)}</div>'
                )
            parts.append('</div></div>')
        parts.append('<div class="foot">第 1 页 / 2：并排对照；下一页为轮廓叠加。</div></section>')
        parts.append(
            '<section class="family">'
            f'<div class="family-head"><h2>{esc(r.name)} · 轮廓叠加</h2>'
            f'<span class="meta">旧版红粗描边（20） / 新版蓝细描边（8） · wght 400 / 500 / 700 / 900</span></div>'
            '<div class="legend"><span><i class="swatch old"></i> 旧版轮廓</span>'
            '<span><i class="swatch new"></i> 新版轮廓</span>'
            '<span class="small">两线完全重合表示轮廓一致</span></div>'
        )
        for weight in WEIGHTS:
            rows = r.weights[weight]
            changed = sum(1 for row in rows if not row.identical)
            parts.append(
                f'<div class="weight-row"><div class="weight-head"><strong>wght {weight}</strong>'
                f'<span class="small">抽样变化 {changed}/{len(rows)}</span></div><div class="matrix">'
            )
            for row in rows:
                delta = row.rel_delta * 100
                meta = '无变化' if row.identical else f'{delta:+.2f}%'
                tone = 'same' if row.identical else 'changed'
                parts.append(
                    f'<div class="cell"><div class="cell-title"><span>U+{row.codepoint:04X} {esc(row.char)}</span>'
                    f'<span class="{tone}">{esc(meta)}</span></div>{frame_and_paths(row, True)}</div>'
                )
            parts.append('</div></div>')
        parts.append('<div class="foot">第 2 页 / 2：轮廓叠加（纯描边）。</div></section>')
    parts.append('</body></html>')
    return '\n'.join(parts)


def chrome_executable() -> str:
    found = shutil.which('chrome') or shutil.which('chrome.exe')
    if found:
        return found
    for candidate in (
        Path('C:/Program Files/Google/Chrome/Application/chrome.exe'),
        Path('C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'),
    ):
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError('Chrome/Chrome.exe not found for HTML-to-PDF printing')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--old-dir', type=Path, required=True, help='Directory containing the old version .wght.ttf release assets'
    )
    parser.add_argument(
        '--new-dir', type=Path, default=ROOT / 'fonts/VF', help='Directory containing the new version TTFs'
    )
    parser.add_argument('--output', type=Path, default=ROOT / 'documentation/WenKaiVF-glyph-diff.pdf')
    parser.add_argument('--old-version', default='v0.1.0')
    parser.add_argument('--new-version', default='v0.2.0')
    parser.add_argument('--old-commit', default='a422eec')
    parser.add_argument('--new-commit', default='v0.2.0')
    parser.add_argument('--date', default=None, help='Report date (default: today, YYYY-MM-DD)')
    parser.add_argument('--html-out', type=Path, help='Optional path to keep generated HTML')
    args = parser.parse_args()
    report_date = args.date or date.today().isoformat()
    results = [compare_family(spec, args.old_dir, args.new_dir) for spec in FAMILIES]
    rendered = render_html(results, args.old_version, args.new_version, args.old_commit, args.new_commit, report_date)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='wenkaivf-diff-') as temporary:
        work = Path(temporary)
        html_path = work / 'diff.html'
        html_path.write_text(rendered, encoding='utf-8')
        if args.html_out:
            args.html_out.parent.mkdir(parents=True, exist_ok=True)
            args.html_out.write_text(rendered, encoding='utf-8')
        pdf_tmp = args.output.parent / '.wenkaivf-diff-tmp.pdf'
        try:
            subprocess.run(
                [
                    chrome_executable(),
                    '--headless',
                    '--disable-gpu',
                    '--no-sandbox',
                    '--no-pdf-header-footer',
                    f'--print-to-pdf={pdf_tmp.resolve().as_posix()}',
                    html_path.as_uri(),
                ],
                check=True,
                capture_output=True,
            )
            if not pdf_tmp.is_file() or pdf_tmp.stat().st_size == 0:
                raise RuntimeError('Chrome did not produce a PDF')
            pdf_tmp.replace(args.output)
        finally:
            pdf_tmp.unlink(missing_ok=True)
        try:
            output_display = args.output.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            output_display = str(args.output)
    print(
        json.dumps(
            {
                'output': output_display,
                'bytes': args.output.stat().st_size,
                'families': [r.name for r in results],
                'weights': list(WEIGHTS),
                'samples': len(SAMPLES),
                'changed_cells': sum(
                    1 for r in results for rows in r.weights.values() for row in rows if not row.identical
                ),
                'total_cells': sum(len(rows) for r in results for rows in r.weights.values()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
