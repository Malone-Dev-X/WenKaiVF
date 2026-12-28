#!/usr/bin/env python3
"""Production glyph-curve helpers for v0.2.0 (default family WenKai):

- Keep Thin 100 / Regular 400 masters identical to v0.1.0. Medium 500 derives
  per-glyph offsets from upstream Medium ink areas with a counter hole floor;
  Black 900 keeps the v0.1.0 safe offsets before collision relaxation. Bold 700
  equals 0.6 * Black, so it inherits the guarded Black contours.
- Compile a 4-master calibration VF (100/400/500/900), then calibrate Medium
  offsets in a closed loop against instantiated 500 outlines so no glyph loses
  counter area relative to v0.1.0 (UFO contour areas alone miss fontc's
  leading-offcurve interpretation).
- Re-encode gvar sparsely: widen the Black tuple region to start at Regular 400
  (linear 400-900 before collision relaxation) and keep only small per-glyph
  500 residual tuples for calibrated glyphs.
- Guard Medium 500 and Black 900 offsets against newly merging outer contours
  with a skia-pathops collision relaxation inspired by LxgwZhenKai's manual
  bold adjustments (thinner strokes / reduced bold amplitude where strokes
  collide); bound Black contour scales from below at 0.70 for consistent stroke
  weight, and clamp Medium against 0.9 * Bold so 500 < 700 <= 900 stays monotone.
- Validate the final VF, check all affected glyphs for strict monotonicity and
  counter ratios, run post-sparse monotone/counter fallbacks, measure
  size/build cost, and render a comparison PNG.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import cast
from xml.etree import ElementTree as ET

import pathops
from fontTools import subset
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.basePen import MissingComponentError
from fontTools.pens.pointPen import PointToSegmentPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_v_a_r import TupleVariation
from fontTools.ufoLib import glifLib
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.varLib.iup import iup_delta
from ufoLib2 import Font

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sources'))
import build_simple_variable as build

ROOT = Path(__file__).resolve().parents[1]
STYLE_WEIGHTS = ((100, 'Thin'), (400, 'Regular'), (500, 'Medium'), (700, 'Bold'), (900, 'Black'))
CHECK_WEIGHTS = (100, 200, 300, 400, 500, 600, 700, 800, 900)
REFERENCE_GLYPHS = (
    'u6C38',
    'u56FD',
    'u9B31',
    'u8B8A',
    'u9F8D',
    'u4E00',
    'A',
    'eight',
    'fullwidthcomma',
    'ideographicfullstop',
)
RENDER_GLYPHS = ('u9B31', 'u8B8A', 'u9F8D', 'u9F8F', 'u9FA0', 'u3106C', 'u30EDE', 'u1F01E', 'u1F021')
MEDIUM_PEAK = 0.20001220703125
RESIDUAL_PEAK = 0.5999755859375
COLLISION_SCALES_VERSION = 1
COLLISION_TOLERANCE = 0.5
COLLISION_SCALE_FACTOR = 0.85
COLLISION_MAX_ITERATIONS = 80
# Keep Black stroke thinning within a bounded band so thick and dense glyphs
# keep a consistent stroke weight within the same named instance.
BLACK_COLLISION_SCALE_FLOOR = 0.7
BLACK_COLLISION_MAX_ITERATIONS = 8
# Keep Medium strictly below Bold 700 after contour relaxation with headroom
# for TTF integer rounding / sparse residual IUP tolerance.
MEDIUM_BOLD_MARGIN = 0.9


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _ArchiveGlyph:
    """Minimal glyph view over raw .glif bytes for component-aware area pens."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def draw(self, pen) -> None:
        glifLib.readGlyphFromString(self.data, None, PointToSegmentPen(pen))


class _ArchiveGlyphSet:
    """Name -> raw .glif mapping supporting recursive components in AreaPen."""

    def __init__(self, glifs: dict[str, bytes]) -> None:
        self.glifs = glifs

    def __getitem__(self, name: str) -> _ArchiveGlyph:
        return _ArchiveGlyph(self.glifs[name])


def parse_upstream_medium_areas(collection: str, needed: set[str], mono: bool = False) -> dict[str, float]:
    """Parse upstream Medium sources for ink areas of needed glyphs.

    Source priority mirrors build._prepare_base: monolgc overrides (Mono only),
    then the family collection, then fulldiff; the first source wins per glyph.
    Component glyphs are resolved through their glyph set so ink areas include
    the composed outlines.
    """
    areas: dict[str, float] = {}
    sources: list[tuple[str, Path]] = []
    if mono:
        sources.append(('monolgc/Medium.ufo', ROOT / 'sources/shared/monolgc/Medium.ufo'))
    sources.extend([
        (f'{collection}/Medium.ufoz', ROOT / 'sources/shared' / collection / 'Medium.ufoz'),
        ('fulldiff/Medium.ufoz', ROOT / 'sources/shared/fulldiff/Medium.ufoz'),
    ])
    for label, source_path in sources:
        if not source_path.exists():
            continue
        started = time.monotonic()
        before = len(areas)
        if source_path.is_dir():
            with Font.open(source_path) as font:
                for name in font.keys():
                    if name not in needed or name in areas:
                        continue
                    glyph = font[name]
                    if not glyph.contours and not glyph.components:
                        continue
                    pen = AreaPen(font)
                    try:
                        glyph.draw(pen)
                    except (ET.ParseError, ValueError, KeyError, MissingComponentError):
                        continue
                    if abs(pen.value) > 1e-6:
                        areas[name] = pen.value
        else:
            with zipfile.ZipFile(source_path) as archive:
                glifs: dict[str, bytes] = {}
                for info in archive.infolist():
                    if not info.filename.endswith('.glif'):
                        continue
                    data = archive.read(info)
                    match = re.search(rb'<glyph\s+name=["\']([^"\']+)["\']', data[:400])
                    if match:
                        glifs[match.group(1).decode('utf-8')] = data
                glyph_set = _ArchiveGlyphSet(glifs)
                for name, data in glifs.items():
                    if name not in needed or name in areas:
                        continue
                    pen = AreaPen(glyph_set)
                    try:
                        _ArchiveGlyph(data).draw(pen)
                    except (ET.ParseError, ValueError, KeyError, MissingComponentError):
                        continue
                    if abs(pen.value) > 1e-6:
                        areas[name] = pen.value
        print(
            f'  upstream {label}: {len(areas) - before} new matched glyphs, {time.monotonic() - started:.1f}s',
            flush=True,
        )
    return areas


def glyph_contour_areas(glyph) -> list[float]:
    return [build._contour_area(contour) for contour in glyph.contours]


def hole_ratio(original_areas: list[float], current_areas: list[float], base_area: float) -> float:
    ratios = []
    for original, current in zip(original_areas, current_areas):
        if original * base_area < 0:
            if current * original <= 0:
                return 0.0
            ratios.append(abs(current) / abs(original))
    return min(ratios, default=2.0)


def unit_displacements(glyph, orientation: int) -> list[list[tuple[float, float]]]:
    """Precompute point displacement vectors for a unit normal offset."""
    result = []
    for contour in glyph.contours:
        points = contour.points
        count = len(points)
        moved = []
        for index, point in enumerate(points):
            previous = points[(index - 1) % count]
            following = points[(index + 1) % count]
            ax, ay = point.x - previous.x, point.y - previous.y
            bx, by = following.x - point.x, following.y - point.y
            length_a = math.hypot(ax, ay)
            length_b = math.hypot(bx, by)
            if count < 2 or length_a == 0 or length_b == 0:
                moved.append((0.0, 0.0))
                continue
            n1x, n1y = -ay / length_a, ax / length_a
            n2x, n2y = -by / length_b, bx / length_b
            sx, sy = n1x + n2x, n1y + n2y
            length = math.hypot(sx, sy)
            if length < 1e-9:
                moved.append((0.0, 0.0))
                continue
            nx, ny = sx / length, sy / length
            dot = nx * n1x + ny * n1y
            scale = 1.0 / max(dot, build.MITER_LIMIT)
            moved.append((orientation * nx * scale, orientation * ny * scale))
        result.append(moved)
    return result


def _measure_offset(
    contours, original, displacement, hole_indices, base_contour_areas, offset: float
) -> tuple[float, float]:
    for contour, coordinates, vectors in zip(contours, original, displacement):
        for point, (x0, y0), (dx, dy) in zip(contour.points, coordinates, vectors):
            point.x = x0 + offset * dx
            point.y = y0 + offset * dy
    areas_now = [build._contour_area(contour) for contour in contours]
    floor = 2.0
    for index in hole_indices:
        original_area = base_contour_areas[index]
        current = areas_now[index]
        if current * original_area <= 0:
            floor = 0.0
            break
        floor = min(floor, abs(current) / abs(original_area))
    return sum(areas_now), floor


def solve_offsets(
    base_path: Path,
    base_metrics: dict,
    black_adjusted: dict[str, float],
    upstream_areas: dict[str, float],
    hole_floor: float,
    min_ratio: float,
    max_ratio: float,
) -> tuple[dict[str, float], dict[str, float], list[str], dict]:
    medium_offsets: dict[str, float] = {}
    bold_offsets: dict[str, float] = {}
    changed: list[str] = []
    examples: dict[str, dict] = {}
    started = time.monotonic()
    with Font.open(base_path) as font:
        for name in font.keys():
            glyph = font[name]
            base_area = base_metrics['areas'].get(name, 0.0)
            d900 = float(black_adjusted.get(name, build.WEIGHT_MASTER_OFFSETS[900]))
            bold_offsets[name] = round(0.6 * d900, 6)
            baseline = min_ratio * d900
            high = min(max_ratio * d900, 0.5 * d900)
            optimize = (
                bool(glyph.contours)
                and abs(base_area) > 1e-6
                and not glyph.components
                and (len(glyph.contours) >= 5 or name in REFERENCE_GLYPHS)
            )
            if not optimize or high <= baseline + 1e-9:
                medium_offsets[name] = round(baseline, 6)
                continue
            upstream = upstream_areas.get(name)
            if not upstream:
                medium_offsets[name] = round(baseline, 6)
                continue
            target_ratio = abs(upstream) / abs(base_area)
            orientation = 1 if base_area < 0 else (-1 if base_area > 0 else base_metrics['default_orientation'])
            contours = glyph.contours
            original = [[(point.x, point.y) for point in contour.points] for contour in contours]
            displacement = unit_displacements(glyph, orientation)
            base_contour_areas = [build._contour_area(contour) for contour in contours]
            hole_indices = [index for index, area in enumerate(base_contour_areas) if area * base_area < 0]

            measure = partial(_measure_offset, contours, original, displacement, hole_indices, base_contour_areas)

            base_total, _ = measure(baseline)
            base_ratio = base_total / base_area
            if target_ratio <= base_ratio + 1e-6:
                medium_offsets[name] = round(baseline, 6)
                continue
            high_total, high_hole = measure(high)
            high_ratio = high_total / base_area
            if high_hole >= hole_floor:
                if target_ratio >= high_ratio:
                    chosen, chosen_hole = high, high_hole
                    chosen_total = high_total
                else:
                    guess = baseline + (high - baseline) * (target_ratio - base_ratio) / (high_ratio - base_ratio)
                    chosen = max(baseline, min(high, guess))
                    for _ in range(3):
                        total_now, hole_now = measure(chosen)
                        if hole_now < hole_floor:
                            chosen = (baseline + chosen) / 2
                            continue
                        ratio_now = total_now / base_area
                        if abs(ratio_now - target_ratio) <= 0.003 * target_ratio:
                            break
                        slope = (ratio_now - base_ratio) / max(chosen - baseline, 1e-9)
                        if slope <= 0:
                            break
                        next_offset = baseline + (target_ratio - base_ratio) / slope
                        chosen = max(baseline, min(high, next_offset))
                    chosen_total, chosen_hole = measure(chosen)
                    if chosen_hole < hole_floor:
                        chosen = baseline
                        chosen_total, chosen_hole = base_total, 2.0
            else:
                low, upper = baseline, high
                for _ in range(7):
                    middle = (low + upper) / 2
                    _, hole_mid = measure(middle)
                    if hole_mid >= hole_floor:
                        low = middle
                    else:
                        upper = middle
                chosen = low
                chosen_total, chosen_hole = measure(chosen)
            chosen = round(chosen, 6)
            medium_offsets[name] = chosen
            if chosen > round(baseline, 6) + 1e-6:
                changed.append(name)
                if len(examples) < 20:
                    examples[name] = {
                        'baseline': round(baseline, 4),
                        'high': round(high, 4),
                        'chosen': chosen,
                        'target_ratio': round(target_ratio, 4),
                        'base_ratio': round(base_ratio, 4),
                        'ratio': round(chosen_total / base_area, 4),
                        'hole': round(chosen_hole, 4),
                    }
    stats = {'optimized_glyphs': len(changed), 'examples': examples}
    if verbose:
        print(
        f'  solved offsets in {time.monotonic() - started:.1f}s: optimized={len(changed)} / {len(medium_offsets)}',
        flush=True,
    )
    return medium_offsets, bold_offsets, changed, stats


def curve_master_worker(
    base_path: str | Path,
    target: str | Path,
    weight: int,
    style: str,
    family_name: str,
    offsets: dict[str, float],
    areas: dict[str, float],
    signatures: dict[str, str],
    default_orientation: int,
    contour_scales: dict[str, list[float]] | None = None,
) -> dict:
    base_path = Path(base_path)
    target = Path(target)
    started = time.monotonic()
    with Font.open(base_path) as font:
        for name in font.keys():
            glyph = font[name]
            if glyph.contours:
                base_area = areas[name]
                orientation = 1 if base_area < 0 else (-1 if base_area > 0 else default_orientation)
                scales = contour_scales.get(name) if contour_scales is not None else None
                if scales is not None and len(scales) == len(glyph.contours):
                    apply_scaled_weight_delta(glyph, offsets[name], orientation, scales)
                else:
                    build._apply_weight_delta(glyph, offsets[name], orientation)
            if build._structure_digest(glyph) != signatures[name]:
                raise ValueError(f'{name} {style}: curve transform changed glyph structure')
        build._set_master_info(font, family_name, style, weight)
        font.save(target, overwrite=True)
    return {'weight': weight, 'style': style, 'path': str(target), 'seconds': round(time.monotonic() - started, 1)}


def contour_path_for_offsets(contour, displacement: list[tuple[float, float]], offset: float) -> pathops.Path:
    """Build a pathops path for a moved quadratic UFO contour."""
    path = pathops.Path()
    point_pen = PointToSegmentPen(path.getPen())
    point_pen.beginPath()
    for point, (dx, dy) in zip(contour.points, displacement):
        point_pen.addPoint((point.x + offset * dx, point.y + offset * dy), segmentType=point.type, smooth=point.smooth)
    point_pen.endPath()
    return path


def path_intersection_area(path_a: pathops.Path, path_b: pathops.Path, tolerance: float) -> float:
    bounds_a = path_a.bounds
    bounds_b = path_b.bounds
    if (
        bounds_a[2] <= bounds_b[0]
        or bounds_b[2] <= bounds_a[0]
        or bounds_a[3] <= bounds_b[1]
        or bounds_b[3] <= bounds_a[1]
    ):
        return 0.0
    result = pathops.op(path_a, path_b, pathops.PathOp.INTERSECTION)
    if result is None:
        return 0.0
    area = abs(result.area)
    return area if area > tolerance else 0.0


def relax_contour_offsets(
    glyph,
    offset: float,
    orientation: int,
    *,
    factor: float = COLLISION_SCALE_FACTOR,
    tolerance: float = COLLISION_TOLERANCE,
    max_iterations: int = COLLISION_MAX_ITERATIONS,
    scale_floor: float = 0.0,
) -> list[float]:
    """Reduce per-stroke offsets when separate outer contours would merge.

    Inspired by LxgwZhenKai's manual bold adjustments (shortening/thinning
    strokes and lowering the bold amplitude where strokes collide): keep each
    contour's normal offset uniform, but shrink the offsets of outer contours
    that would newly intersect other outer contours at the target weight.
    """
    contour_areas = [build._contour_area(contour) for contour in glyph.contours]
    scales = [1.0] * len(contour_areas)
    if offset <= 0 or len(contour_areas) < 2:
        return scales
    net = sum(contour_areas)
    if abs(net) < 1e-9:
        return scales
    sign = 1 if net > 0 else -1
    outer = [
        index for index, area in enumerate(contour_areas) if area * sign > 0 and len(glyph.contours[index].points) >= 2
    ]
    if len(outer) < 2:
        return scales
    displacement = unit_displacements(glyph, orientation)
    base_paths = {index: contour_path_for_offsets(glyph.contours[index], displacement[index], 0.0) for index in outer}
    preexisting: set[tuple[int, int]] = set()
    for position, index in enumerate(outer):
        for other in outer[position + 1 :]:
            if path_intersection_area(base_paths[index], base_paths[other], tolerance) > 0:
                preexisting.add((index, other))
    contour_scales = {index: 1.0 for index in outer}
    paths = {index: contour_path_for_offsets(glyph.contours[index], displacement[index], offset) for index in outer}
    for _ in range(max_iterations):
        collisions = [
            (index, other)
            for position, index in enumerate(outer)
            for other in outer[position + 1 :]
            if (index, other) not in preexisting and path_intersection_area(paths[index], paths[other], tolerance) > 0
        ]
        if not collisions:
            break
        changed: set[int] = set()
        for index, other in collisions:
            for key in (index, other):
                current = contour_scales[key]
                if current <= scale_floor:
                    continue
                updated = max(scale_floor, current * factor)
                if updated < current - 1e-12:
                    contour_scales[key] = updated
                    changed.add(key)
        if not changed:
            break
        for key in changed:
            paths[key] = contour_path_for_offsets(glyph.contours[key], displacement[key], offset * contour_scales[key])
    for index, scale in contour_scales.items():
        scales[index] = scale
    return scales


def apply_scaled_weight_delta(glyph, distance: float, orientation: int, scales: list[float]) -> None:
    if len(scales) != len(glyph.contours):
        build._apply_weight_delta(glyph, distance, orientation)
        return
    if not glyph.contours:
        return
    displacement = unit_displacements(glyph, orientation)
    originals = [[(point.x, point.y) for point in contour.points] for contour in glyph.contours]
    for contour, coordinates, vectors, scale in zip(glyph.contours, originals, displacement, scales):
        scaled_distance = distance * scale
        if scaled_distance == 0:
            continue
        for point, (x, y), (dx, dy) in zip(contour.points, coordinates, vectors):
            point.x = x + scaled_distance * dx
            point.y = y + scaled_distance * dy


def collision_params(max_iterations: int = COLLISION_MAX_ITERATIONS, scale_floor: float = 0.0) -> dict:
    params = {'tolerance': COLLISION_TOLERANCE, 'factor': COLLISION_SCALE_FACTOR, 'max_iterations': max_iterations}
    if scale_floor:
        params['scale_floor'] = scale_floor
    return params


def black_collision_params() -> dict:
    return collision_params(BLACK_COLLISION_MAX_ITERATIONS, BLACK_COLLISION_SCALE_FLOOR)


def offsets_digest(offsets: dict) -> str:
    return hashlib.sha256(json.dumps(offsets, sort_keys=True).encode('utf-8')).hexdigest()[:16]


def contour_scale_cache_current(
    work: Path, cache_name: str = 'curve-medium-scales.json', *, params: dict | None = None
) -> bool:
    cache_path = work / cache_name
    if not cache_path.is_file():
        return False
    try:
        cached = json.loads(cache_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError:
        return False
    expected = collision_params() if params is None else params
    return cached.get('version') == COLLISION_SCALES_VERSION and cached.get('params') == expected


def ensure_scales_for_offsets(
    base_path: Path,
    base_metrics: dict,
    offsets_map: dict[str, float],
    work: Path,
    *,
    cache_name: str,
    cache_label: str,
    baseline_offsets: dict[str, float] | None = None,
    max_iterations: int = COLLISION_MAX_ITERATIONS,
    scale_floor: float = 0.0,
) -> dict[str, list[float]]:
    """Compute and cache per-contour collision scales for a master's glyph offsets."""
    cache_path = work / cache_name
    params = collision_params(max_iterations, scale_floor)
    cached_glyphs: dict[str, dict] = {}
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            cached = {}
        if cached.get('version') == COLLISION_SCALES_VERSION and cached.get('params') == params:
            cached_glyphs = cached.get('glyphs', {})
    scales_by_glyph: dict[str, list[float]] = {}
    stored_glyphs: dict[str, dict] = {}
    computed = 0
    with Font.open(base_path) as font:
        for name in font.keys():
            offset = offsets_map.get(name, 0.0)
            if offset <= 0:
                continue
            if baseline_offsets is not None:
                baseline = round(baseline_offsets.get(name, 0.0) / 3.0, 6)
                if offset <= baseline + 1e-6:
                    continue
            glyph = font[name]
            if not glyph.contours or glyph.components:
                continue
            key_offset = round(offset, 6)
            entry = cached_glyphs.get(name)
            if (
                entry
                and abs(float(entry.get('offset', -1.0)) - key_offset) < 1e-9
                and isinstance(entry.get('scales'), list)
            ):
                scales = [float(scale) for scale in entry['scales']]
            else:
                base_area = base_metrics['areas'].get(name, 0.0)
                orientation = 1 if base_area < 0 else (-1 if base_area > 0 else base_metrics['default_orientation'])
                scales = [
                    round(scale, 6)
                    for scale in relax_contour_offsets(
                        glyph, offset, orientation, max_iterations=max_iterations, scale_floor=scale_floor
                    )
                ]
                computed += 1
            if len(scales) == len(glyph.contours):
                scales_by_glyph[name] = scales
                stored_glyphs[name] = {'offset': key_offset, 'scales': scales}
    cache_path.write_text(
        json.dumps(
            {'version': COLLISION_SCALES_VERSION, 'params': params, 'glyphs': stored_glyphs}, ensure_ascii=False
        ),
        encoding='utf-8',
    )
    if computed:
        print(f'  {cache_label} collision guard computed scales for {computed} glyphs', flush=True)
    return scales_by_glyph


def ensure_contour_scales(
    base_path: Path, base_metrics: dict, medium_offsets: dict[str, float], bold_offsets: dict[str, float], work: Path
) -> dict[str, list[float]]:
    return ensure_scales_for_offsets(
        base_path,
        base_metrics,
        medium_offsets,
        work,
        cache_name='curve-medium-scales.json',
        cache_label='Medium',
        baseline_offsets=bold_offsets,
    )


def ensure_black_scales(
    base_path: Path, base_metrics: dict, black_adjusted: dict[str, float], work: Path
) -> dict[str, list[float]]:
    return ensure_scales_for_offsets(
        base_path,
        base_metrics,
        black_adjusted,
        work,
        cache_name='curve-black-scales.json',
        cache_label='Black',
        max_iterations=BLACK_COLLISION_MAX_ITERATIONS,
        scale_floor=BLACK_COLLISION_SCALE_FLOOR,
    )


def clamp_medium_scales(
    raw_scales: dict[str, list[float]],
    black_scales: dict[str, list[float]],
    medium_offsets: dict[str, float],
    black_adjusted: dict[str, float],
) -> dict[str, list[float]]:
    """Keep pointwise ordering 500 < 700 <= 900 after Black contour relaxation."""
    clamped: dict[str, list[float]] = {}
    for name, scales in raw_scales.items():
        medium_offset = medium_offsets.get(name, 0.0)
        black_offset = black_adjusted.get(name, 0.0)
        black_contour_scales = black_scales.get(name)
        if (
            medium_offset <= 1e-9
            or black_offset <= 0
            or not black_contour_scales
            or len(black_contour_scales) != len(scales)
        ):
            clamped[name] = scales
            continue
        result = []
        for scale, black_scale in zip(scales, black_contour_scales):
            limit = (MEDIUM_BOLD_MARGIN * 0.6 * black_offset * black_scale) / medium_offset
            result.append(min(scale, limit) if limit < scale else scale)
        clamped[name] = result
    return clamped


def summarize_scale_clamp(raw_scales: dict[str, list[float]], clamped_scales: dict[str, list[float]]) -> dict:
    glyphs_clamped = 0
    contours_clamped = 0
    for name, scales in raw_scales.items():
        target = clamped_scales.get(name)
        if target is None or len(target) != len(scales):
            continue
        changed = sum(1 for raw, clamped in zip(scales, target) if clamped < raw - 1e-6)
        if changed:
            glyphs_clamped += 1
            contours_clamped += changed
    return {'glyphs_clamped': glyphs_clamped, 'contours_clamped': contours_clamped}


def summarize_contour_scales(scales_by_glyph: dict[str, list[float]]) -> dict:
    total_contours = 0
    reduced_contours = 0
    relaxed_glyphs = 0
    scale_sum = 0.0
    min_scale = 1.0
    for scales in scales_by_glyph.values():
        if not scales:
            continue
        total_contours += len(scales)
        scale_sum += sum(scales)
        min_scale = min(min_scale, min(scales))
        reduced = sum(1 for scale in scales if scale < 1.0 - 1e-6)
        if reduced:
            relaxed_glyphs += 1
            reduced_contours += reduced
    return {
        'glyphs_checked': len(scales_by_glyph),
        'glyphs_relaxed': relaxed_glyphs,
        'contours_reduced': reduced_contours,
        'min_scale': round(min_scale, 6) if scales_by_glyph else None,
        'mean_scale': round(scale_sum / total_contours, 6) if total_contours else None,
    }


def component_closure(font: TTFont, names: list[str] | set[str]) -> set[str]:
    glyf = font['glyf']
    pending = list(names)
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        if name in seen or name not in glyf:
            continue
        seen.add(name)
        glyph = glyf[name]
        if glyph.isComposite():
            pending.extend(component.glyphName for component in glyph.components)
    return seen


def contour_areas_from_glyph_set(glyph_set, name: str) -> list[float]:
    recorder = RecordingPen()
    glyph_set[name].draw(recorder)
    areas = []
    pen = AreaPen(None)
    for operator, args in recorder.value:
        if operator == 'moveTo':
            pen = AreaPen(None)
        getattr(pen, operator)(*args)
        if operator in ('closePath', 'endPath'):
            areas.append(pen.value)
    return areas


def save_subset(ttf_path: Path, names: list[str], dest: Path) -> None:
    font = TTFont(ttf_path)
    options = subset.Options()
    options.layout_features = []
    options.name_IDs = []
    options.name_legacy = False
    options.name_languages = []
    options.notdef_glyph = False
    options.glyph_names = True
    worker = subset.Subsetter(options=options)
    worker.populate(glyphs=component_closure(font, names))
    worker.subset(font)
    font.save(dest)
    font.close()


def render_sheet(old_ttf: Path, new_ttf: Path, output_png: Path, work: Path) -> None:
    with TTFont(old_ttf) as old_font, TTFont(new_ttf) as new_font:
        old_names = set(old_font.getGlyphOrder())
        new_names = set(new_font.getGlyphOrder())
    glyphs = [name for name in RENDER_GLYPHS if name in old_names and name in new_names]
    if not glyphs:
        return
    for path, tag in ((old_ttf, 'old'), (new_ttf, 'new')):
        save_subset(path, glyphs, work / f'{tag}-subset.ttf')
    rows = []
    for weight in (500, 700, 900):
        html_row = []
        for glyph in glyphs:
            cells = []
            for tag in ('old', 'new'):
                font = TTFont(work / f'{tag}-subset.ttf')
                instance = instantiateVariableFont(font, {'wght': weight}, inplace=False)
                glyph_set = instance.getGlyphSet()
                upm = instance['head'].unitsPerEm
                pen = SVGPathPen(glyph_set)
                glyph_set[glyph].draw(TransformPen(pen, (1, 0, 0, -1, 0, upm)))
                fill = '#555' if tag == 'old' else '#123e82'
                cells.append(
                    f'<div class="g"><b>{tag} {glyph}</b><svg width="150" height="150" viewBox="-50 -150 1100 1100">'
                    f'<rect x="-50" y="-150" width="1100" height="1100" fill="none" stroke="#ddd"/>'
                    f'<path d="{pen.getCommands()}" fill="{fill}"/></svg></div>'
                )
                instance.close()
                font.close()
            html_row.append('<div class="pair">' + ''.join(cells) + '</div>')
        rows.append(
            f'<h3>wght {weight}（左：v0.1.0；右：v0.2.0）</h3><div class="row">'
            + ''.join(html_row)
            + '</div>'
        )
    html = (
        '<!doctype html><meta charset="utf-8"><style>'
        'body{font-family:"Microsoft YaHei",sans-serif;margin:8px}'
        '.row{display:flex;gap:5px;margin-bottom:6px}'
        '.pair{border:1px solid #ddd;padding:2px;display:flex;gap:2px}'
        '.g{display:flex;flex-direction:column;align-items:center;font-size:10px}'
        '</style><h2>v0.1.0 vs v0.1.0 (4-master + sparse residual gvar)</h2>' + ''.join(rows)
    )
    html_path = work / 'curve-render.html'
    html_path.write_text(html, encoding='utf-8')
    chrome = (
        shutil.which('chrome') or shutil.which('chrome.exe') or 'C:/Program Files/Google/Chrome/Application/chrome.exe'
    )
    size = (2400, 1450)
    subprocess.run(
        [
            chrome,
            '--headless',
            '--disable-gpu',
            '--no-sandbox',
            f'--window-size={size[0]},{size[1]}',
            f'--screenshot={output_png.resolve().as_posix()}',
            html_path.as_uri(),
        ],
        check=True,
        capture_output=True,
    )


def contour_areas_by_weight(
    ttf_path: Path, names: list[str], weights: tuple[int, ...], dest: Path
) -> dict[int, dict[str, list[float]]]:
    save_subset(ttf_path, names, dest)
    result: dict[int, dict[str, list[float]]] = {}
    for weight in weights:
        with TTFont(dest) as font:
            instance = instantiateVariableFont(font, {'wght': weight}, inplace=False)
            glyph_set = instance.getGlyphSet()
            result[weight] = {
                name: contour_areas_from_glyph_set(glyph_set, name) for name in names if name in glyph_set
            }
            instance.close()
    return result


def measure_areas_by_weight(
    ttf_path: Path, names: list[str], weights: tuple[int, ...], dest: Path
) -> dict[int, dict[str, float]]:
    save_subset(ttf_path, names, dest)
    result: dict[int, dict[str, float]] = {}
    for weight in weights:
        with TTFont(dest) as font:
            instance = instantiateVariableFont(font, {'wght': weight}, inplace=False)
            glyph_set = instance.getGlyphSet()
            areas = {}
            for name in names:
                if name not in glyph_set:
                    continue
                pen = AreaPen(glyph_set)
                glyph_set[name].draw(pen)
                areas[name] = pen.value
            result[weight] = areas
            instance.close()
    return result


def find_non_monotone(areas_by_weight: dict[int, dict[str, float]], names: list[str]) -> list[tuple[str, list[int]]]:
    out = []
    for name in names:
        if any(name not in areas_by_weight[w] for w in CHECK_WEIGHTS):
            continue
        values = [abs(areas_by_weight[w][name]) for w in CHECK_WEIGHTS]
        if any(values[i] >= values[i + 1] for i in range(len(values) - 1)):
            out.append((name, [round(v) for v in values]))
    return out


def calibrate_medium_offsets(
    medium_offsets: dict[str, float],
    bold_offsets: dict[str, float],
    output_ttf: Path,
    baseline_ttf: Path,
    work: Path,
    affected: list[str],
    rounds: int,
    hole_floor: float,
    rebuild: Callable[[], float],
) -> tuple[list[dict], float]:
    """Closed-loop calibration against compiled 500 outlines.

    UFO contour areas do not always match fontc's compiled outlines (leading
    off-curve points), so enforce the counter floor on instantiated VF glyphs
    by pulling regressed glyphs back toward their v0.1.0-equivalent offset.
    """
    baseline_offsets = {name: round(bold_offsets[name] / 3.0, 6) for name in medium_offsets}
    base_areas = contour_areas_by_weight(baseline_ttf, affected, (400, 500), work / 'curve-base-subset.ttf')
    base_contours = base_areas[400]
    baseline_ratios = {
        name: hole_ratio(base_contours[name], base_areas[500][name], sum(base_contours[name]))
        for name in affected
        if name in base_contours and name in base_areas[500]
    }
    history: list[dict] = []
    last_build_seconds = 0.0
    for round_index in range(rounds + 1):
        curve_areas = contour_areas_by_weight(output_ttf, affected, (500,), work / 'cal-curve-subset.ttf')
        curve_ratios = {
            name: hole_ratio(base_contours[name], curve_areas[500][name], sum(base_contours[name]))
            for name in affected
            if name in base_contours and name in curve_areas[500]
        }
        regressions = {
            name: (baseline_ratios[name], curve_ratios[name])
            for name in baseline_ratios
            if name in curve_ratios
            and curve_ratios[name] < hole_floor
            and curve_ratios[name] < baseline_ratios[name] - 0.05
        }
        history.append({'round': round_index, 'regressions': len(regressions), 'adjusted': 0})
        print(f'[glyph-curves] calibration round {round_index}: {len(regressions)} counter collapses vs v0.1.0', flush=True)
        if not regressions or round_index == rounds:
            break
        for name, (old_ratio, new_ratio) in regressions.items():
            current = medium_offsets[name]
            floor_offset = baseline_offsets[name]
            if current <= floor_offset + 1e-6:
                continue
            desired = max(0.0, min(old_ratio - 0.02, hole_floor + 0.05))
            fraction = (desired - old_ratio) / (new_ratio - old_ratio) if new_ratio < old_ratio - 1e-6 else 0.0
            candidate = floor_offset + max(0.0, min(1.0, fraction)) * (current - floor_offset)
            medium_offsets[name] = round(max(floor_offset, min(current, candidate)), 6)
        history[-1]['adjusted'] = len(regressions)
        last_build_seconds = rebuild()
    return history, last_build_seconds


def sparsify_gvar(ttf_path: Path, changed: set[str], work: Path) -> dict:
    """Re-encode 4-master gvar as Thin/Black plus per-glyph 500 residuals.

    fontc/varLib emit a Medium tuple for every glyph. Bold 700 equals the
    Regular->Black linear interpolation at 700 and needs no master, so for
    simple glyphs widen the Black tuple region to start at the default 400
    (covering 700) and keep only a small residual tuple near 500 for glyphs
    whose calibrated Medium offset differs meaningfully from 0.2 * Black.
    """
    thin_peak = -1.0
    medium_peak = MEDIUM_PEAK
    residual_peak = RESIDUAL_PEAK
    black_peak = 1.0
    counts = {
        'residual_glyphs': 0,
        'dropped_unchanged': 0,
        'dropped_zero': 0,
        'dropped_small': 0,
        'iup_untouched_points': 0,
    }
    bytes_before = ttf_path.stat().st_size
    with TTFont(ttf_path) as font:
        reader = font.reader
        gvar_bytes_before = len(reader['gvar']) if reader is not None else 0
        gvar = font['gvar']
        glyf = font['glyf']
        for name in font.getGlyphOrder():
            variations = gvar.variations.get(name)
            if not variations:
                continue
            thin = medium = black = None
            others = []
            for variation in variations:
                axes = variation.axes.get('wght')
                if not axes or len(axes) != 3:
                    others.append(variation)
                    continue
                peak = axes[1]
                if abs(peak - thin_peak) < 1e-3:
                    thin = variation
                elif abs(peak - medium_peak) < 1e-3:
                    medium = variation
                elif abs(peak - black_peak) < 1e-3:
                    black = variation
                else:
                    others.append(variation)
            new_variations = []
            if thin is not None:
                new_variations.append(thin)
            new_variations.extend(others)
            if black is None or glyf[name].isComposite():
                if medium is not None:
                    new_variations.append(medium)
                if black is not None:
                    new_variations.append(black)
                gvar.variations[name] = new_variations
                continue
            black_coords = black.coordinates
            new_variations.append(TupleVariation({'wght': (0.0, black_peak, black_peak)}, black_coords))
            if medium is not None:
                coords, ends, _ = glyf[name].getCoordinates(glyf)
                original = list(coords) + [(0, 0)] * 4
                medium_full = cast(list[tuple[int, int]], iup_delta(medium.coordinates, original, ends))
                black_full = cast(list[tuple[int, int]], iup_delta(black_coords, original, ends))
                residual = []
                max_delta = 0
                for medium_delta, black_delta in zip(medium_full, black_full):
                    mx, my = medium_delta
                    bx, by = black_delta
                    rx = round(mx - 0.2 * bx)
                    ry = round(my - 0.2 * by)
                    max_delta = max(max_delta, abs(rx), abs(ry))
                    residual.append((rx, ry))
                if name not in changed:
                    counts['dropped_unchanged'] += 1
                elif max_delta == 0:
                    counts['dropped_zero'] += 1
                elif max_delta <= 1:
                    counts['dropped_small'] += 1
                else:
                    residual_variation = TupleVariation({'wght': (0.0, medium_peak, residual_peak)}, residual)
                    residual_variation.optimize(original, ends, tolerance=0.5)
                    counts['iup_untouched_points'] += sum(
                        1 for delta in residual_variation.coordinates if delta is None
                    )
                    new_variations.append(residual_variation)
                    counts['residual_glyphs'] += 1
            gvar.variations[name] = new_variations
        temp_path = work / 'curve-sparse-tmp.ttf'
        font.save(temp_path)
    temp_path.replace(ttf_path)
    with TTFont(ttf_path) as font:
        reader = font.reader
        gvar_bytes_after = len(reader['gvar']) if reader is not None else 0
    return {
        'bytes_before': bytes_before,
        'bytes_after': ttf_path.stat().st_size,
        'gvar_bytes_before': gvar_bytes_before,
        'gvar_bytes_after': gvar_bytes_after,
        **counts,
    }


def drop_residual_variations(ttf_path: Path, names: set[str], work: Path) -> dict:
    """Fall back glyphs to v0.1.0 baseline by removing their 500 residual tuples."""
    removed = 0
    removed_iup = 0
    with TTFont(ttf_path) as font:
        gvar = font['gvar']
        for name in names:
            variations = gvar.variations.get(name)
            if not variations:
                continue
            kept = []
            for variation in variations:
                axes = variation.axes.get('wght')
                peak = axes[1] if axes and len(axes) == 3 else None
                if peak is not None and abs(peak - MEDIUM_PEAK) < 1e-3:
                    removed += 1
                    removed_iup += sum(1 for delta in variation.coordinates if delta is None)
                    continue
                kept.append(variation)
            if len(kept) != len(variations):
                gvar.variations[name] = kept
        temp_path = work / 'curve-fallback-tmp.ttf'
        font.save(temp_path)
    temp_path.replace(ttf_path)
    with TTFont(ttf_path) as font:
        reader = font.reader
        gvar_bytes_after = len(reader['gvar']) if reader is not None else 0
    return {
        'removed': removed,
        'removed_iup': removed_iup,
        'bytes_after': ttf_path.stat().st_size,
        'gvar_bytes_after': gvar_bytes_after,
    }


def measure_counter_regressions(
    output_ttf: Path, baseline_ttf: Path, affected: list[str], work: Path
) -> dict[str, dict]:
    """Compare 500-weight counter ratios of the final VF against v0.1.0."""
    final_base = contour_areas_by_weight(baseline_ttf, affected, (400, 500), work / 'final-baseline-subset.ttf')
    final_curve = contour_areas_by_weight(output_ttf, affected, (500,), work / 'final-curve-subset.ttf')
    base_contours = final_base[400]
    regressions = {}
    for name in affected:
        if name not in base_contours or name not in final_base[500] or name not in final_curve[500]:
            continue
        total = sum(base_contours[name])
        old_ratio = hole_ratio(base_contours[name], final_base[500][name], total)
        new_ratio = hole_ratio(base_contours[name], final_curve[500][name], total)
        if new_ratio < old_ratio - 0.01:
            regressions[name] = {'baseline': round(old_ratio, 4), 'curve': new_ratio}
    return regressions


def build_family_curves(
    root: Path,
    family_key: str,
    *,
    work: Path,
    output: Path,
    verbose: bool = True,
    report: dict | None = None,
    jobs: int | None = None,
    hole_floor: float = 0.35,
    min_ratio: float = 0.2,
    max_ratio: float = 0.5,
    calibration_rounds: int = 3,
    compiler: str = 'fontc',
    base_path: Path | None = None,
    base_metrics: dict | None = None,
) -> dict:
    """Build one v0.2.0 family with upgraded glyph curves into output atomically."""
    from argparse import Namespace
    args = Namespace()
    args.family = family_key
    args.work = work
    args.output_ttf = output
    args.hole_floor = hole_floor
    args.min_ratio = min_ratio
    args.max_ratio = max_ratio
    args.calibration_rounds = calibration_rounds
    report = report if report is not None else {}
    curves_root = root / 'sources/build-vf/curves'
    args.report_json = curves_root / f'{family_key}-report.json'
    args.render_png = curves_root / f'{family_key}-glyph-curves.png'
    started = time.monotonic()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    spec = build.FAMILIES[args.family]
    family_name = spec['family_name']
    family_prefix = spec['family']
    thin_path = work / f'{family_prefix}-Thin.ufo'
    black_path = work / f'{family_prefix}-Black.ufo'
    base_path = base_path or (work / f'{family_prefix}-base-Regular.ufo')
    if not base_path.is_dir():
        if verbose:
            print(f'[glyph-curves] preparing base (family={args.family})', flush=True)
        base_path = build._prepare_base(root, args.family, work)
    base_metrics = base_metrics or build._collect_base_metrics(base_path)
    if verbose:
        print(f'[glyph-curves] base ready: {len(base_metrics["glyph_names"])} glyphs', flush=True)

    black_cache = work / 'curve-black-adjusted.json'
    if thin_path.is_dir() and black_cache.is_file():
        print('[glyph-curves] reusing cached v0.1.0 Thin master and Black offsets', flush=True)
        raw_black_adjusted = json.loads(black_cache.read_text(encoding='utf-8'))
    else:
        print('[glyph-curves] generating v0.1.0 Thin/Black masters', flush=True)
        _, generated = build._generate_masters(root, args.family, work, base_path, base_metrics, jobs=2)
        raw_black_adjusted = generated['Black']['adjusted_offsets']
        black_cache.write_text(json.dumps(raw_black_adjusted, ensure_ascii=False), encoding='utf-8')
    black_default = build.WEIGHT_MASTER_OFFSETS[900]
    black_adjusted = {name: float(raw_black_adjusted.get(name, black_default)) for name in base_metrics['glyph_names']}
    black_scales = ensure_black_scales(base_path, base_metrics, black_adjusted, work)
    black_guard_marker = work / 'curve-black-guard.json'
    black_marker_payload = {
        'version': COLLISION_SCALES_VERSION,
        'params': black_collision_params(),
        'offsets_sha': offsets_digest(black_adjusted),
    }
    black_marker_ok = False
    if black_path.is_dir() and black_guard_marker.is_file():
        try:
            black_marker_ok = json.loads(black_guard_marker.read_text(encoding='utf-8')) == black_marker_payload
        except json.JSONDecodeError:
            black_marker_ok = False
    if black_marker_ok:
        print('[glyph-curves] reusing cached guarded Black master', flush=True)
    else:
        print('[glyph-curves] generating guarded Black master', flush=True)
        curve_master_worker(
            str(base_path),
            str(black_path),
            900,
            'Black',
            family_name,
            black_adjusted,
            base_metrics['areas'],
            base_metrics['signatures'],
            base_metrics['default_orientation'],
            contour_scales=black_scales,
        )
        black_guard_marker.write_text(json.dumps(black_marker_payload, ensure_ascii=False), encoding='utf-8')

    upstream_cache = work / 'curve-upstream-medium.json'
    if upstream_cache.is_file():
        print('[glyph-curves] loading cached upstream Medium areas', flush=True)
        upstream_areas = {k: float(v) for k, v in json.loads(upstream_cache.read_text(encoding='utf-8')).items()}
    else:
        print('[glyph-curves] parsing upstream Medium areas', flush=True)
        upstream_areas = parse_upstream_medium_areas(
            spec['collection'], set(base_metrics['glyph_names']), mono=bool(spec.get('mono'))
        )
        upstream_cache.write_text(json.dumps(upstream_areas, ensure_ascii=False), encoding='utf-8')

    offsets_cache = work / 'curve-offsets.json'
    cache_payload = {'hole_floor': args.hole_floor, 'min_ratio': args.min_ratio, 'max_ratio': args.max_ratio}
    from_cache = False
    cache_valid = False
    cached_calibration = None
    cached_fallback: list[str] = []
    if offsets_cache.is_file():
        cached = json.loads(offsets_cache.read_text(encoding='utf-8'))
        if all(cached.get('params', {}).get(key) == value for key, value in cache_payload.items()):
            print('[glyph-curves] loading cached Medium offsets', flush=True)
            medium_offsets = {k: float(v) for k, v in cached['medium_offsets'].items()}
            bold_offsets = {k: float(v) for k, v in cached['bold_offsets'].items()}
            changed = list(cached['changed'])
            solver_stats = cached['stats']
            if isinstance(cached.get('calibration'), list):
                cached_calibration = cached['calibration']
            if isinstance(cached.get('post_sparse_fallback'), list):
                cached_fallback = [str(name) for name in cached['post_sparse_fallback']]
            cache_valid = cached.get('medium_sha') == offsets_digest(medium_offsets) and cached.get(
                'bold_sha'
            ) == offsets_digest(bold_offsets)
            from_cache = True
        else:
            cached = None
    else:
        cached = None
    if cached is None:
        print('[glyph-curves] solving Medium offsets', flush=True)
        medium_offsets, bold_offsets, changed, solver_stats = solve_offsets(
            base_path, base_metrics, black_adjusted, upstream_areas, args.hole_floor, args.min_ratio, args.max_ratio
        )
        offsets_cache.write_text(
            json.dumps(
                {
                    'params': cache_payload,
                    'medium_offsets': medium_offsets,
                    'bold_offsets': bold_offsets,
                    'medium_sha': offsets_digest(medium_offsets),
                    'bold_sha': offsets_digest(bold_offsets),
                    'changed': changed,
                    'stats': solver_stats,
                },
                ensure_ascii=False,
            ),
            encoding='utf-8',
        )
    medium_path = work / f'{family_prefix}-Medium.ufo'
    designspace = work / f'{args.family}-curves.designspace'
    output_ttf = args.output_ttf.resolve()
    output_ttf.parent.mkdir(parents=True, exist_ok=True)
    baseline = curves_root / f'{args.family}-v0.1.0.ttf'
    timings = {'Medium': 0.0, 'compile': 0.0}
    stat_result: dict = {}

    def generate_medium() -> float:
        started_master = time.monotonic()
        raw_scales = ensure_contour_scales(base_path, base_metrics, medium_offsets, bold_offsets, work)
        contour_scales = clamp_medium_scales(raw_scales, black_scales, medium_offsets, black_adjusted)
        curve_master_worker(
            str(base_path),
            str(medium_path),
            500,
            'Medium',
            family_name,
            medium_offsets,
            base_metrics['areas'],
            base_metrics['signatures'],
            base_metrics['default_orientation'],
            contour_scales=contour_scales,
        )
        return round(time.monotonic() - started_master, 1)

    def compile_vf() -> float:
        masters = sorted(
            [
                (100, 'Thin', thin_path),
                (400, 'Regular', base_path),
                (500, 'Medium', medium_path),
                (900, 'Black', black_path),
            ],
            key=lambda item: item[0],
        )
        build._write_designspace(designspace, family_name, masters)
        print('[glyph-curves] compiling 4-master VF', flush=True)
        started_compile = time.monotonic()
        build._compile_variable(designspace, output_ttf, compiler=compiler)
        seconds = round(time.monotonic() - started_compile, 1)
        stat_started = time.monotonic()
        stat_result.clear()
        stat_result.update(build._add_stat_axis_values(output_ttf))
        stat_result['seconds'] = round(time.monotonic() - stat_started, 3)
        print(f'  compiled {output_ttf.stat().st_size:,} bytes in {seconds}s', flush=True)
        return seconds

    def rebuild_medium() -> float:
        timings['Medium'] = generate_medium()
        timings['compile'] = compile_vf()
        return round(timings['Medium'] + timings['compile'], 1)

    if (
        from_cache
        and cache_valid
        and medium_path.is_dir()
        and black_marker_ok
        and contour_scale_cache_current(work, 'curve-medium-scales.json')
        and contour_scale_cache_current(work, 'curve-black-scales.json', params=black_collision_params())
    ):
        print('[glyph-curves] reusing cached Medium master', flush=True)
    else:
        print('[glyph-curves] generating Medium master', flush=True)
        timings['Medium'] = generate_medium()
        print('  masters:', timings, flush=True)
    timings['compile'] = compile_vf()

    relaxed_black = {name for name, scales in black_scales.items() if any(scale < 1.0 - 1e-6 for scale in scales)}
    affected = sorted(set(changed) | set(REFERENCE_GLYPHS) | relaxed_black)
    preserved_fallback = [
        name
        for name in cached_fallback
        if name in medium_offsets and medium_offsets[name] <= round(bold_offsets[name] / 3.0, 6) + 1e-6
    ]
    fallback_glyphs: list[str] = sorted(preserved_fallback)
    if args.calibration_rounds > 0 and baseline.is_file():
        calibration_history, _ = calibrate_medium_offsets(
            medium_offsets,
            bold_offsets,
            output_ttf,
            baseline,
            work,
            affected,
            args.calibration_rounds,
            args.hole_floor,
            rebuild_medium,
        )
        if len(calibration_history) == 1 and calibration_history[0]['regressions'] == 0 and cached_calibration:
            calibration_history = cached_calibration
        changed = [
            name for name, offset in medium_offsets.items() if offset > round(bold_offsets[name] / 3.0, 6) + 1e-6
        ]
        offsets_cache.write_text(
            json.dumps(
                {
                    'params': cache_payload,
                    'medium_offsets': medium_offsets,
                    'bold_offsets': bold_offsets,
                    'medium_sha': offsets_digest(medium_offsets),
                    'bold_sha': offsets_digest(bold_offsets),
                    'changed': changed,
                    'stats': solver_stats,
                    'calibration': calibration_history,
                    'post_sparse_fallback': fallback_glyphs,
                },
                ensure_ascii=False,
            ),
            encoding='utf-8',
        )
    else:
        calibration_history = []

    changed = [name for name, offset in medium_offsets.items() if offset > round(bold_offsets[name] / 3.0, 6) + 1e-6]
    raw_medium_scales = ensure_contour_scales(base_path, base_metrics, medium_offsets, bold_offsets, work)
    final_scales = clamp_medium_scales(raw_medium_scales, black_scales, medium_offsets, black_adjusted)
    collision_summary = summarize_contour_scales(final_scales)
    black_summary = summarize_contour_scales(black_scales)
    medium_black_clamp = summarize_scale_clamp(raw_medium_scales, final_scales)
    if verbose:
        print('  contour collision guard (Medium):', collision_summary, flush=True)
    if verbose:
        print('  contour collision guard (Black):', black_summary, flush=True)
    if verbose:
        print('  Medium limited by Black guard:', medium_black_clamp, flush=True)
    if verbose:
        print('[glyph-curves] re-encoding gvar into sparse residual form', flush=True)
    sparse_stats = sparsify_gvar(output_ttf, set(changed), work)
    if verbose:
        print('  sparse gvar:', sparse_stats, flush=True)

    counter_regression: dict[str, dict] = {}
    subset_path = work / 'curve-subset.ttf'
    if verbose:
        print('[glyph-curves] checking final sparse monotonicity', flush=True)
    areas_by_weight = measure_areas_by_weight(output_ttf, affected, CHECK_WEIGHTS, subset_path)
    non_monotone = find_non_monotone(areas_by_weight, affected)
    if non_monotone:
        bad_monotone = sorted({name for name, _ in non_monotone})
        print(f'  falling back {len(bad_monotone)} non-monotone glyphs: {bad_monotone[:8]}', flush=True)
        drop = drop_residual_variations(output_ttf, set(bad_monotone), work)
        sparse_stats['residual_glyphs'] -= drop['removed']
        sparse_stats['dropped_unchanged'] += drop['removed']
        sparse_stats['iup_untouched_points'] -= drop['removed_iup']
        sparse_stats['bytes_after'] = drop['bytes_after']
        sparse_stats['gvar_bytes_after'] = drop['gvar_bytes_after']
        for name in bad_monotone:
            medium_offsets[name] = round(bold_offsets[name] / 3.0, 6)
        changed = [name for name in changed if name not in set(bad_monotone)]
        fallback_glyphs = sorted(set(bad_monotone) | set(fallback_glyphs))
        areas_by_weight = measure_areas_by_weight(output_ttf, affected, CHECK_WEIGHTS, subset_path)
        non_monotone = find_non_monotone(areas_by_weight, affected)
        offsets_cache.write_text(
            json.dumps(
                {
                    'params': cache_payload,
                    'medium_offsets': medium_offsets,
                    'bold_offsets': bold_offsets,
                    'medium_sha': offsets_digest(medium_offsets),
                    'bold_sha': offsets_digest(bold_offsets),
                    'changed': changed,
                    'stats': solver_stats,
                    'calibration': calibration_history,
                    'post_sparse_fallback': fallback_glyphs,
                },
                ensure_ascii=False,
            ),
            encoding='utf-8',
        )
        print('  non-monotone after fallback:', len(non_monotone), flush=True)

    if baseline.is_file():
        print('[glyph-curves] checking final sparse 500 counters against v0.1.0', flush=True)
        counter_regression = measure_counter_regressions(output_ttf, baseline, affected, work)
        severe = sorted(
            name
            for name, values in counter_regression.items()
            if values['curve'] < args.hole_floor and values['curve'] < values['baseline'] - 0.05
        )
        if severe:
            print(f'  falling back {len(severe)} glyphs to baseline: {severe[:8]}', flush=True)
            drop = drop_residual_variations(output_ttf, set(severe), work)
            sparse_stats['residual_glyphs'] -= drop['removed']
            sparse_stats['dropped_unchanged'] += drop['removed']
            sparse_stats['iup_untouched_points'] -= drop['removed_iup']
            sparse_stats['bytes_after'] = drop['bytes_after']
            sparse_stats['gvar_bytes_after'] = drop['gvar_bytes_after']
            for name in severe:
                medium_offsets[name] = round(bold_offsets[name] / 3.0, 6)
                counter_regression.pop(name, None)
            changed = [name for name in changed if name not in set(severe)]
            fallback_glyphs = sorted(set(severe) | set(fallback_glyphs))
            areas_by_weight = measure_areas_by_weight(output_ttf, affected, CHECK_WEIGHTS, subset_path)
            non_monotone = find_non_monotone(areas_by_weight, affected)
            offsets_cache.write_text(
                json.dumps(
                    {
                        'params': cache_payload,
                        'medium_offsets': medium_offsets,
                        'bold_offsets': bold_offsets,
                        'medium_sha': offsets_digest(medium_offsets),
                        'bold_sha': offsets_digest(bold_offsets),
                        'changed': changed,
                        'stats': solver_stats,
                        'calibration': calibration_history,
                        'post_sparse_fallback': fallback_glyphs,
                    },
                    ensure_ascii=False,
                ),
                encoding='utf-8',
            )
            print('  sparse gvar after fallback:', sparse_stats, flush=True)

    if verbose:
        print('[glyph-curves] validating compiled VF', flush=True)
    validate_started = time.monotonic()
    build._validate_compiled(output_ttf, base_metrics, report, jobs=jobs)
    validate_seconds = round(time.monotonic() - validate_started, 1)
    if verbose:
        print(f'  validation passed in {validate_seconds}s', flush=True)
    with TTFont(output_ttf) as font:
        reader = font.reader
        gvar_bytes = len(reader['gvar']) if reader is not None else 0
    transform = {
        'method': 'per-glyph-monotone-master-4-v1',
        'offsets': build.WEIGHT_MASTER_OFFSETS,
        'miter_limit': build.MITER_LIMIT,
        'black_base_offset': build.BLACK_BASE_OFFSET,
        'black_contour_budget': build.BLACK_CONTOUR_BUDGET,
        'min_hole_ratio': build.MIN_HOLE_RATIO,
        'min_thin_ratio': build.MIN_THIN_RATIO,
        'medium_weights': [100, 400, 500, 900],
        'sparse_gvar': sparse_stats,
        'contour_collision_guard': collision_summary,
        'black_collision_guard': black_summary,
        'medium_black_limit': medium_black_clamp,
        'calibration': calibration_history,
        'post_sparse_fallback': fallback_glyphs,
        'non_monotone_glyphs': len(non_monotone),
        'counter_regression': {
            'count': len(counter_regression),
            'severe_count': sum(
                1
                for v in counter_regression.values()
                if v['curve'] < args.hole_floor and v['curve'] < v['baseline'] - 0.05
            ),
        },
        'optimized_glyphs': solver_stats['optimized_glyphs'],
    }
    generated = {
        'Regular': dict(
            weight=400,
            style='Regular',
            path=base_path.relative_to(root).as_posix(),
            offset=0.0,
            adjusted_offsets={},
            seconds=0.0,
        ),
        'Thin': dict(weight=100, style='Thin', path=thin_path.relative_to(root).as_posix(), seconds=0.0),
        'Medium': dict(
            weight=500,
            style='Medium',
            path=medium_path.relative_to(root).as_posix(),
            seconds=timings['Medium'],
        ),
        'Black': dict(
            weight=900,
            style='Black',
            path=black_path.relative_to(root).as_posix(),
            adjusted_offsets=black_adjusted,
            seconds=0.0,
        ),
    }
    return {
        'masters': [(100, 'Thin', thin_path), (400, 'Regular', base_path), (500, 'Medium', medium_path), (900, 'Black', black_path)],
        'generated': generated,
        'designspace': designspace,
        'transform': transform,
        'compile_seconds': timings['compile'],
        'validation_seconds': validate_seconds,
        'gvar_bytes': gvar_bytes,
        'stat_postprocess': dict(stat_result),
        'sparse_gvar': sparse_stats,
        'affected_checked': len(affected),
        'post_sparse_fallback': fallback_glyphs,
        'non_monotone_glyphs': len(non_monotone),
        'calibration': calibration_history,
        'contour_collision_guard': collision_summary,
        'black_collision_guard': black_summary,
        'medium_black_limit': medium_black_clamp,
    }
