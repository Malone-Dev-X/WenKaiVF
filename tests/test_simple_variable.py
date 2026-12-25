"""Regression tests for the simplified single-base variable WenKai builder."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fontTools.pens.areaPen import AreaPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from ufoLib2 import Font

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'sources'))

import build_simple_variable as simple


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_font(path, style, width, glyphs, *, meta=False):
    font = Font()
    font.info.familyName = 'Original'
    font.info.styleName = style
    font.info.unitsPerEm = 1000
    font.info.ascender = 800
    font.info.descender = -200
    font.info.versionMajor = 1
    font.info.versionMinor = 530
    font.lib['public.unicodeVariationSequences'] = {'FE00': {'0041': 'B'}}
    if meta:
        font.lib['public.openTypeMeta'] = {'dlng': ['Latn'], 'slng': ['Latn']}
    for name, codepoint in glyphs:
        glyph = font.newGlyph(name)
        glyph.width = width
        glyph.height = 1000
        if codepoint is not None:
            glyph.unicodes = [codepoint]
        pen = glyph.getPen()
        pen.moveTo((0, 0))
        pen.lineTo((width, 0))
        pen.lineTo((width, 700))
        pen.lineTo((0, 700))
        pen.closePath()
    font.save(path)


def zip_ufo(ufo, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, 'w') as archive:
        for file in ufo.rglob('*'):
            if file.is_file():
                archive.write(file, 'Regular.ufo/' + file.relative_to(ufo).as_posix())


class SimpleVariableTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        sources = self.root / 'sources'
        shared = sources / 'shared'
        (sources / 'fontinfo').mkdir(parents=True)
        (self.root / 'licenses').mkdir()
        for name, text in (
            ('OFL-WenKai.txt', 'fixture WenKai OFL\n'),
            ('OFL-WenKaiGB.txt', 'fixture WenKai GB OFL\n'),
            ('OFL-shared.txt', 'fixture shared OFL\n'),
        ):
            (self.root / 'licenses' / name).write_text(text, encoding='utf-8')

        fixtures = {'lite': ['.notdef', 'A'], 'gblite': ['.notdef', 'A', 'C']}
        for collection, names in fixtures.items():
            folder = shared / collection
            folder.mkdir(parents=True)
            ufo = self.root / f'{collection}.ufo'
            make_font(
                ufo,
                'Regular',
                100 if collection == 'lite' else 120,
                [(name, None if name == '.notdef' else ord(name)) for name in names],
            )
            zip_ufo(ufo, folder / 'Regular.ufoz')
            feature_text = (
                'languagesystem DFLT dflt;\n'
                'languagesystem latn dflt;\n'
                'feature salt { sub A by B; } salt;\n'
                'feature kern { pos A B -20; } kern;\n'
            )
            (folder / 'features.fea').write_text(feature_text, encoding='utf-8')
            (folder / 'features_mono.fea').write_text(feature_text, encoding='utf-8')

        fulldiff = self.root / 'fulldiff.ufo'
        make_font(fulldiff, 'Regular', 900, [('.notdef', None), ('A', ord('A')), ('B', ord('B')), ('extra', 0x20000)])
        zip_ufo(fulldiff, shared / 'fulldiff' / 'Regular.ufoz')

        (shared / 'monolgc').mkdir(parents=True)
        make_font(
            shared / 'monolgc' / 'Regular.ufo',
            'Regular',
            50,
            [('.notdef', None), ('A', ord('A')), ('M', ord('M'))],
            meta=True,
        )

        info = {
            'familyName': 'Original',
            'styleName': 'Regular',
            'unitsPerEm': 1000,
            'ascender': 800,
            'descender': -200,
            'versionMajor': 1,
            'versionMinor': 530,
            'openTypeOS2WeightClass': 400,
            'copyright': 'Fixture copyright LXGW',
            'openTypeNameLicense': 'Fixture SIL Open Font License',
            'openTypeNameLicenseURL': 'https://example.invalid/OFL',
            'openTypeNameDesigner': 'Fixture Designer',
            'openTypeNameManufacturer': 'Fixture Manufacturer',
            'openTypeVheaVertTypoAscender': 500,
            'openTypeVheaVertTypoDescender': -500,
            'openTypeVheaVertTypoLineGap': 0,
            'openTypeHheaAscender': 800,
            'openTypeHheaDescender': -200,
            'openTypeHheaLineGap': 0,
            'openTypeOS2TypoAscender': 800,
            'openTypeOS2TypoDescender': -200,
            'openTypeOS2TypoLineGap': 0,
            'openTypeGaspRangeRecords': [{'rangeGaspBehavior': [0, 1, 2, 3], 'rangeMaxPPEM': 65535}],
            'openTypeNameRecords': [
                {'nameID': 1, 'platformID': 3, 'encodingID': 1, 'languageID': 1033, 'string': '霞鹜文楷'}
            ],
        }
        for name in (
            'LXGWWenKai-Regular.plist',
            'LXGWWenKaiMono-Regular.plist',
            'LXGWWenKaiGB-Regular.plist',
            'LXGWWenKaiMonoGB-Regular.plist',
        ):
            with (sources / 'fontinfo' / name).open('wb') as stream:
                plistlib.dump(info, stream)

        files = sorted(
            path.relative_to(self.root).as_posix()
            for path in [*(sources / 'fontinfo').glob('*.plist'), *(self.root / 'licenses').glob('*.txt')]
        )
        metadata = {
            'schema': 1,
            'shared': {
                'url': 'https://example.invalid/shared.git',
                'commit': 'fixture-shared-commit',
                'files': {'licenses/OFL-shared.txt': _sha256(self.root / 'licenses/OFL-shared.txt')},
            },
            'sources': {
                'wenkai': {
                    'url': 'https://example.invalid/wenkai',
                    'commit': 'fixture-wenkai-commit',
                    'files': {path: _sha256(self.root / path) for path in files if 'GB' not in path},
                },
                'wenkai-gb': {
                    'url': 'https://example.invalid/wenkai-gb',
                    'commit': 'fixture-wenkai-gb-commit',
                    'files': {path: _sha256(self.root / path) for path in files if 'GB' in path},
                },
            },
        }
        (sources / 'upstream-inputs.json').write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
        )

    def test_single_base_builds_all_families_with_nine_named_instances(self):
        expected_glyphs = {
            'wenkai': {'.notdef', 'A', 'B', 'extra'},
            'wenkai-mono': {'.notdef', 'A', 'M', 'B', 'extra'},
            'wenkai-gb': {'.notdef', 'A', 'B', 'C', 'extra'},
            'wenkai-mono-gb': {'.notdef', 'A', 'M', 'B', 'C', 'extra'},
        }
        expected_instances = {style: float(weight) for weight, style in simple.NAMED_INSTANCES}
        self.assertEqual(len(expected_instances), 9)
        for family_key, config in simple.FAMILIES.items():
            with self.subTest(family=family_key):
                self.assertTrue(simple.build_family(self.root, family_key, verbose=False))
                report_path = self.root / 'sources/build-vf/reports' / f'simple-{config["stem"]}.json'
                report = json.loads(report_path.read_text(encoding='utf-8'))
                self.assertTrue(report['passed'], report)
                self.assertEqual(report['errors'], [])
                self.assertEqual(report['compiler'], 'fontc')
                self.assertEqual(
                    report['checks']['uvs'],
                    {'selectors': 1, 'mappings': 1, 'default_mappings': 0, 'nondefault_mappings': 1},
                )
                self.assertEqual(report['checks']['required_tables']['missing'], [])
                self.assertGreaterEqual(report['checks']['cmap']['format4_tables'], 1)
                self.assertGreaterEqual(report['checks']['cmap']['format12_tables'], 1)
                self.assertEqual(report['checks']['cmap']['format14_tables'], 1)
                self.assertEqual(report['checks']['layout']['expected_scripts'], ['DFLT', 'latn'])
                self.assertEqual(report['checks']['layout']['expected_features'], ['kern', 'salt'])
                self.assertEqual(report['checks']['layout']['unexpected_features'], [])
                self.assertEqual(report['checks']['meta'], {'dlng': 'Latn', 'slng': 'Latn'} if config['mono'] else {})
                self.assertEqual(report['checks']['vertical']['vmtx_mismatches'], 0)
                self.assertEqual(report['checks']['vertical']['vmtx_entries'], len(expected_glyphs[family_key]))
                self.assertEqual(report['checks']['stat']['axes'], ['wght'])
                output = self.root / report['output']['path']
                self.assertTrue(output.is_file())
                self.assertEqual(report['output']['sha256'], simple.fingerprint(output))
                self.assertEqual(report['pinned_inputs']['shared_commit'], 'fixture-shared-commit')
                self.assertEqual(report['license']['path'], f'fonts/VF/licenses/{config["license"]}')
                self.assertEqual(
                    report['license']['sha256'], simple.fingerprint(self.root / 'licenses' / config['license'])
                )
                for license_file in (self.root / 'licenses').glob('*.txt'):
                    self.assertTrue((self.root / 'fonts/VF/licenses' / license_file.name).is_file())
                self.assertEqual(
                    set(report['base_inputs']),
                    set(
                        [
                            f'sources/shared/{config["collection"]}/features{"_mono" if config["mono"] else ""}.fea',
                            f'sources/shared/{config["collection"]}/Regular.ufoz',
                            'sources/shared/fulldiff/Regular.ufoz',
                            f'sources/fontinfo/{config["fontinfo"]}',
                        ]
                        + (['sources/shared/monolgc/Regular.ufo'] if config['mono'] else [])
                    ),
                )
                for primary_name in report['checks']['primary_names'].values():
                    for reserved in simple.RESERVED_FONT_NAMES:
                        self.assertNotIn(reserved.casefold(), primary_name.casefold())
                with TTFont(output) as font:
                    axis = font['fvar'].axes[0]
                    self.assertEqual((axis.minValue, axis.defaultValue, axis.maxValue), (100, 400, 900))
                    names = font['name']
                    instances = {
                        names.getDebugName(item.subfamilyNameID): item.coordinates['wght']
                        for item in font['fvar'].instances
                    }
                    self.assertEqual(instances, expected_instances)
                    for weight in (100, 200, 400, 600, 800, 900):
                        with instantiateVariableFont(font, {'wght': weight}) as instance:
                            self.assertEqual(set(instance.getGlyphSet().keys()), expected_glyphs[family_key])

    def test_failed_build_preserves_previous_output_and_machine_report(self):
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'previous font')
        with patch.object(simple, '_compile_variable', side_effect=RuntimeError('synthetic compile failure')):
            self.assertFalse(simple.build_family(self.root, 'wenkai', clean_work=True, verbose=False))
        self.assertEqual(output.read_bytes(), b'previous font')
        self.assertTrue((self.root / 'sources/build-vf/simple/wenkai/LXGWWenKai-base-Regular.ufo').is_dir())
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertFalse(report['passed'])
        self.assertEqual(report['error'], {'type': 'RuntimeError', 'message': 'synthetic compile failure'})
        self.assertNotIn('output', report)
        self.assertNotIn('cleanup', report)

    def test_fontc_backend_builds_fixture_with_nine_named_instances(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', compiler='fontc', verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        provenance = json.loads(
            (self.root / 'sources/build-vf/simple/wenkai/provenance.json').read_text(encoding='utf-8')
        )
        self.assertTrue(report['passed'], report)
        self.assertEqual(report['compiler'], 'fontc')
        self.assertEqual(provenance['compiler'], 'fontc')
        self.assertIn('fontc', provenance['tool_versions'])
        self.assertIn('--keep-direction', report['compile_command'])
        self.assertIn('--no-production-names', report['compile_command'])
        self.assertTrue(Path(report['compile_command'][0]).name.lower().startswith('fontc'))
        output = self.root / report['output']['path']
        with TTFont(output) as font:
            names = font['name']
            instances = {
                names.getDebugName(item.subfamilyNameID): item.coordinates['wght'] for item in font['fvar'].instances
            }
            self.assertEqual(
                instances,
                {
                    'Thin': 100.0,
                    'ExtraLight': 200.0,
                    'Light': 300.0,
                    'Regular': 400.0,
                    'Medium': 500.0,
                    'SemiBold': 600.0,
                    'Bold': 700.0,
                    'ExtraBold': 800.0,
                    'Black': 900.0,
                },
            )
            with instantiateVariableFont(font, {'wght': 400}) as instance:
                self.assertEqual(set(instance.getGlyphSet().keys()), {'.notdef', 'A', 'B', 'extra'})

    def test_validation_rejects_feature_cmap_meta_metric_and_stat_drift(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', verbose=False))
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        base_path = self.root / 'sources/build-vf/simple/wenkai/LXGWWenKai-base-Regular.ufo'
        base_metrics = simple._collect_base_metrics(base_path)

        with TTFont(output) as font:
            errors = []
            simple._check_cmap_subtables(font, base_metrics, errors)
            self.assertEqual(errors, [])
            next(table for table in font['cmap'].tables if table.format == 4).cmap[0x41] = 'B'
            errors = []
            simple._check_cmap_subtables(font, base_metrics, errors)
            self.assertTrue(any('format 4' in message for message in errors), errors)

        with TTFont(output) as font:
            next(table for table in font['cmap'].tables if table.format == 14).uvsDict[0xFE00] = [(0x41, 'A')]
            errors = []
            simple._check_uvs(font, base_metrics, errors)
            self.assertTrue(any('UVS mapping differs' in message for message in errors), errors)

        with TTFont(output) as font:
            next(
                record for record in font['GSUB'].table.FeatureList.FeatureRecord if record.FeatureTag == 'salt'
            ).FeatureTag = 'xxxx'
            font['GPOS'].table.ScriptList.ScriptRecord[0].ScriptTag = 'zzzz'
            errors = []
            simple._check_layout(font, base_metrics, errors)
            joined = '; '.join(errors)
            self.assertIn('missing', joined)
            self.assertIn('unexpected scripts', joined)
            self.assertIn('unexpected features', joined)

        with TTFont(output) as font:
            errors = []
            simple._check_meta(font, {**base_metrics, 'meta': {'dlng': 'Latn'}}, errors)
            self.assertTrue(any('meta table differs' in message for message in errors), errors)

        with TTFont(output) as font:
            font['vhea'].ascent = 0
            font['vmtx'].metrics['A'] = (999, 0)
            errors = []
            simple._check_vertical(font, base_metrics, errors)
            joined = '; '.join(errors)
            self.assertIn('vhea_ascent mismatch', joined)
            self.assertIn('vmtx advance mismatch', joined)

        with TTFont(output) as font:
            font['STAT'].table.DesignAxisRecord.Axis[0].AxisTag = 'wdth'
            font['STAT'].table.AxisValueCount = 1
            errors = []
            simple._check_stat(font, errors)
            joined = '; '.join(errors)
            self.assertIn('STAT axis tags', joined)
            self.assertIn('STAT AxisValue count mismatch', joined)

        missing_table = self.root / 'missing-stat.ttf'
        with TTFont(output) as font:
            del font['STAT']
            font.save(missing_table)
        with self.assertRaisesRegex(ValueError, 'lacks required tables.*STAT'):
            simple._validate_compiled(missing_table, base_metrics, {})

    @unittest.skipUnless(importlib.util.find_spec('fontmake'), 'fontmake optional extra not installed')
    def test_fontmake_fallback_when_optional_extra_installed(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', compiler='fontmake', verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertTrue(report['passed'], report)
        self.assertEqual(report['compiler'], 'fontmake')
        self.assertIn('fontmake', report['compile_command'])
        self.assertNotIn('fontc', report['compile_command'])

    def test_clean_work_keeps_outputs_provenance_and_reports(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', clean_work=True, verbose=False))
        work = self.root / 'sources/build-vf/simple/wenkai'
        for name in (
            'LXGWWenKai-base-Regular.ufo',
            'LXGWWenKai-Thin.ufo',
            'LXGWWenKai-Black.ufo',
            'wenkai.designspace',
        ):
            self.assertFalse((work / name).exists(), name)
        self.assertTrue((work / 'provenance.json').is_file())
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        self.assertTrue(output.is_file())
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        provenance = json.loads((work / 'provenance.json').read_text(encoding='utf-8'))
        self.assertTrue(report['passed'])
        self.assertTrue(report['cleanup']['complete'])
        self.assertEqual(report['cleanup']['errors'], [])
        self.assertGreater(report['cleanup']['bytes_removed'], 0)
        self.assertEqual(report['cleanup'], provenance['cleanup'])
        self.assertEqual(report['output']['sha256'], simple.fingerprint(output))

        self.assertTrue(simple.build_family(self.root, 'wenkai-mono', verbose=False))
        mono_work = self.root / 'sources/build-vf/simple/wenkai-mono'
        self.assertTrue((mono_work / 'LXGWWenKaiMono-Thin.ufo').is_dir())
        cleanup = simple.clean_family_intermediates(self.root, 'wenkai-mono', verbose=False)
        self.assertTrue(cleanup['complete'])
        self.assertGreater(cleanup['files_removed'], 0)
        self.assertFalse((mono_work / 'LXGWWenKaiMono-Thin.ufo').exists())
        self.assertFalse((mono_work / 'wenkai-mono.designspace').exists())
        self.assertTrue((mono_work / 'provenance.json').is_file())
        mono_report = json.loads(
            (self.root / 'sources/build-vf/reports/simple-wenkai-mono.json').read_text(encoding='utf-8')
        )
        self.assertEqual(mono_report['cleanup'], cleanup)
        self.assertTrue((self.root / 'fonts/VF/WenKaiMonoVF[wght].ttf').is_file())

    def test_pinned_input_mismatch_fails_closed_before_compilation(self):
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'previous font')
        info_path = self.root / 'sources/fontinfo/LXGWWenKai-Regular.plist'
        info_path.write_bytes(info_path.read_bytes() + b'\n')
        with patch.object(simple, '_compile_variable') as compile_mock:
            self.assertFalse(simple.build_family(self.root, 'wenkai', verbose=False))
        compile_mock.assert_not_called()
        self.assertEqual(output.read_bytes(), b'previous font')
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertFalse(report['passed'])
        self.assertIn('hash mismatch', report['error']['message'])

    def test_repository_pins_latest_shared_and_declares_four_families(self):
        metadata = json.loads((REPO / 'sources/upstream-inputs.json').read_text(encoding='utf-8'))
        self.assertEqual(metadata['shared']['commit'], '7ec49cd9538e205f1f849c9eb747dea8c97ded9f')
        self.assertEqual(metadata['sources']['wenkai']['commit'], 'f7d619550cd46ba4bc4c8bdd69bd417cf740bd72')
        self.assertEqual(metadata['sources']['wenkai-gb']['commit'], 'cdc2da2587f4ae2a82dd321f4cb9072574021b32')
        self.assertEqual(set(simple.FAMILIES), {'wenkai', 'wenkai-mono', 'wenkai-gb', 'wenkai-mono-gb'})
        self.assertEqual(
            simple.NAMED_INSTANCES,
            (
                (100, 'Thin'),
                (200, 'ExtraLight'),
                (300, 'Light'),
                (400, 'Regular'),
                (500, 'Medium'),
                (600, 'SemiBold'),
                (700, 'Bold'),
                (800, 'ExtraBold'),
                (900, 'Black'),
            ),
        )
        self.assertTrue((REPO / 'sources/shared/lite/Regular.ufoz').is_file())
        self.assertTrue((REPO / 'sources/shared/gblite/Regular.ufoz').is_file())

    def test_weight_transform_preserves_topology_and_monotonic_area(self):
        font = Font()
        glyph = font.newGlyph('box')
        glyph.width = 500
        glyph.unicodes = [1]
        pen = glyph.getPen()
        pen.moveTo((0, 0))
        pen.lineTo((0, 500))
        pen.lineTo((400, 500))
        pen.lineTo((400, 0))
        pen.closePath()

        def area(item):
            area_pen = AreaPen(None)
            item.draw(area_pen)
            return area_pen.value

        base = copy.deepcopy(glyph)
        thin = copy.deepcopy(glyph)
        black = copy.deepcopy(glyph)
        simple._apply_weight_delta(thin, -15)
        simple._apply_weight_delta(black, 30)
        self.assertEqual(simple._structure_digest(base), simple._structure_digest(thin))
        self.assertEqual(simple._structure_digest(base), simple._structure_digest(black))
        base_area = area(base)
        self.assertLess(abs(area(thin)), abs(base_area))
        self.assertGreater(abs(area(black)), abs(base_area))
        self.assertLess(area(thin), 0)
        self.assertLess(area(base), 0)
        self.assertLess(area(black), 0)


if __name__ == '__main__':
    unittest.main()
