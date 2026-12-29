"""Build simplified single-base variable WenKai fonts.

Builds WenKai, WenKai Mono, WenKai GB, and WenKai Mono GB from their fixed
Regular 400 source snapshots. Thin 100 / Regular 400 / Medium 500 / Black 900
masters are derived with per-glyph Medium offsets, bounded collision guards and
sparse gvar re-encoding; the selected compiler interpolates the wght axis
100-900 with nine named instances per family. --legacy-glyphs keeps the old
3-master Thin/Regular/Black path for comparison.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
import plistlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from typing import Any
import zipfile

import glyph_curves as curves

from fontTools.designspaceLib import AxisDescriptor, DesignSpaceDocument, InstanceDescriptor, SourceDescriptor
from fontTools.pens.areaPen import AreaPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables
from fontTools.varLib.instancer import instantiateVariableFont
from ufoLib2 import Font
from ufomerge import merge_ufos


ROOT = Path(__file__).resolve().parents[1]
AXIS_MIN = 100
AXIS_DEFAULT = 400
AXIS_MAX = 900
WEIGHT_MASTER_OFFSETS = {100: -15.0, 400: 0.0, 900: 30.0}
NAMED_INSTANCES = (
    (100, 'Thin'),
    (200, 'ExtraLight'),
    (300, 'Light'),
    (400, 'Regular'),
    (500, 'Medium'),
    (600, 'SemiBold'),
    (700, 'Bold'),
    (800, 'ExtraBold'),
    (900, 'Black'),
)
SAMPLE_WEIGHTS = (100, 200, 300, 400, 500, 600, 700, 800, 900)
MITER_LIMIT = 0.5
MIN_THIN_RATIO = 0.2
MIN_HOLE_RATIO = 0.2
BLACK_BASE_OFFSET = 8.0
BLACK_CONTOUR_BUDGET = 108.0
PARALLEL_GLYPH_THRESHOLD = 1000
SAMPLE_CODEPOINTS = (
    0x6C38,  # 永
    0x56FD,  # 国
    0x9B31,  # 鬱
    0x8B8A,  # 變
    0x9F8D,  # 龍
    0x4E00,  # 一
    0x0041,  # A
    0x0038,  # 8
    0xFF0C,  # ，
    0x3002,  # 。
    0x0301,  # combining acute
)
FONTINFO_NAME_IDS = {1, 2, 3, 4, 6, 16, 17, 18, 21, 22, 25}
RESERVED_FONT_NAMES = ('霞鹜', '霞鶩', '落霞孤鹜', '落霞孤鶩', 'LXGW')
PRIMARY_NAME_IDS = {1, 2, 3, 4, 6, 16, 17, 18, 21, 22, 25}
REQUIRED_TABLES = (
    'GSUB',
    'GPOS',
    'HVAR',
    'OS/2',
    'STAT',
    'VVAR',
    'cmap',
    'fvar',
    'gasp',
    'glyf',
    'gvar',
    'head',
    'hhea',
    'hmtx',
    'loca',
    'maxp',
    'name',
    'post',
    'vhea',
    'vmtx',
)
COMPILE_FLAGS = ('--keep-overlaps', '--keep-direction', '--check-compatibility', '--no-production-names')
FONTC_FLAGS = ('--keep-direction', '--no-production-names')
COMPILERS = ('fontmake', 'fontc')
FAMILIES: dict[str, dict[str, Any]] = {
    'wenkai': dict(
        family='LXGWWenKai',
        family_name='WenKai VF',
        stem='wenkai',
        pins='wenkai',
        mono=False,
        collection='lite',
        output_name='WenKaiVF[wght].ttf',
        fontinfo='LXGWWenKai-Regular.plist',
        license='OFL-WenKai.txt',
    ),
    'wenkai-mono': dict(
        family='LXGWWenKaiMono',
        family_name='WenKai Mono VF',
        stem='wenkai-mono',
        pins='wenkai',
        mono=True,
        collection='lite',
        output_name='WenKaiMonoVF[wght].ttf',
        fontinfo='LXGWWenKaiMono-Regular.plist',
        license='OFL-WenKai.txt',
    ),
    'wenkai-gb': dict(
        family='LXGWWenKaiGB',
        family_name='WenKai GB VF',
        stem='wenkai-gb',
        pins='wenkai-gb',
        mono=False,
        collection='gblite',
        output_name='WenKaiGBVF[wght].ttf',
        fontinfo='LXGWWenKaiGB-Regular.plist',
        license='OFL-WenKaiGB.txt',
    ),
    'wenkai-mono-gb': dict(
        family='LXGWWenKaiMonoGB',
        family_name='WenKai Mono GB VF',
        stem='wenkai-mono-gb',
        pins='wenkai-gb',
        mono=True,
        collection='gblite',
        output_name='WenKaiMonoGBVF[wght].ttf',
        fontinfo='LXGWWenKaiMonoGB-Regular.plist',
        license='OFL-WenKaiGB.txt',
    ),
}


def fingerprint(path: Path) -> str:
    path = Path(path)
    if path.is_file():
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
    digest = hashlib.sha256()
    for file in sorted(item for item in path.rglob('*') if item.is_file()):
        digest.update(file.relative_to(path).as_posix().encode('utf-8') + b'\0')
        digest.update(bytes.fromhex(fingerprint(file)))
    return digest.hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    _atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8'))


def _family(root: Path, family_key: str) -> dict[str, Any]:
    spec = FAMILIES[family_key]
    stem = spec['stem']
    return dict(
        **spec,
        key=family_key,
        output=root / 'fonts/VF' / spec['output_name'],
        work=root / 'sources/build-vf/simple' / stem,
        report=root / 'sources/build-vf/reports' / f'simple-{stem}.json',
    )


def _input_paths(root: Path, family_key: str, include_medium: bool = False) -> list[Path]:
    spec = FAMILIES[family_key]
    shared = root / 'sources/shared'
    collection = spec['collection']
    feature_name = 'features_mono.fea' if spec['mono'] else 'features.fea'
    paths = [
        shared / collection / feature_name,
        shared / collection / 'Regular.ufoz',
        shared / 'fulldiff' / 'Regular.ufoz',
        root / 'sources/fontinfo' / spec['fontinfo'],
    ]
    if spec['mono']:
        paths.append(shared / 'monolgc' / 'Regular.ufo')
    if include_medium:
        medium_paths = [shared / collection / 'Medium.ufoz', shared / 'fulldiff' / 'Medium.ufoz']
        if spec['mono']:
            medium_paths.append(shared / 'monolgc' / 'Medium.ufo')
        paths.extend(path for path in medium_paths if path.exists())
    return paths


def _input_hashes(root: Path, paths: list[Path]) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): fingerprint(path) for path in sorted(paths)}


def _style_info(family_name: str, style: str, weight: int) -> dict[str, Any]:
    return dict(
        familyName=family_name,
        styleName=style,
        styleMapFamilyName=family_name if style == 'Regular' else f'{family_name} {style}',
        styleMapStyleName='regular',
        openTypeNamePreferredFamilyName=family_name,
        openTypeNamePreferredSubfamilyName=style,
        openTypeNameCompatibleFullName=f'{family_name} {style}',
        openTypeNameWWSFamilyName=family_name,
        openTypeNameWWSSubfamilyName=style,
        openTypeNameUniqueID=f'{family_name}-{style}-{1}.{0}',
        openTypeOS2WeightClass=weight,
        postscriptFontName=f'{family_name.replace(" ", "")}-{style}',
        postscriptFullName=f'{family_name} {style}',
    )


def _prepare_base(root: Path, family_key: str, work: Path) -> Path:
    """Merge the fixed Regular 400 source for one family."""
    spec = FAMILIES[family_key]
    family = spec['family']
    mono = spec['mono']
    collection = spec['collection']
    shared = root / 'sources/shared'
    base = work / f'{family}-base-Regular.ufo'
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        temporary = Path(temporary)
        for source_collection in (collection, 'fulldiff'):
            with zipfile.ZipFile(shared / source_collection / 'Regular.ufoz') as archive:
                archive.extractall(temporary / source_collection)
        with (
            Font.open(temporary / collection / 'Regular.ufo') as font,
            Font.open(temporary / 'fulldiff' / 'Regular.ufo') as extra,
        ):
            merge_ufos(font, extra, existing_handling='skip', layout_handling='ignore')
            if mono:
                with Font.open(shared / 'monolgc' / 'Regular.ufo') as mono_font:
                    merge_ufos(mono_font, font, existing_handling='skip', layout_handling='ignore')
                    mono_font.save(base, overwrite=True)
            else:
                font.save(base, overwrite=True)
    info_path = root / 'sources/fontinfo' / spec['fontinfo']
    with info_path.open('rb') as stream:
        info = plistlib.load(stream)
    major = info.get('versionMajor', 1)
    minor = info.get('versionMinor', 0)
    family_name = spec['family_name']
    updates = _style_info(family_name, 'Regular', AXIS_DEFAULT)
    updates['openTypeNameUniqueID'] = f'{family_name}-Regular-{major}.{minor}'
    info.update(updates)
    info['openTypeNameRecords'] = [
        record for record in info.get('openTypeNameRecords', []) if record.get('nameID') not in FONTINFO_NAME_IDS
    ]
    with (base / 'fontinfo.plist').open('wb') as stream:
        plistlib.dump(info, stream)
    feature_name = 'features_mono.fea' if mono else 'features.fea'
    (base / 'features.fea').write_bytes((shared / collection / feature_name).read_bytes())
    lib_path = base / 'lib.plist'
    lib = plistlib.loads(lib_path.read_bytes()) if lib_path.is_file() else {}
    for key in list(lib):
        if key.startswith(('com.github.googlei18n.ufo2ft.', 'com.schriftgestaltung.')):
            del lib[key]
    # All source contours are already quadratic; tell fontmake/cu2qu not to
    # reinterpret them as cubic and rewrite masters differently.
    lib['com.github.googlei18n.cu2qu.curve_type'] = 'quadratic'
    with lib_path.open('wb') as stream:
        plistlib.dump(lib, stream)
    return base


def _apply_weight_delta(glyph: Any, distance: float, orientation: int = 1) -> None:
    """Move every point along a clamped miter bisector, keeping topology intact.

    ``orientation`` is +1 for clockwise outer contours (filled area negative),
    and -1 for counter-clockwise outer contours (filled area positive).
    """
    if distance == 0:
        return
    for contour in glyph.contours:
        points = contour.points
        count = len(points)
        if count < 2:
            continue
        moved = []
        for index, point in enumerate(points):
            previous = points[(index - 1) % count]
            following = points[(index + 1) % count]
            ax = point.x - previous.x
            ay = point.y - previous.y
            bx = following.x - point.x
            by = following.y - point.y
            length_a = math.hypot(ax, ay)
            length_b = math.hypot(bx, by)
            if length_a == 0 or length_b == 0:
                moved.append((point.x, point.y))
                continue
            n1x, n1y = -ay / length_a, ax / length_a
            n2x, n2y = -by / length_b, bx / length_b
            sx, sy = n1x + n2x, n1y + n2y
            length = math.hypot(sx, sy)
            if length < 1e-9:
                moved.append((point.x, point.y))
                continue
            nx, ny = sx / length, sy / length
            dot = nx * n1x + ny * n1y
            scale = 1.0 / max(dot, MITER_LIMIT)
            moved.append((point.x + orientation * distance * nx * scale, point.y + orientation * distance * ny * scale))
        for point, (x, y) in zip(points, moved):
            point.x = x
            point.y = y


def _apply_safe_thin_delta(glyph: Any, base_area: float, orientation: int, desired: float) -> float:
    """Clamp per-glyph erosion so thin strokes do not collapse or invert."""
    original = [[(point.x, point.y) for point in contour.points] for contour in glyph.contours]

    def restore() -> None:
        for contour, coordinates in zip(glyph.contours, original):
            for point, (x, y) in zip(contour.points, coordinates):
                point.x = x
                point.y = y

    def area() -> float:
        pen = AreaPen(None)
        glyph.draw(pen)
        return pen.value

    def acceptable(value: float) -> bool:
        return math.isfinite(value) and value * base_area > 0 and abs(value) / abs(base_area) >= MIN_THIN_RATIO

    _apply_weight_delta(glyph, desired, orientation)
    if acceptable(area()):
        return desired
    low, high = desired, 0.0
    for _ in range(12):
        middle = (low + high) / 2
        restore()
        _apply_weight_delta(glyph, middle, orientation)
        if acceptable(area()):
            high = middle
        else:
            low = middle
    restore()
    _apply_weight_delta(glyph, high, orientation)
    if not acceptable(area()):
        restore()
        return 0.0
    return high


def _contour_area(contour: Any) -> float:
    pen = AreaPen(None)
    contour.draw(pen)
    return pen.value


def _apply_safe_black_delta(glyph: Any, base_area: float, orientation: int, desired: float) -> float:
    """Clamp dense glyphs so counters stay open and strokes do not merge into blobs."""
    contour_count = max(len(glyph.contours), 1)
    cap = min(desired, BLACK_BASE_OFFSET + BLACK_CONTOUR_BUDGET / contour_count)
    original = [[(point.x, point.y) for point in contour.points] for contour in glyph.contours]
    base_contour_areas = [_contour_area(contour) for contour in glyph.contours]
    hole_indices = [index for index, area in enumerate(base_contour_areas) if area * base_area < 0]

    def restore() -> None:
        for contour, coordinates in zip(glyph.contours, original):
            for point, (x, y) in zip(contour.points, coordinates):
                point.x = x
                point.y = y

    def acceptable() -> bool:
        for index in hole_indices:
            original_area = base_contour_areas[index]
            current = _contour_area(glyph.contours[index])
            if current * original_area <= 0 or abs(current) / abs(original_area) < MIN_HOLE_RATIO:
                return False
        return True

    _apply_weight_delta(glyph, cap, orientation)
    if acceptable():
        return cap
    low, high = 0.0, cap
    for _ in range(12):
        middle = (low + high) / 2
        restore()
        _apply_weight_delta(glyph, middle, orientation)
        if acceptable():
            low = middle
        else:
            high = middle
    restore()
    _apply_weight_delta(glyph, low, orientation)
    return low


def _structure_digest(glyph: Any) -> str:
    digest = hashlib.sha256()
    digest.update(f'width={glyph.width!r};unicodes={tuple(glyph.unicodes)!r};'.encode())
    digest.update(f'anchors={tuple((anchor.name, anchor.x, anchor.y) for anchor in glyph.anchors)!r};'.encode())
    digest.update(
        f'components={tuple((component.baseGlyph, tuple(component.transformation)) for component in glyph.components)!r};'.encode()
    )
    type_codes = {None: 0, 'move': 1, 'line': 2, 'qcurve': 3, 'curve': 4}
    for contour in glyph.contours:
        digest.update(f'c{len(contour.points)}:'.encode())
        digest.update(bytes(type_codes.get(point.type, 5) for point in contour.points))
    return digest.hexdigest()


def _glyph_area(font: Font, glyph: Any) -> float:
    pen = AreaPen(font)
    glyph.draw(pen)
    return pen.value


def _collect_base_metrics(base_path: Path) -> dict[str, Any]:
    with Font.open(base_path) as font:
        names = list(font.keys())
        signatures = {}
        areas = {}
        widths = {}
        heights = {}
        unicode_map: dict[int, str] = {}
        ambiguous = []
        empty = set()
        contours = 0
        points = 0
        components = 0
        anchors = 0
        default_orientation = None
        for name in names:
            glyph = font[name]
            signatures[name] = _structure_digest(glyph)
            areas[name] = _glyph_area(font, glyph)
            if default_orientation is None and abs(areas[name]) > 1e-6:
                default_orientation = 1 if areas[name] < 0 else -1
            widths[name] = glyph.width
            heights[name] = float(glyph.height or 0)
            if not glyph.contours and not glyph.components:
                empty.add(name)
            contours += len(glyph.contours)
            points += sum(len(contour.points) for contour in glyph.contours)
            components += len(glyph.components)
            anchors += len(glyph.anchors)
            for code in glyph.unicodes:
                if code in unicode_map and unicode_map[code] != name:
                    ambiguous.append(code)
                unicode_map[code] = name
        if ambiguous:
            raise ValueError(f'Base font has ambiguous Unicode mappings: {sorted(set(ambiguous))[:10]}')
        samples = {}
        for code in SAMPLE_CODEPOINTS:
            name = unicode_map.get(code)
            if name is not None:
                samples[code] = name
        raw_uvs = font.lib.get('public.unicodeVariationSequences', {})
        if not isinstance(raw_uvs, dict):
            raise ValueError('Base public.unicodeVariationSequences must be a mapping.')
        uvs: dict[tuple[int, int], str] = {}
        for selector_hex, mapping in raw_uvs.items():
            if not isinstance(mapping, dict):
                raise ValueError(f'UVS selector {selector_hex} must map codepoints to glyph names.')
            selector = int(str(selector_hex), 16)
            for code_hex, glyph_name in mapping.items():
                key = (selector, int(str(code_hex), 16))
                if key in uvs:
                    raise ValueError(f'Duplicate UVS mapping for selector {selector_hex}, codepoint {code_hex}.')
                uvs[key] = str(glyph_name)
        raw_meta = font.lib.get('public.openTypeMeta', {})
        if not isinstance(raw_meta, dict):
            raise ValueError('Base public.openTypeMeta must be a mapping.')
        meta: dict[str, str] = {}
        for key, value in raw_meta.items():
            if isinstance(value, (list, tuple)):
                if len(value) != 1:
                    raise ValueError(f'Base public.openTypeMeta[{key}] must contain one value.')
                meta[str(key)] = str(value[0])
            else:
                meta[str(key)] = str(value)
        info = font.info
        vertical: dict[str, int] = {}
        for output_key, field in (
            ('vhea_ascent', 'openTypeVheaVertTypoAscender'),
            ('vhea_descent', 'openTypeVheaVertTypoDescender'),
            ('vhea_line_gap', 'openTypeVheaVertTypoLineGap'),
            ('hhea_ascent', 'openTypeHheaAscender'),
            ('hhea_descent', 'openTypeHheaDescender'),
            ('hhea_line_gap', 'openTypeHheaLineGap'),
            ('typo_ascent', 'openTypeOS2TypoAscender'),
            ('typo_descent', 'openTypeOS2TypoDescender'),
            ('typo_line_gap', 'openTypeOS2TypoLineGap'),
        ):
            value = getattr(info, field, None)
            if value is not None:
                vertical[output_key] = int(value)
        features_text = (base_path / 'features.fea').read_text(encoding='utf-8')
        active_features = re.sub(r'#[^\n]*', '', features_text)
        scripts = set(re.findall(r'\blanguagesystem\s+([A-Za-z0-9_.]+)\s+', active_features))
        return dict(
            glyph_names=names,
            glyph_set=set(names),
            signatures=signatures,
            areas=areas,
            widths=widths,
            heights=heights,
            unicode_map=unicode_map,
            uvs=uvs,
            meta=meta,
            vertical=vertical,
            scripts=scripts,
            empty=empty,
            contours=contours,
            points=points,
            components=components,
            anchors=anchors,
            default_orientation=default_orientation or 1,
            samples=samples,
            unitsPerEm=font.info.unitsPerEm,
            features=features_text,
        )


def _set_master_info(font: Font, family_name: str, style: str, weight: int) -> None:
    info = font.info
    updates = _style_info(family_name, style, weight)
    major = getattr(info, 'versionMajor', None) or 1
    minor = getattr(info, 'versionMinor', None) or 0
    updates['openTypeNameUniqueID'] = f'{family_name}-{style}-{major}.{minor}'
    for field, value in updates.items():
        setattr(info, field, value)


def _write_designspace(designspace: Path, family_name: str, masters: list[tuple[int, str, Path]]) -> None:
    document = DesignSpaceDocument()
    axis = AxisDescriptor()
    axis.tag = 'wght'
    axis.name = 'Weight'
    axis.minimum = AXIS_MIN
    axis.default = AXIS_DEFAULT
    axis.maximum = AXIS_MAX
    document.addAxis(axis)
    for weight, style, path in masters:
        source = SourceDescriptor()
        source.path = str(path)
        source.name = style
        source.familyName = family_name
        source.styleName = style
        source.location = {'Weight': weight}
        if weight == AXIS_DEFAULT:
            source.copyLib = True
            source.copyGroups = True
            source.copyFeatures = True
            source.copyInfo = True
        document.addSource(source)
    for weight, style in NAMED_INSTANCES:
        instance = InstanceDescriptor()
        instance.familyName = family_name
        instance.styleName = style
        instance.location = {'Weight': weight}
        document.addInstance(instance)
    designspace.parent.mkdir(parents=True, exist_ok=True)
    document.write(designspace)


def _use_parallel(jobs: int | None, glyph_count: int) -> bool:
    if jobs is not None:
        return jobs > 1
    return glyph_count >= PARALLEL_GLYPH_THRESHOLD and (os.cpu_count() or 1) > 1


def _generate_weight_master(
    base_path: str,
    target: str,
    weight: int,
    style: str,
    family_name: str,
    desired: float,
    areas: dict[str, float],
    signatures: dict[str, str],
    default_orientation: int,
) -> dict[str, Any]:
    base_path = Path(base_path)
    target = Path(target)
    started = time.monotonic()
    adjusted = {}
    with Font.open(base_path) as font:
        for name in font.keys():
            glyph = font[name]
            if glyph.contours:
                base_area = areas[name]
                orientation = 1 if base_area < 0 else (-1 if base_area > 0 else default_orientation)
                if weight == 100 and not glyph.components and abs(base_area) > 1e-6:
                    actual = _apply_safe_thin_delta(glyph, base_area, orientation, desired)
                    if abs(actual - desired) > 1e-6:
                        adjusted[name] = round(actual, 6)
                elif weight == 900 and not glyph.components and abs(base_area) > 1e-6:
                    actual = _apply_safe_black_delta(glyph, base_area, orientation, desired)
                    if abs(actual - desired) > 1e-6:
                        adjusted[name] = round(actual, 6)
                else:
                    _apply_weight_delta(glyph, desired, orientation)
            if _structure_digest(glyph) != signatures[name]:
                raise ValueError(f'{name} {style}: weight transform changed glyph structure.')
        _set_master_info(font, family_name, style, weight)
        font.save(target, overwrite=True)
    return dict(
        weight=weight,
        style=style,
        path=str(target),
        offset=desired,
        adjusted_offsets=adjusted,
        seconds=round(time.monotonic() - started, 1),
    )


def _generate_masters(
    root: Path, family_key: str, work: Path, base_path: Path, base_metrics: dict[str, Any], jobs: int | None = None
) -> tuple[list[tuple[int, str, Path]], dict[str, Any]]:
    spec = FAMILIES[family_key]
    family = spec['family']
    family_name = spec['family_name']
    masters: list[tuple[int, str, Path]] = [(AXIS_DEFAULT, 'Regular', base_path)]
    generated: dict[str, Any] = {
        'Regular': dict(
            weight=AXIS_DEFAULT,
            style='Regular',
            path=base_path.relative_to(root).as_posix(),
            offset=0.0,
            adjusted_offsets={},
            seconds=0.0,
        )
    }
    requests = []
    for weight, style in ((100, 'Thin'), (900, 'Black')):
        target = work / f'{family}-{style}.ufo'
        arguments = (
            str(base_path),
            str(target),
            weight,
            style,
            family_name,
            WEIGHT_MASTER_OFFSETS[weight],
            base_metrics['areas'],
            base_metrics['signatures'],
            base_metrics['default_orientation'],
        )
        requests.append((weight, style, target, arguments))
    if _use_parallel(jobs, len(base_metrics['glyph_names'])):
        with ProcessPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(_generate_weight_master, *arguments) for _, _, _, arguments in requests]
            results = [future.result() for future in futures]
    else:
        results = [_generate_weight_master(*arguments) for _, _, _, arguments in requests]
    for (weight, style, target, _), result in zip(requests, results):
        result['path'] = target.relative_to(root).as_posix()
        masters.append((weight, style, target))
        generated[style] = result
    masters.sort()
    return masters, generated


def _fontc_executable() -> str:
    found = shutil.which('fontc')
    if found:
        return found
    script = Path(sys.executable).with_name('fontc.exe' if os.name == 'nt' else 'fontc')
    if script.is_file():
        return str(script)
    raise FileNotFoundError('fontc executable not found; run uv sync or add fontc to PATH.')


def _compile_variable(designspace: Path, output: Path, compiler: str = 'fontc') -> list[str]:
    if compiler == 'fontmake':
        command = [
            sys.executable,
            '-m',
            'fontmake',
            '-m',
            str(designspace),
            '-o',
            'variable',
            '--output-path',
            str(output),
            *COMPILE_FLAGS,
        ]
    elif compiler == 'fontc':
        command = [
            _fontc_executable(),
            str(designspace),
            '-o',
            str(output),
            '-b',
            str(output.parent / 'fontc-build'),
            *FONTC_FLAGS,
        ]
    else:
        raise ValueError(f'Unsupported compiler: {compiler}')
    subprocess.run(command, check=True)
    return command


def _add_stat_axis_values(compiled: Path) -> dict[str, Any]:
    """Create 9 Format 1 wght STAT AxisValue records reusing fvar instance names.

    Raises ValueError when STAT AxisValue records already exist (fail-closed).
    """
    with TTFont(compiled) as font:
        if 'STAT' not in font or 'fvar' not in font:
            missing = [tag for tag in ('STAT', 'fvar') if tag not in font]
            raise ValueError(f'compiled font lacks required tables for STAT AxisValue postprocess: {missing}')
        stat = font['STAT'].table
        name_table = font['name']
        instance_names = {
            instance.coordinates['wght']: instance.subfamilyNameID
            for instance in font['fvar'].instances
            if 'wght' in instance.coordinates
        }
        records = []
        summary_values = []
        for weight, style in NAMED_INSTANCES:
            if weight not in instance_names:
                raise ValueError(f'fvar lacks named instance for wght {weight} ({style})')
            name_id = instance_names[weight]
            flags = 0x0002 if weight == AXIS_DEFAULT else 0
            record = otTables.AxisValue()
            record.Format = 1
            record.AxisIndex = 0
            record.Value = weight
            record.ValueNameID = name_id
            record.Flags = flags
            records.append(record)
            summary_values.append({'weight': weight, 'name': name_table.getDebugName(name_id), 'flags': flags})
        value_array = getattr(stat, 'AxisValueArray', None)
        existing = getattr(value_array, 'AxisValue', None) or []
        existing_count = getattr(stat, 'AxisValueCount', 0) or 0
        if existing or existing_count:
            raise ValueError(
                f'compiled font already has STAT AxisValue records '
                f'(count={existing_count}, records={len(existing)}); refusing to append'
            )
        if value_array is None:
            value_array = otTables.AxisValueArray()
            stat.AxisValueArray = value_array
        value_array.AxisValue = records
        stat.AxisValueCount = len(records)
        font.save(compiled)
    return {'axis_values': stat.AxisValueCount, 'values': summary_values}


def _check_widths_and_cmap(instance: Any, base_metrics: dict[str, Any], label: str, errors: list[str]) -> None:
    glyph_set = instance.getGlyphSet()
    actual_names = set(glyph_set.keys())
    expected_names = base_metrics['glyph_set']
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)[:10]
        extra = sorted(actual_names - expected_names)[:10]
        errors.append(f'{label}: glyph coverage mismatch missing={missing} extra={extra}')
    actual_cmap = instance.getBestCmap() or {}
    if actual_cmap != base_metrics['unicode_map']:
        errors.append(f'{label}: cmap differs from base ({len(actual_cmap)} vs {len(base_metrics["unicode_map"])})')
    hmtx = instance['hmtx']
    mismatched = 0
    for name, width in base_metrics['widths'].items():
        if name not in hmtx.metrics or hmtx[name][0] != round(width):
            mismatched += 1
            if mismatched <= 5:
                errors.append(f'{label}: hmtx width mismatch for {name}')
    if mismatched:
        errors.append(f'{label}: {mismatched} hmtx width mismatches')
    vmtx = instance['vmtx'] if 'vmtx' in instance else None
    if vmtx is None:
        errors.append(f'{label}: vmtx table missing')
    else:
        v_mismatched = 0
        for name, height in base_metrics['heights'].items():
            if name not in vmtx.metrics or vmtx[name][0] != round(height):
                v_mismatched += 1
                if v_mismatched <= 5:
                    errors.append(f'{label}: vmtx height mismatch for {name}')
        if v_mismatched > 5:
            errors.append(f'{label}: {v_mismatched} vmtx height mismatches')
    if instance['head'].unitsPerEm != base_metrics['unitsPerEm']:
        errors.append(f'{label}: unitsPerEm mismatch')
    glyf = instance['glyf']
    for name in sorted(base_metrics['empty']):
        glyph = glyf[name]
        if glyph.numberOfContours != 0:
            errors.append(f'{label}: legal blank {name} gained contours')
            break


def _check_cmap_subtables(font: Any, base_metrics: dict[str, Any], errors: list[str]) -> dict[str, int]:
    expected = base_metrics['unicode_map']
    bmp_expected = {code: name for code, name in expected.items() if code <= 0xFFFF}
    format4 = []
    format12 = []
    format14 = []
    for table in font['cmap'].tables:
        if table.format == 4:
            format4.append(table)
            if table.cmap != bmp_expected:
                errors.append(f'cmap format 4 subtable differs from expected BMP map ({len(table.cmap)} entries)')
        elif table.format == 12:
            format12.append(table)
            if table.cmap != expected:
                errors.append(f'cmap format 12 subtable differs from base map ({len(table.cmap)} entries)')
        elif table.format == 14:
            format14.append(table)
    if not format4:
        errors.append('compiled font lacks cmap format 4 subtable')
    if not format12:
        errors.append('compiled font lacks cmap format 12 subtable')
    if base_metrics.get('uvs') and not format14:
        errors.append('compiled font lacks cmap format 14 UVS subtable')
    return dict(
        format4_tables=len(format4),
        format12_tables=len(format12),
        format14_tables=len(format14),
        bmp_entries=len(bmp_expected),
        unicode_entries=len(expected),
    )


def _check_uvs(font: Any, base_metrics: dict[str, Any], errors: list[str]) -> dict[str, int]:
    best_cmap = font.getBestCmap() or {}
    actual: dict[tuple[int, int], str | None] = {}
    for table in font['cmap'].tables:
        if table.format != 14:
            continue
        for selector, entries in table.uvsDict.items():
            for codepoint, glyph_name in entries:
                actual[(selector, codepoint)] = glyph_name if glyph_name is not None else best_cmap.get(codepoint)
    expected = base_metrics.get('uvs', {})
    if actual != expected:
        missing = sorted(set(expected.items()) - set(actual.items()))[:5]
        extra = sorted(set(actual.items()) - set(expected.items()))[:5]
        errors.append(f'UVS mapping differs from base (missing={missing} extra={extra})')
    return dict(
        selectors=len({selector for selector, _ in expected}),
        mappings=len(expected),
        default_mappings=len({key for key, name in expected.items() if best_cmap.get(key[1]) == name}),
        nondefault_mappings=len({key for key, name in expected.items() if best_cmap.get(key[1]) != name}),
    )


def _check_layout(font: Any, base_metrics: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    active_features = re.sub(r'#[^\n]*', '', base_metrics['features'])
    expected_tags = set(re.findall(r'\bfeature\s+([A-Za-z0-9_.]+)\s*\{', active_features))
    expected_scripts = set(base_metrics.get('scripts', set()))
    actual_tags: set[str] = set()
    summary: dict[str, Any] = {}
    for table_tag in ('GSUB', 'GPOS'):
        if table_tag not in font:
            if expected_tags:
                errors.append(f'compiled font lacks {table_tag} table')
            continue
        table = font[table_tag].table
        feature_records = getattr(getattr(table, 'FeatureList', None), 'FeatureRecord', None) or []
        feature_tags = [record.FeatureTag for record in feature_records]
        actual_tags.update(feature_tags)
        lookup_list = getattr(getattr(table, 'LookupList', None), 'Lookup', None) or []
        for record in feature_records:
            lookup_indices = getattr(record.Feature, 'LookupListIndex', None) or []
            if not lookup_indices:
                errors.append(f'{table_tag} feature {record.FeatureTag} has no lookups')
            for lookup_index in lookup_indices:
                if lookup_index < 0 or lookup_index >= len(lookup_list):
                    errors.append(f'{table_tag} feature {record.FeatureTag} references invalid lookup {lookup_index}')
        for lookup_index, lookup in enumerate(lookup_list):
            if not getattr(lookup, 'SubTable', None):
                errors.append(f'{table_tag} lookup {lookup_index} has no subtables')
        script_records = getattr(getattr(table, 'ScriptList', None), 'ScriptRecord', None) or []
        script_tags = {record.ScriptTag for record in script_records}
        missing_scripts = sorted(expected_scripts - script_tags)
        unexpected_scripts = sorted(script_tags - expected_scripts)
        if missing_scripts:
            errors.append(f'{table_tag} missing scripts: {missing_scripts}')
        if unexpected_scripts:
            errors.append(f'{table_tag} has unexpected scripts: {unexpected_scripts}')
        accessible_tags: set[str] = set()
        for script_record in script_records:
            script = script_record.Script
            lang_systems = []
            if getattr(script, 'DefaultLangSys', None) is not None:
                lang_systems.append(script.DefaultLangSys)
            for lang_record in getattr(script, 'LangSysRecord', None) or []:
                lang_systems.append(lang_record.LangSys)
            for lang_system in lang_systems:
                for feature_index in getattr(lang_system, 'FeatureIndex', None) or []:
                    if feature_index < 0 or feature_index >= len(feature_records):
                        errors.append(
                            f'{table_tag} script {script_record.ScriptTag} references invalid feature {feature_index}'
                        )
                    else:
                        accessible_tags.add(feature_records[feature_index].FeatureTag)
        unattached = sorted(set(feature_tags) - accessible_tags)
        if unattached:
            errors.append(f'{table_tag} features not reachable from any script: {unattached}')
        summary[table_tag] = dict(
            scripts=sorted(script_tags),
            unexpected_scripts=unexpected_scripts,
            features=sorted(feature_tags),
            lookup_count=len(lookup_list),
            lookup_types=sorted({lookup.LookupType for lookup in lookup_list}),
        )
    missing_tags = sorted(expected_tags - actual_tags)
    unexpected_tags = sorted(actual_tags - expected_tags)
    if missing_tags:
        errors.append(f'compiled layout features missing from GSUB/GPOS: {missing_tags}')
    if unexpected_tags:
        errors.append(f'compiled layout has unexpected features: {unexpected_tags}')
    summary['expected_scripts'] = sorted(expected_scripts)
    summary['expected_features'] = sorted(expected_tags)
    summary['unexpected_features'] = unexpected_tags
    return summary


def _check_meta(font: Any, base_metrics: dict[str, Any], errors: list[str]) -> dict[str, str]:
    expected = base_metrics.get('meta', {})
    actual: dict[str, str] = {}
    if 'meta' in font:
        for key, value in font['meta'].data.items():
            if isinstance(value, bytes):
                actual[str(key)] = value.decode('utf-8')
            else:
                actual[str(key)] = str(value)
    if actual != expected:
        errors.append(f'meta table differs from base: expected {expected}, got {actual}')
    return actual


def _check_vertical(font: Any, base_metrics: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    expected = base_metrics.get('vertical', {})
    vhea_values: dict[str, int] = {}
    if 'vhea' in font:
        vhea = font['vhea']
        vhea_values = dict(vhea_ascent=vhea.ascent, vhea_descent=vhea.descent, vhea_line_gap=vhea.lineGap)
        for key, value in vhea_values.items():
            if key in expected and expected[key] != value:
                errors.append(f'{key} mismatch: expected {expected[key]}, got {value}')
    else:
        errors.append('compiled font lacks vhea table')
    summary['vhea'] = vhea_values
    hhea_values: dict[str, int] = {}
    if 'hhea' in font:
        hhea = font['hhea']
        hhea_values = dict(hhea_ascent=hhea.ascent, hhea_descent=hhea.descent, hhea_line_gap=hhea.lineGap)
        for key, value in hhea_values.items():
            if key in expected and expected[key] != value:
                errors.append(f'{key} mismatch: expected {expected[key]}, got {value}')
    summary['hhea'] = hhea_values
    if 'OS/2' in font:
        os2 = font['OS/2']
        typo_values = dict(
            typo_ascent=os2.sTypoAscender, typo_descent=os2.sTypoDescender, typo_line_gap=os2.sTypoLineGap
        )
        for key, value in typo_values.items():
            if key in expected and expected[key] != value:
                errors.append(f'{key} mismatch: expected {expected[key]}, got {value}')
        summary['typo'] = typo_values
        if os2.usWeightClass != AXIS_DEFAULT:
            errors.append(f'default OS/2 weight class mismatch: {os2.usWeightClass}')
    vmtx = font['vmtx'] if 'vmtx' in font else None
    if vmtx is None:
        errors.append('compiled font lacks vmtx table')
    else:
        if set(vmtx.metrics) != base_metrics['glyph_set']:
            errors.append('vmtx glyph coverage differs from base')
        mismatched = 0
        for name, height in base_metrics['heights'].items():
            if name not in vmtx.metrics or vmtx[name][0] != round(height):
                mismatched += 1
                if mismatched <= 5:
                    errors.append(f'vmtx advance mismatch for {name}')
        if mismatched > 5:
            errors.append(f'{mismatched} vmtx advance mismatches')
        summary['vmtx_entries'] = len(vmtx.metrics)
        summary['vmtx_mismatches'] = mismatched
    return summary


def _check_stat(font: Any, errors: list[str]) -> dict[str, Any]:
    if 'STAT' not in font:
        errors.append('compiled font lacks STAT table')
        return {}
    stat = font['STAT'].table
    design_axes = getattr(getattr(stat, 'DesignAxisRecord', None), 'Axis', None) or []
    axis_tags = [axis.AxisTag for axis in design_axes]
    fvar_tags = [axis.axisTag for axis in font['fvar'].axes]
    if axis_tags != fvar_tags:
        errors.append(f'STAT axis tags {axis_tags} differ from fvar axes {fvar_tags}')
    name_table = font['name']
    for axis in design_axes:
        if not name_table.getDebugName(axis.AxisNameID):
            errors.append(f'STAT axis nameID {axis.AxisNameID} does not resolve')
    count = getattr(stat, 'AxisValueCount', 0)
    records = getattr(getattr(stat, 'AxisValueArray', None), 'AxisValue', None) or []
    if len(records) != count:
        errors.append(f'STAT AxisValue count mismatch: header {count}, records {len(records)}')
    expected_weights = {weight: style for weight, style in NAMED_INSTANCES}
    values: dict[int | float, dict[str, Any]] = {}
    duplicates = set()
    for record in records:
        record_format = getattr(record, 'Format', None)
        if record_format != 1:
            errors.append(f'STAT AxisValue coordinates unsupported format {record_format}')
            continue
        axis_index = getattr(record, 'AxisIndex', None)
        if axis_index != 0:
            errors.append(f'STAT AxisValue coordinates AxisIndex {axis_index} is not 0')
        coordinate = getattr(record, 'Value', None)
        if not isinstance(coordinate, (int, float)):
            errors.append(f'STAT AxisValue coordinates invalid value {coordinate!r}')
            continue
        if float(coordinate).is_integer():
            coordinate = int(coordinate)
        if coordinate in values:
            duplicates.add(coordinate)
        name_id = getattr(record, 'ValueNameID', None)
        values[coordinate] = {
            'name': name_table.getDebugName(name_id) if name_id is not None else None,
            'flags': getattr(record, 'Flags', 0) or 0,
        }
    if duplicates:
        errors.append(f'STAT AxisValue coordinates duplicated: {sorted(duplicates)}')
    expected_coordinates = set(expected_weights)
    actual_coordinates = set(values)
    if actual_coordinates != expected_coordinates:
        missing = sorted(expected_coordinates - actual_coordinates)
        extra = sorted(actual_coordinates - expected_coordinates, key=repr)
        errors.append(f'STAT AxisValue coordinates differ: missing={missing} unexpected={extra}')
    for coordinate, style in expected_weights.items():
        if coordinate not in values:
            continue
        name = values[coordinate]['name']
        if name != style:
            errors.append(f'STAT AxisValue name mismatch at {coordinate}: expected {style!r}, got {name!r}')
    for coordinate, entry in values.items():
        flags = entry['flags']
        expected_flags = 0x0002 if coordinate == AXIS_DEFAULT else 0
        if flags != expected_flags:
            errors.append(
                f'STAT AxisValue flags mismatch at {coordinate}: expected {expected_flags:#06x}, got {flags:#06x}'
            )
    fallback_id = getattr(stat, 'ElidedFallbackNameID', None)
    if fallback_id and not name_table.getDebugName(fallback_id):
        errors.append(f'STAT ElidedFallbackNameID {fallback_id} does not resolve')
    return dict(version=f'{stat.Version:#010x}', axes=axis_tags, axis_values=count, values=values)


_WORKER_VALIDATION_CONTEXT: dict[str, Any] = {}


def _init_validation_worker(compiled: str, payload: dict[str, Any], endpoint_weights: tuple[int, ...]) -> None:
    _WORKER_VALIDATION_CONTEXT['compiled'] = compiled
    _WORKER_VALIDATION_CONTEXT['payload'] = payload
    _WORKER_VALIDATION_CONTEXT['endpoint_weights'] = endpoint_weights


def _validate_weight_task(weight: int) -> dict[str, Any]:
    return _validate_sample_weight(
        _WORKER_VALIDATION_CONTEXT['compiled'],
        weight,
        _WORKER_VALIDATION_CONTEXT['payload'],
        _WORKER_VALIDATION_CONTEXT['endpoint_weights'],
    )


def _validate_sample_weight(
    compiled: str, weight: int, payload: dict[str, Any], endpoint_weights: tuple[int, ...]
) -> dict[str, Any]:
    errors: list[str] = []
    seconds = dict(instantiate=0.0, sample_areas=0.0, full_geometry=0.0)
    with TTFont(compiled) as variable:
        instantiate_started = time.monotonic()
        instance = instantiateVariableFont(variable, {'wght': weight})
        seconds['instantiate'] = round(time.monotonic() - instantiate_started, 3)
        with instance:
            label = f'wght {weight}'
            _check_widths_and_cmap(instance, payload, label, errors)
            glyph_set = instance.getGlyphSet()
            sample_started = time.monotonic()
            sample_areas = {}
            for code, name in payload['samples'].items():
                pen = AreaPen(glyph_set)
                glyph_set[name].draw(pen)
                area = pen.value
                base_area = payload['areas'].get(name, 0.0)
                if not math.isfinite(area) or abs(area) < 1e-6 or area * base_area <= 0:
                    errors.append(f'{label}: sample {name} has invalid area {area}')
                sample_areas[name] = area
            seconds['sample_areas'] = round(time.monotonic() - sample_started, 3)
            endpoint = None
            if weight in endpoint_weights:
                geometry_started = time.monotonic()
                nonempty = [name for name, value in payload['areas'].items() if abs(value) > 1e-6]
                bad = 0
                for name in nonempty:
                    pen = AreaPen(glyph_set)
                    glyph_set[name].draw(pen)
                    area = pen.value
                    base_area = payload['areas'][name]
                    if not math.isfinite(area) or abs(area) < 1e-6 or area * base_area <= 0:
                        bad += 1
                        if bad <= 5:
                            errors.append(f'{label}: glyph {name} collapsed or reversed area={area}')
                        continue
                    ratio = area / base_area
                    if weight == 400:
                        if not (0.98 <= ratio <= 1.02):
                            bad += 1
                            if bad <= 5:
                                errors.append(f'{label}: base glyph {name} area ratio {ratio}')
                    elif weight == 100:
                        if not (0.05 <= ratio < 1.0):
                            bad += 1
                            if bad <= 5:
                                errors.append(f'{label}: thin glyph {name} area ratio {ratio}')
                    elif weight == 900:
                        if not (1.0 < ratio <= 6.0):
                            bad += 1
                            if bad <= 5:
                                errors.append(f'{label}: black glyph {name} area ratio {ratio}')
                if bad:
                    errors.append(f'{label}: {bad} full geometry failures')
                seconds['full_geometry'] = round(time.monotonic() - geometry_started, 3)
                endpoint = dict(glyphs=len(nonempty), failures=bad)
    return dict(weight=weight, errors=errors, sample_areas=sample_areas, endpoint=endpoint, seconds=seconds)


def _validate_compiled(
    compiled: Path, base_metrics: dict[str, Any], report: dict[str, Any], jobs: int | None = None
) -> dict[str, Any]:
    errors: list[str] = []
    checks: dict[str, Any] = {}
    timings = report.get('timings')
    part_keys = ('instantiate', 'sample_areas', 'full_geometry')
    parts_target = timings.setdefault('validate_parts', {}) if isinstance(timings, dict) else None
    parts_totals = {key: float(parts_target.get(key, 0.0)) for key in part_keys} if parts_target is not None else None
    with TTFont(compiled) as variable:
        axes = {axis.axisTag: (axis.minValue, axis.defaultValue, axis.maxValue) for axis in variable['fvar'].axes}
        checks['axes'] = axes
        if axes != {'wght': (AXIS_MIN, AXIS_DEFAULT, AXIS_MAX)}:
            errors.append(f'unexpected axes: {axes}')
        name_table = variable['name']
        axis_names = {}
        for axis in variable['fvar'].axes:
            axis_names[axis.axisTag] = name_table.getDebugName(axis.axisNameID)
            if not axis_names[axis.axisTag]:
                errors.append(f'axis nameID {axis.axisNameID} does not resolve')
        checks['axis_names'] = axis_names
        primary_names = {}
        restricted_names = []
        for record in name_table.names:
            if record.nameID not in PRIMARY_NAME_IDS:
                continue
            text = record.toUnicode()
            primary_names[str(record.nameID)] = text
            if any(reserved.casefold() in text.casefold() for reserved in RESERVED_FONT_NAMES):
                restricted_names.append(text)
        checks['primary_names'] = primary_names
        if restricted_names:
            errors.append(f'reserved font name used in primary names: {sorted(set(restricted_names))}')
        record_ids = {record.nameID for record in name_table.names}
        missing_name_ids = [name_id for name_id in (0, 13, 14) if name_id not in record_ids]
        if missing_name_ids:
            errors.append(f'missing required attribution name IDs: {missing_name_ids}')
        actual_instances = {}
        for instance in variable['fvar'].instances:
            style_name = name_table.getDebugName(instance.subfamilyNameID)
            actual_instances[style_name] = instance.coordinates.get('wght')
        expected_instances = {style: float(weight) for weight, style in NAMED_INSTANCES}
        checks['instances'] = actual_instances
        for style, weight in expected_instances.items():
            if actual_instances.get(style) != weight:
                errors.append(f'named instance {style} expected {weight}, got {actual_instances.get(style)}')
        for style in actual_instances:
            if style not in expected_instances:
                errors.append(f'unexpected named instance {style}')
        missing_tables = [tag for tag in REQUIRED_TABLES if tag not in variable]
        checks['required_tables'] = dict(total=len(REQUIRED_TABLES), missing=missing_tables)
        if missing_tables:
            errors.append(f'compiled font lacks required tables: {missing_tables}')
        if 'cmap' not in variable:
            errors.append('compiled font lacks cmap')
        else:
            checks['cmap'] = _check_cmap_subtables(variable, base_metrics, errors)
            checks['uvs'] = _check_uvs(variable, base_metrics, errors)
        checks['layout'] = _check_layout(variable, base_metrics, errors)
        checks['meta'] = _check_meta(variable, base_metrics, errors)
        checks['vertical'] = _check_vertical(variable, base_metrics, errors)
        checks['stat'] = _check_stat(variable, errors)
        checks['tables'] = sorted(variable.keys())
        payload = {
            key: base_metrics[key]
            for key in ('glyph_set', 'unicode_map', 'widths', 'heights', 'empty', 'areas', 'samples', 'unitsPerEm')
        }
        endpoint_weights = (100, 400, 900)
        if _use_parallel(jobs, len(base_metrics['glyph_names'])):
            workers = min(jobs, os.cpu_count() or 1) if jobs is not None and jobs > 1 else min(4, os.cpu_count() or 1)
            with ProcessPoolExecutor(
                max_workers=max(workers, 1),
                initializer=_init_validation_worker,
                initargs=(str(compiled), payload, endpoint_weights),
            ) as executor:
                results = list(executor.map(_validate_weight_task, SAMPLE_WEIGHTS))
        else:
            results = [
                _validate_sample_weight(str(compiled), weight, payload, endpoint_weights) for weight in SAMPLE_WEIGHTS
            ]
        areas_by_weight: dict[int, dict[str, float]] = {}
        sample_names = list(base_metrics['samples'].items())
        for result in results:
            weight = result['weight']
            errors.extend(result['errors'])
            areas_by_weight[weight] = result['sample_areas']
            if parts_totals is not None:
                for key in part_keys:
                    parts_totals[key] = round(parts_totals[key] + result['seconds'][key], 3)
            if result['endpoint'] is not None:
                checks[f'full_geometry_{weight}'] = result['endpoint']
        checks['sample_areas'] = {str(weight): areas for weight, areas in areas_by_weight.items()}
        for name in [name for _, name in sample_names]:
            values = [abs(areas_by_weight[weight][name]) for weight in SAMPLE_WEIGHTS]
            if any(values[i] >= values[i + 1] for i in range(len(values) - 1)):
                errors.append(f'sample {name}: weight areas are not strictly increasing')
    if parts_target is not None:
        for key in part_keys:
            parts_target[key] = parts_totals[key]
    checks['errors'] = errors
    report['checks'] = checks
    report['errors'] = errors
    if errors:
        raise ValueError('; '.join(errors[:20]))
    return checks


def _git_head(path: Path) -> str | None:
    try:
        result = subprocess.run(
            ['git', '-C', str(path), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    revision = result.stdout.strip()
    return revision if result.returncode == 0 and revision else None


def _revisions(root: Path) -> dict[str, str | None]:
    return {'repository': _git_head(root), 'shared': _git_head(root / 'sources/shared')}


def _copy_licenses(root: Path, output_dir: Path) -> dict[str, str]:
    target_dir = output_dir / 'licenses'
    entries = {}
    for license_file in sorted((root / 'licenses').glob('*.txt')):
        target = target_dir / license_file.name
        _atomic_write(target, license_file.read_bytes())
        entries[target.relative_to(root).as_posix()] = fingerprint(target)
    return entries


def _intermediate_paths(root: Path, family_key: str) -> list[Path]:
    spec = FAMILIES[family_key]
    work = root / 'sources/build-vf/simple' / spec['stem']
    paths = [
        work / f'{spec["family"]}-base-Regular.ufo',
        work / f'{spec["family"]}-Thin.ufo',
        work / f'{spec["family"]}-Black.ufo',
        work / f'{spec["family"]}-Medium.ufo',
        work / f'{spec["stem"]}.designspace',
        work / f'{spec["stem"]}-curves.designspace',
    ]
    if work.is_dir():
        paths.extend(
            item
            for item in work.glob('curve-*')
            if item.name not in {f'curve-{family_key}-report.json', f'curve-{family_key}-glyph-curves.png'}
        )
    return paths


def _curve_input_marker_payload(hashes: dict[str, str], upstream_inputs_sha256: str) -> dict[str, Any]:
    return {'schema': 1, 'base_inputs': hashes, 'upstream_inputs_sha256': upstream_inputs_sha256}


def _curve_input_marker_matches(work: Path, payload: dict[str, Any]) -> bool:
    marker = work / 'curve-inputs.json'
    if not marker.is_file():
        return False
    try:
        return json.loads(marker.read_text(encoding='utf-8')) == payload
    except (OSError, json.JSONDecodeError):
        return False


def _clean_intermediates(root: Path, family_key: str) -> dict[str, Any]:
    removed: list[str] = []
    errors: list[dict[str, str]] = []
    files_removed = 0
    bytes_removed = 0
    for path in _intermediate_paths(root, family_key):
        if not path.exists():
            continue
        try:
            if path.is_dir():
                files = [item for item in path.rglob('*') if item.is_file()]
                size = sum(item.stat().st_size for item in files)
                count = len(files)
                shutil.rmtree(path)
            else:
                size = path.stat().st_size
                count = 1
                path.unlink()
        except OSError as error:
            errors.append(dict(path=path.relative_to(root).as_posix(), type=type(error).__name__, message=str(error)))
            continue
        removed.append(path.relative_to(root).as_posix())
        files_removed += count
        bytes_removed += size
    return dict(
        requested=True,
        complete=not errors,
        removed=removed,
        files_removed=files_removed,
        bytes_removed=bytes_removed,
        errors=errors,
    )


def clean_family_intermediates(
    root: Path = ROOT, family_key: str = 'wenkai', *, verbose: bool = True
) -> dict[str, Any]:
    """Remove generated master artifacts while keeping provenance and reports."""
    config = _family(root, family_key)
    cleanup = _clean_intermediates(root, family_key)
    provenance_path = config['work'] / 'provenance.json'
    if provenance_path.is_file():
        provenance = json.loads(provenance_path.read_text(encoding='utf-8'))
        provenance['cleanup'] = cleanup
        _write_json(provenance_path, provenance)
    if config['report'].is_file():
        report = json.loads(config['report'].read_text(encoding='utf-8'))
        report['cleanup'] = cleanup
        _write_json(config['report'], report)
    if verbose:
        print(
            f'Cleaned {config["family"]} intermediates: {len(cleanup["removed"])} paths, '
            f'{cleanup["bytes_removed"] / 1048576:.1f} MiB freed',
            flush=True,
        )
        for error in cleanup['errors']:
            print(f'Cleanup error for {error["path"]}: {error["type"]}: {error["message"]}', flush=True)
    return cleanup


def _verify_pinned_inputs(root: Path) -> dict[str, Any]:
    metadata_path = root / 'sources/upstream-inputs.json'
    metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
    if metadata.get('schema') != 1:
        raise ValueError('Unsupported upstream input metadata schema.')
    shared = metadata.get('shared')
    if not isinstance(shared, dict) or not shared.get('commit'):
        raise ValueError('Upstream input metadata lacks shared commit.')
    actual_shared = _git_head(root / 'sources/shared')
    if actual_shared is not None and actual_shared != shared['commit']:
        raise ValueError(f'sources/shared revision {actual_shared} does not match pinned {shared["commit"]}')
    for entry in [shared, *metadata.get('sources', {}).values()]:
        for relative, expected in entry.get('files', {}).items():
            if fingerprint(root / relative) != expected:
                raise ValueError(f'Pinned input {relative} hash mismatch.')
    return metadata


def build_family(
    root: Path = ROOT,
    family_key: str = 'wenkai',
    *,
    compiler: str = 'fontc',
    clean_work: bool = False,
    verbose: bool = True,
    jobs: int | None = None,
    curve_build: bool = True,
) -> bool:
    """Build and validate one family atomically; preserve failure reports."""
    config = _family(root, family_key)
    report: dict[str, Any] = dict(
        schema=1,
        family=config['family'],
        family_key=family_key,
        family_name=config['family_name'],
        compiler=compiler,
        jobs='auto' if jobs is None else jobs,
        mono=config['mono'],
        collection=config['collection'],
        revisions=_revisions(root),
        passed=False,
        axis=dict(tag='wght', minimum=AXIS_MIN, default=AXIS_DEFAULT, maximum=AXIS_MAX, instances=NAMED_INSTANCES),
        transform=dict(
            method='miter-normal-offset',
            offsets=WEIGHT_MASTER_OFFSETS,
            miter_limit=MITER_LIMIT,
            black_base_offset=BLACK_BASE_OFFSET,
            black_contour_budget=BLACK_CONTOUR_BUDGET,
            min_hole_ratio=MIN_HOLE_RATIO,
            min_thin_ratio=MIN_THIN_RATIO,
        ),
        compile_flags=list(COMPILE_FLAGS if compiler == 'fontmake' else FONTC_FLAGS),
        checks={},
        errors=[],
        timings=dict(
            prepare_base=0.0,
            collect_base_metrics=0.0,
            generate_masters=0.0,
            designspace=0.0,
            compile=0.0,
            validate=0.0,
            validate_parts=dict(instantiate=0.0, sample_areas=0.0, full_geometry=0.0),
        ),
    )
    started = time.monotonic()
    work = config['work']
    work.mkdir(parents=True, exist_ok=True)
    try:
        if jobs is not None and jobs < 1:
            raise ValueError(f'jobs must be >= 1, got {jobs}')
        if compiler not in COMPILERS:
            raise ValueError(f'Unsupported compiler: {compiler}')
        metadata = _verify_pinned_inputs(root)
        pin = metadata.get('sources', {}).get(config['pins'])
        if not isinstance(pin, dict) or not pin.get('commit'):
            raise ValueError(f'Missing pinned source metadata for {config["pins"]}.')
        report['pinned_inputs'] = dict(
            shared_commit=metadata['shared']['commit'],
            source=config['pins'],
            source_url=pin.get('url'),
            source_commit=pin['commit'],
        )
        inputs = _input_paths(root, family_key, include_medium=curve_build)
        hashes_before = _input_hashes(root, inputs)
        report['base_inputs'] = hashes_before
        upstream_inputs = root / 'sources/upstream-inputs.json'
        report['upstream_inputs_sha256'] = fingerprint(upstream_inputs)
        curve_marker = _curve_input_marker_payload(hashes_before, report['upstream_inputs_sha256'])
        if curve_build and not _curve_input_marker_matches(work, curve_marker):
            if verbose:
                print(f'Upstream inputs changed; clearing cached {config["family"]} intermediates', flush=True)
            _clean_intermediates(root, family_key)
        if verbose:
            print(f'Preparing {config["family"]} base Regular 400', flush=True)
        stage_started = time.monotonic()
        base_path = _prepare_base(root, family_key, work)
        report['timings']['prepare_base'] = round(time.monotonic() - stage_started, 3)
        if _input_hashes(root, inputs) != hashes_before:
            raise ValueError('Source inputs changed during base preparation.')
        stage_started = time.monotonic()
        base_metrics = _collect_base_metrics(base_path)
        report['timings']['collect_base_metrics'] = round(time.monotonic() - stage_started, 3)
        report['base_stats'] = dict(
            glyphs=len(base_metrics['glyph_names']),
            points=base_metrics['points'],
            contours=base_metrics['contours'],
            components=base_metrics['components'],
            anchors=base_metrics['anchors'],
            blank_glyphs=len(base_metrics['empty']),
            unicode_mappings=len(base_metrics['unicode_map']),
            sample_glyphs={str(code): name for code, name in base_metrics['samples'].items()},
            sha256=fingerprint(base_path),
        )
        if curve_build:
            baseline = root / 'sources/build-vf/curves' / f'{family_key}-v0.1.0.ttf'
            baseline.parent.mkdir(parents=True, exist_ok=True)
            if not baseline.is_file() and config['output'].is_file():
                shutil.copy2(config['output'], baseline)
            if not baseline.is_file():
                raise FileNotFoundError(f'Missing v0.1.0 baseline font for calibration: {baseline}')
            output = config['output']
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
                compiled = Path(temporary) / output.name
                if verbose:
                    print(f'Compiling {config["family"]} glyph-curve variable font', flush=True)
                metadata = curves.build_family_curves(
                    root,
                    family_key,
                    work=work,
                    output=compiled,
                    verbose=verbose,
                    report=report,
                    jobs=jobs,
                    compiler=compiler,
                    base_path=base_path,
                    base_metrics=base_metrics,
                )
                if _input_hashes(root, inputs) != hashes_before:
                    raise ValueError('Source inputs changed during compilation.')
                masters = metadata['masters']
                generated = metadata['generated']
                designspace = metadata['designspace']
                report['masters'] = generated
                report['transform'] = metadata['transform']
                report['compile_seconds'] = metadata['compile_seconds']
                report['timings']['compile'] = metadata['compile_seconds']
                report['validation_seconds'] = metadata['validation_seconds']
                report['timings']['validate'] = metadata['validation_seconds']
                report['stat_postprocess'] = metadata.get('stat_postprocess', {'skipped': 'handled by glyph curves'})
                output_hash = fingerprint(compiled)
                output_size = compiled.stat().st_size
                licenses = _copy_licenses(root, output.parent)
                compiled.replace(output)
                _write_json(work / 'curve-inputs.json', curve_marker)
        else:
            if verbose:
                print(f'Generating {config["family"]} masters', flush=True)
            stage_started = time.monotonic()
            masters, generated = _generate_masters(root, family_key, work, base_path, base_metrics, jobs=jobs)
            report['timings']['generate_masters'] = round(time.monotonic() - stage_started, 3)
            report['masters'] = generated
            designspace = work / f'{config["stem"]}.designspace'
            stage_started = time.monotonic()
            _write_designspace(designspace, config['family_name'], masters)
            report['timings']['designspace'] = round(time.monotonic() - stage_started, 3)
            if _input_hashes(root, inputs) != hashes_before:
                raise ValueError('Source inputs changed during master generation.')
            output = config['output']
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
                compiled = Path(temporary) / output.name
                if verbose:
                    print(f'Compiling {config["family"]} variable font', flush=True)
                compile_started = time.monotonic()
                command = _compile_variable(designspace, compiled, compiler=compiler)
                compile_seconds = round(time.monotonic() - compile_started, 1)
                report['compile_seconds'] = compile_seconds
                report['timings']['compile'] = compile_seconds
                report['compile_command'] = command
                if _input_hashes(root, inputs) != hashes_before:
                    raise ValueError('Source inputs changed during compilation.')
                stat_started = time.monotonic()
                report['stat_postprocess'] = _add_stat_axis_values(compiled)
                report['stat_postprocess']['seconds'] = round(time.monotonic() - stat_started, 3)
                if verbose:
                    print(f'Validating {config["family"]} variable font', flush=True)
                validation_started = time.monotonic()
                try:
                    _validate_compiled(compiled, base_metrics, report, jobs=jobs)
                finally:
                    validation_seconds = round(time.monotonic() - validation_started, 1)
                    report['validation_seconds'] = validation_seconds
                    report['timings']['validate'] = validation_seconds
                if _input_hashes(root, inputs) != hashes_before:
                    raise ValueError('Source inputs changed during validation.')
                output_hash = fingerprint(compiled)
                output_size = compiled.stat().st_size
                licenses = _copy_licenses(root, output.parent)
                compiled.replace(output)
        provenance = dict(
            schema=1,
            family=config['family'],
            family_key=family_key,
            family_name=config['family_name'],
            compiler=compiler,
            revisions=report['revisions'],
            base_inputs=hashes_before,
            upstream_inputs_sha256=report['upstream_inputs_sha256'],
            pinned_inputs=report['pinned_inputs'],
            base_sha256=report['base_stats']['sha256'],
            designspace=designspace.relative_to(root).as_posix(),
            designspace_sha256=fingerprint(designspace),
            masters={
                style: {
                    **generated.get(style, {}),
                    'weight': weight,
                    'path': path.relative_to(root).as_posix(),
                    'sha256': fingerprint(path),
                }
                for weight, style, path in masters
            },
            transform=report['transform'],
            compile_flags=list(COMPILE_FLAGS if compiler == 'fontmake' else FONTC_FLAGS),
            tool_versions={
                tool: version(tool)
                for tool in (
                    (
                        ('fonttools', 'fontc', 'ufoLib2', 'ufomerge', 'skia-pathops')
                        if curve_build
                        else ('fonttools', 'fontc', 'ufoLib2', 'ufomerge')
                    )
                    if compiler == 'fontc'
                    else (
                        ('fonttools', 'fontmake', 'ufoLib2', 'ufomerge', 'skia-pathops')
                        if curve_build
                        else ('fonttools', 'fontmake', 'ufoLib2', 'ufomerge')
                    )
                )
            },
            output=dict(path=output.relative_to(root).as_posix(), sha256=output_hash, bytes=output_size),
            licenses=licenses,
            family_license=config['license'],
        )
        _write_json(work / 'provenance.json', provenance)
        report['output'] = provenance['output']
        report['provenance'] = (work / 'provenance.json').relative_to(root).as_posix()
        report['licenses'] = licenses
        family_license = output.parent / 'licenses' / config['license']
        report['license'] = dict(
            path=family_license.relative_to(root).as_posix(),
            sha256=licenses[family_license.relative_to(root).as_posix()],
        )
        report['passed'] = True
        if verbose:
            print(f'Built {output} ({output_size} bytes, sha256 {output_hash[:12]})', flush=True)
        if clean_work:
            cleanup = _clean_intermediates(root, family_key)
            provenance['cleanup'] = cleanup
            _write_json(work / 'provenance.json', provenance)
            report['cleanup'] = cleanup
            if verbose:
                print(
                    f'Cleaned {config["family"]} intermediates: {len(cleanup["removed"])} paths, '
                    f'{cleanup["bytes_removed"] / 1048576:.1f} MiB freed',
                    flush=True,
                )
    except Exception as error:
        report['passed'] = False
        report['error'] = dict(type=type(error).__name__, message=str(error))
        if verbose:
            print(f'Build failed for {config["family"]}: {type(error).__name__}: {error}', flush=True)
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 1)
        _write_json(config['report'], report)
    return bool(report['passed'])


def _positive_jobs(text: str) -> int:
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f'invalid int value: {text!r}') from error
    if value < 1:
        raise argparse.ArgumentTypeError(f'jobs must be >= 1, got {value}')
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--family',
        action='append',
        choices=list(FAMILIES),
        help='Build only the selected family (repeatable; default builds all four)',
    )
    parser.add_argument(
        '--legacy-glyphs',
        action='store_true',
        help='Use legacy 3-master Thin/Regular/Black glyph construction (v0.1.0 outlines)',
    )
    parser.add_argument(
        '--compiler',
        choices=list(COMPILERS),
        default='fontc',
        help='Font compiler backend (default: fontc; fontmake fallback requires uv sync --extra fontmake)',
    )
    parser.add_argument(
        '--jobs',
        type=_positive_jobs,
        default=None,
        help='Max validation worker processes (masters use 2 workers when parallel); default: auto; 1 disables parallelism; must be >= 1',
    )
    cleanup = parser.add_mutually_exclusive_group()
    cleanup.add_argument(
        '--clean-work',
        action='store_true',
        help='Remove generated base/master UFOs and designspace after a successful build, keeping provenance and reports',
    )
    cleanup.add_argument(
        '--clean-only',
        action='store_true',
        help='Remove generated intermediates for the selected families without rebuilding',
    )
    args = parser.parse_args()
    families = args.family or list(FAMILIES)
    if args.clean_only:
        results = [clean_family_intermediates(ROOT, family_key) for family_key in families]
        return 0 if all(item['complete'] for item in results) else 1
    results = [
        build_family(
            ROOT,
            family_key,
            compiler=args.compiler,
            clean_work=args.clean_work,
            jobs=args.jobs,
            curve_build=not args.legacy_glyphs,
        )
        for family_key in families
    ]
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
