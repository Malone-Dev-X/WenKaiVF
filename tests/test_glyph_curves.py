"""Regression tests for v0.2.0 glyph-curve helpers."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphComponent
from fontTools.ttLib.tables._g_v_a_r import TupleVariation
from fontTools.varLib.instancer import instantiateVariableFont
from ufoLib2 import Font
from ufoLib2.objects import Component

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'sources'))

import glyph_curves as curve


def _rect_ufo(path, style, width, names, components=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    font = Font()
    font.info.familyName = 'Upstream'
    font.info.styleName = style
    font.info.unitsPerEm = 1000
    font.info.ascender = 800
    font.info.descender = -200
    font.info.versionMajor = 1
    font.info.versionMinor = 0
    for name in names:
        glyph = font.newGlyph(name)
        glyph.width = width
        pen = glyph.getPen()
        pen.moveTo((0, 0))
        pen.lineTo((width, 0))
        pen.lineTo((width, 700))
        pen.lineTo((0, 700))
        pen.closePath()
    for name, base in components:
        glyph = font.newGlyph(name)
        glyph.width = width
        glyph.components.append(Component(baseGlyph=base))
    font.save(path)


def _zip_ufo(ufo, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, 'w') as archive:
        for file in ufo.rglob('*'):
            if file.is_file():
                archive.write(file, 'Medium.ufo/' + file.relative_to(ufo).as_posix())


def _rect_ttglyph():
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((100, 0))
    pen.lineTo((100, 100))
    pen.lineTo((0, 100))
    pen.closePath()
    return pen.glyph()


def _make_vf(path, glyph_deltas):
    """Build a tiny 4-master-like VF with the given per-glyph tuple deltas."""
    builder = FontBuilder(1000, isTTF=True)
    glyph_order = ['.notdef', *glyph_deltas]
    builder.setupGlyphOrder(glyph_order)
    builder.setupCharacterMap({ord(name): name for name in glyph_deltas})
    builder.setupGlyf({name: _rect_ttglyph() for name in glyph_order})
    builder.setupHorizontalMetrics({name: (500, 0) for name in glyph_order})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({'familyName': 'Spike Fixture', 'styleName': 'Regular'})
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    builder.setupPost()
    builder.setupFvar([('wght', 100, 400, 900, 'Weight')], [])
    variations = {}
    for name, deltas in glyph_deltas.items():
        tuples = []
        thin = deltas.get('thin')
        if thin is not None:
            tuples.append(TupleVariation({'wght': (-1.0, -1.0, 0.0)}, thin + [(0, 0)] * 4))
        medium = deltas.get('medium')
        if medium is not None:
            tuples.append(TupleVariation({'wght': (0.0, 0.2, 1.0)}, medium + [(0, 0)] * 4))
        black = deltas.get('black')
        if black is not None:
            tuples.append(TupleVariation({'wght': (0.2, 1.0, 1.0)}, black + [(0, 0)] * 4))
        variations[name] = tuples
    builder.setupGvar(variations)
    builder.font.save(path)


def _coords_at(path, weight, glyph):
    with TTFont(path) as font:
        instance = instantiateVariableFont(font, {'wght': weight}, inplace=False)
        glyph_set = instance.getGlyphSet()
        pen = RecordingPen()
        glyph_set[glyph].draw(pen)
        instance.close()
    return [point for _, args in pen.value for point in args if isinstance(point, tuple)]


class GlyphCurvesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.work = self.root / 'work'
        self.work.mkdir()

    def test_parse_upstream_medium_areas_priorities_and_components(self):
        shared = self.root / 'sources/shared'
        lite = self.root / 'lite.ufo'
        _rect_ufo(lite, 'Medium', 100, ['A'], components=[('comp', 'A')])
        _zip_ufo(lite, shared / 'lite/Medium.ufoz')
        fulldiff = self.root / 'fulldiff.ufo'
        _rect_ufo(fulldiff, 'Medium', 900, ['A', 'B'])
        _zip_ufo(fulldiff, shared / 'fulldiff/Medium.ufoz')
        _rect_ufo(shared / 'monolgc/Medium.ufo', 'Medium', 50, ['A', 'M'], components=[('M2', 'A')])
        needed = {'A', 'B', 'M', 'comp', 'M2'}
        with patch.object(curve, 'ROOT', self.root):
            general = curve.parse_upstream_medium_areas('lite', needed)
            mono = curve.parse_upstream_medium_areas('lite', needed, mono=True)

        self.assertAlmostEqual(abs(general['A']), 700 * 100)
        self.assertAlmostEqual(abs(general['comp']), 700 * 100)
        self.assertAlmostEqual(abs(general['B']), 700 * 900)
        self.assertNotIn('M', general)
        self.assertAlmostEqual(abs(mono['A']), 700 * 50)
        self.assertAlmostEqual(abs(mono['M']), 700 * 50)
        self.assertAlmostEqual(abs(mono['M2']), 700 * 50)
        self.assertAlmostEqual(abs(mono['comp']), 700 * 100)
        self.assertAlmostEqual(abs(mono['B']), 700 * 900)

    def test_sparsify_gvar_keeps_piecewise_linear_weights_and_drops_small_residuals(self):
        path = self.work / 'curve.ttf'
        black = [(10, 0)] * 4
        _make_vf(
            path,
            {
                'A': {'thin': [(-1, 0)] * 4, 'medium': [(2, 2), (2, -2), (2, -2), (2, 2)], 'black': black},
                'B': {'thin': [(-1, 0)] * 4, 'medium': [(2, 0)] * 4, 'black': black},
                'C': {'thin': [(-1, 0)] * 4, 'medium': [(3, 0)] * 4, 'black': black},
                'D': {'thin': [(-1, 0)] * 4, 'medium': [(2, 0)] * 4, 'black': black},
            },
        )
        stats = curve.sparsify_gvar(path, {'A', 'C', 'D'}, self.work)
        self.assertEqual(stats['residual_glyphs'], 1)
        self.assertEqual(stats['dropped_unchanged'], 1)
        self.assertEqual(stats['dropped_zero'], 1)
        self.assertEqual(stats['dropped_small'], 1)

        with TTFont(path) as font:
            gvar = font['gvar'].variations
            a_axes = [tuple(round(value, 4) for value in v.axes['wght']) for v in gvar['A']]
            self.assertEqual(a_axes[0], (-1.0, -1.0, 0.0))
            self.assertEqual(a_axes[1], (0.0, 1.0, 1.0))
            self.assertEqual(a_axes[2], (0.0, 0.2, 0.6))
            for name in ('B', 'C', 'D'):
                peaks = [round(v.axes['wght'][1], 3) for v in gvar[name]]
                self.assertEqual(peaks, [-1.0, 1.0])

        def close_set(actual, expected, tolerance=0.02):
            for point, target in zip(actual, expected):
                self.assertAlmostEqual(point[0], target[0], delta=tolerance)
                self.assertAlmostEqual(point[1], target[1], delta=tolerance)

        close_set(_coords_at(path, 500, 'A'), [(2, 2), (102, -2), (102, 98), (2, 102)])
        close_set(_coords_at(path, 600, 'A'), [(4, 1), (104, -1), (104, 99), (4, 101)])
        close_set(_coords_at(path, 700, 'A'), [(6, 0), (106, 0), (106, 100), (6, 100)])
        close_set(_coords_at(path, 900, 'A'), [(10, 0), (110, 0), (110, 100), (10, 100)])
        close_set(_coords_at(path, 500, 'D'), [(2, 0), (102, 0), (102, 100), (2, 100)])
        close_set(_coords_at(path, 500, 'C'), [(2, 0), (102, 0), (102, 100), (2, 100)], tolerance=1.01)

    def test_drop_residual_variations_falls_back_to_baseline(self):
        path = self.work / 'fallback.ttf'
        black = [(10, 0)] * 4
        medium = [(2, 2), (2, -2), (2, -2), (2, 2)]
        _make_vf(path, {'A': {'thin': [(-1, 0)] * 4, 'medium': medium, 'black': black}})
        stats = curve.sparsify_gvar(path, {'A'}, self.work)
        self.assertEqual(stats['residual_glyphs'], 1)
        drop = curve.drop_residual_variations(path, {'A'}, self.work)
        self.assertEqual(drop['removed'], 1)
        with TTFont(path) as font:
            peaks = [round(v.axes['wght'][1], 3) for v in font['gvar'].variations['A']]
        self.assertEqual(peaks, [-1.0, 1.0])
        for point, target in zip(_coords_at(path, 500, 'A'), [(2, 0), (102, 0), (102, 100), (2, 100)]):
            self.assertAlmostEqual(point[0], target[0], delta=0.02)
            self.assertAlmostEqual(point[1], target[1], delta=0.02)

    def test_relax_contour_offsets_prevents_bold_stroke_merging(self):
        font = Font()
        glyph = font.newGlyph('A')
        pen = glyph.getPen()
        for left in (0, 120):
            pen.moveTo((left, 0))
            pen.lineTo((left, 100))
            pen.lineTo((left + 80, 100))
            pen.lineTo((left + 80, 0))
            pen.closePath()
        area = sum(curve.build._contour_area(contour) for contour in glyph.contours)
        orientation = 1 if area < 0 else -1
        open_scales = curve.relax_contour_offsets(glyph, 5.0, orientation)
        self.assertEqual(open_scales, [1.0, 1.0])
        scales = curve.relax_contour_offsets(glyph, 30.0, orientation)
        self.assertTrue(all(scale < 1.0 for scale in scales))
        displacement = curve.unit_displacements(glyph, orientation)
        paths = [
            curve.contour_path_for_offsets(contour, vectors, 30.0 * scale)
            for contour, vectors, scale in zip(glyph.contours, displacement, scales)
        ]
        self.assertEqual(curve.path_intersection_area(paths[0], paths[1], 0.5), 0.0)
        partial = curve.relax_contour_offsets(glyph, 30.0, orientation, max_iterations=2)
        self.assertTrue(all(abs(scale - 0.85**2) < 1e-9 for scale in partial))
        bounded = curve.relax_contour_offsets(glyph, 30.0, orientation, max_iterations=8, scale_floor=0.7)
        self.assertEqual(min(bounded), 0.7)
        self.assertTrue(all(scale >= 0.7 for scale in bounded))

    def test_find_non_monotone_flags_non_increasing_weight_areas(self):
        areas = {weight: {'A': float(weight)} for weight in curve.CHECK_WEIGHTS}
        self.assertEqual(curve.find_non_monotone(areas, ['A']), [])
        areas[600]['A'] = areas[500]['A']
        self.assertEqual(len(curve.find_non_monotone(areas, ['A'])), 1)

    def test_black_collision_guard_round_cap_is_configured(self):
        self.assertEqual(curve.BLACK_COLLISION_MAX_ITERATIONS, 8)
        self.assertEqual(curve.BLACK_COLLISION_SCALE_FLOOR, 0.7)
        self.assertEqual(curve.black_collision_params()['max_iterations'], 8)
        self.assertEqual(curve.black_collision_params()['scale_floor'], 0.7)
        self.assertNotEqual(curve.black_collision_params(), curve.collision_params())

    def test_clamp_medium_scales_preserves_bold_ordering(self):
        raw = {'A': [1.0, 0.4]}
        black = {'A': [0.2, 1.0]}
        clamped = curve.clamp_medium_scales(raw, black, {'A': 6.0}, {'A': 15.0})
        self.assertAlmostEqual(clamped['A'][0], 0.27)
        self.assertAlmostEqual(clamped['A'][1], 0.4)
        summary = curve.summarize_scale_clamp(raw, clamped)
        self.assertEqual(summary, {'glyphs_clamped': 1, 'contours_clamped': 1})

    def test_sparsify_gvar_preserves_medium_and_black_tuples_for_composites(self):
        path = self.work / 'composite.ttf'
        builder = FontBuilder(1000, isTTF=True)
        glyphs = {'.notdef': TTGlyphPen(None).glyph(), 'E': _rect_ttglyph()}
        composite = Glyph()
        composite.numberOfContours = -1
        composite.components = []
        component = GlyphComponent()
        component.glyphName = 'E'
        component.x = 10
        component.y = 20
        component.flags = 0
        composite.components.append(component)
        composite.recalcBounds(glyphs)
        glyphs['comp'] = composite
        builder.setupGlyphOrder(['.notdef', 'E', 'comp'])
        builder.setupCharacterMap({0x45: 'E', 0x63: 'comp'})
        builder.setupGlyf(glyphs)
        builder.setupHorizontalMetrics({name: (500, 0) for name in ('.notdef', 'E', 'comp')})
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({'familyName': 'Spike Fixture', 'styleName': 'Regular'})
        builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
        builder.setupPost()
        builder.setupFvar([('wght', 100, 400, 900, 'Weight')], [])
        builder.setupGvar({
            'comp': [
                TupleVariation({'wght': (0.0, 0.2, 1.0)}, [(2, 0)] + [(0, 0)] * 4),
                TupleVariation({'wght': (0.2, 1.0, 1.0)}, [(10, 0)] + [(0, 0)] * 4),
            ]
        })
        builder.font.save(path)
        stats = curve.sparsify_gvar(path, {'comp'}, self.work)
        self.assertEqual(stats['residual_glyphs'], 0)
        with TTFont(path) as font:
            axes = [tuple(round(value, 4) for value in v.axes['wght']) for v in font['gvar'].variations['comp']]
        self.assertEqual(axes, [(0.0, 0.2, 1.0), (0.2, 1.0, 1.0)])


if __name__ == '__main__':
    unittest.main()
