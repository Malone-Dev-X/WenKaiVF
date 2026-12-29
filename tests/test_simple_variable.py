"""Regression tests for the simplified single-base variable WenKai builder."""

import copy
from contextlib import redirect_stderr
import hashlib
import importlib.util
import io
import json
import os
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


def zip_ufo(ufo, target, style='Regular'):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, 'w') as archive:
        for file in ufo.rglob('*'):
            if file.is_file():
                archive.write(file, f'{style}.ufo/' + file.relative_to(ufo).as_posix())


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
                self.assertTrue(simple.build_family(self.root, family_key, curve_build=False, verbose=False))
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
                expected_stat_values = {
                    '100': {'name': 'Thin', 'flags': 0},
                    '200': {'name': 'ExtraLight', 'flags': 0},
                    '300': {'name': 'Light', 'flags': 0},
                    '400': {'name': 'Regular', 'flags': 2},
                    '500': {'name': 'Medium', 'flags': 0},
                    '600': {'name': 'SemiBold', 'flags': 0},
                    '700': {'name': 'Bold', 'flags': 0},
                    '800': {'name': 'ExtraBold', 'flags': 0},
                    '900': {'name': 'Black', 'flags': 0},
                }
                self.assertEqual(report['checks']['stat']['axis_values'], 9)
                self.assertEqual(report['checks']['stat']['values'], expected_stat_values)
                self.assertEqual(report['stat_postprocess']['axis_values'], 9)
                self.assertIsInstance(report['stat_postprocess']['seconds'], (int, float))
                self.assertGreaterEqual(report['stat_postprocess']['seconds'], 0)
                self.assertEqual(
                    report['stat_postprocess']['values'],
                    [
                        {'weight': weight, 'name': entry['name'], 'flags': entry['flags']}
                        for weight, entry in ((int(key), value) for key, value in expected_stat_values.items())
                    ],
                )
                expected_master_keys = {'weight', 'style', 'path', 'offset', 'adjusted_offsets', 'seconds'}
                for style in ('Regular', 'Thin', 'Black'):
                    self.assertEqual(set(report['masters'][style]), expected_master_keys)
                    self.assertEqual(report['masters'][style]['style'], style)
                self.assertEqual(report['transform']['black_base_offset'], simple.BLACK_BASE_OFFSET)
                self.assertEqual(report['transform']['black_contour_budget'], simple.BLACK_CONTOUR_BUDGET)
                self.assertEqual(report['transform']['min_hole_ratio'], simple.MIN_HOLE_RATIO)
                self.assertEqual(report['transform']['min_thin_ratio'], simple.MIN_THIN_RATIO)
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

    def test_build_reports_stage_timings(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        timings = report['timings']
        required = {
            'prepare_base',
            'collect_base_metrics',
            'generate_masters',
            'designspace',
            'compile',
            'validate',
            'validate_parts',
        }
        self.assertGreaterEqual(set(timings), required)
        parts = timings['validate_parts']
        self.assertGreaterEqual(set(parts), {'instantiate', 'sample_areas', 'full_geometry'})
        for value in [timings[key] for key in required - {'validate_parts'}] + [
            parts[key] for key in ('instantiate', 'sample_areas', 'full_geometry')
        ]:
            self.assertIsInstance(value, (int, float))
            self.assertGreaterEqual(value, 0)
        self.assertEqual(timings['compile'], report['compile_seconds'])
        self.assertEqual(timings['validate'], report['validation_seconds'])

    def test_failed_validation_records_validate_timings(self):
        real_check_stat = simple._check_stat

        def failing_check_stat(font, errors):
            summary = real_check_stat(font, errors)
            errors.append('synthetic validation failure')
            return summary

        with patch.object(simple, '_check_stat', side_effect=failing_check_stat):
            self.assertFalse(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertFalse(report['passed'])
        self.assertIn('synthetic validation failure', report['error']['message'])
        self.assertIn('validate', report['timings'])
        self.assertEqual(report['timings']['validate'], report['validation_seconds'])
        self.assertIsInstance(report['validation_seconds'], (int, float))
        self.assertGreaterEqual(report['validation_seconds'], 0)
        parts = report['timings']['validate_parts']
        for key in ('instantiate', 'sample_areas', 'full_geometry'):
            self.assertIn(key, parts)
            self.assertIsInstance(parts[key], (int, float))
            self.assertGreaterEqual(parts[key], 0)

    def test_use_parallel_truth_table_requires_multicore_for_auto(self):
        threshold = simple.PARALLEL_GLYPH_THRESHOLD
        with patch.object(simple.os, 'cpu_count', return_value=4):
            self.assertFalse(simple._use_parallel(None, threshold - 1))
            self.assertTrue(simple._use_parallel(None, threshold))
            self.assertFalse(simple._use_parallel(1, threshold * 2))
            self.assertTrue(simple._use_parallel(2, 1))
        with patch.object(simple.os, 'cpu_count', return_value=1):
            self.assertFalse(simple._use_parallel(None, threshold))
            self.assertTrue(simple._use_parallel(2, 1))
        with patch.object(simple.os, 'cpu_count', return_value=None):
            self.assertFalse(simple._use_parallel(None, threshold))
        self.assertFalse(simple._use_parallel(0, threshold * 2))

    def test_non_positive_jobs_fails_closed_and_cli_rejects(self):
        for jobs in (0, -2):
            with self.subTest(jobs=jobs):
                with patch.object(simple, '_compile_variable') as compile_mock:
                    self.assertFalse(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False, jobs=jobs))
                compile_mock.assert_not_called()
                report = json.loads(
                    (self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8')
                )
                self.assertFalse(report['passed'])
                self.assertEqual(report['error']['type'], 'ValueError')
                self.assertIn('jobs must be >= 1', report['error']['message'])
        with patch.object(sys, 'argv', ['build_simple_variable.py', '--jobs', '0']):
            with redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as raised:
                    simple.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn('jobs must be >= 1', stderr.getvalue())

    def test_stat_postprocess_fails_closed_on_existing_axis_values(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertEqual(report['stat_postprocess']['axis_values'], 9)
        self.assertIsInstance(report['stat_postprocess']['seconds'], (int, float))
        self.assertGreaterEqual(report['stat_postprocess']['seconds'], 0)
        copy_path = self.root / 'existing-stat.ttf'
        copy_path.write_bytes((self.root / report['output']['path']).read_bytes())
        with self.assertRaisesRegex(ValueError, 'already has STAT AxisValue records'):
            simple._add_stat_axis_values(copy_path)
        with TTFont(copy_path) as font:
            stat = font['STAT'].table
            records = stat.AxisValueArray.AxisValue
            self.assertEqual(stat.AxisValueCount, 9)
            self.assertEqual(len(records), 9)
            self.assertEqual(sorted(record.Value for record in records), list(range(100, 1000, 100)))

    def test_parallel_build_matches_sequential_fixture(self):
        report_path = self.root / 'sources/build-vf/reports/simple-wenkai.json'
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False, jobs=1))
        sequential = json.loads(report_path.read_text(encoding='utf-8'))
        self.assertTrue(sequential['passed'], sequential)
        self.assertEqual(sequential['errors'], [])
        self.assertEqual(sequential['jobs'], 1)

        calls = []
        real_pool = simple.ProcessPoolExecutor

        def recording_pool(*args, **kwargs):
            calls.append(kwargs.get('max_workers'))
            return real_pool(*args, **kwargs)

        with patch.object(simple, 'ProcessPoolExecutor', side_effect=recording_pool):
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False, jobs=2))
        self.assertEqual(calls, [2, min(2, os.cpu_count() or 1)])
        parallel = json.loads(report_path.read_text(encoding='utf-8'))
        self.assertTrue(parallel['passed'], parallel)
        self.assertEqual(parallel['errors'], [])
        self.assertEqual(parallel['jobs'], 2)
        self.assertEqual(parallel['checks']['errors'], [])
        self.assertEqual(parallel['checks']['stat'], sequential['checks']['stat'])
        self.assertEqual(parallel['checks']['sample_areas'], sequential['checks']['sample_areas'])
        for weight in (100, 400, 900):
            key = f'full_geometry_{weight}'
            self.assertIn(key, parallel['checks'])
            self.assertEqual(parallel['checks'][key], sequential['checks'][key])
        self.assertEqual(
            [key for key in parallel['checks'] if key.startswith('full_geometry_')],
            [key for key in sequential['checks'] if key.startswith('full_geometry_')],
        )
        for style in ('Regular', 'Thin', 'Black'):
            self.assertEqual(
                {key: value for key, value in parallel['masters'][style].items() if key != 'seconds'},
                {key: value for key, value in sequential['masters'][style].items() if key != 'seconds'},
            )
        required = {
            'prepare_base',
            'collect_base_metrics',
            'generate_masters',
            'designspace',
            'compile',
            'validate',
            'validate_parts',
        }
        for report in (sequential, parallel):
            self.assertGreaterEqual(set(report['timings']), required)
            self.assertGreaterEqual(
                set(report['timings']['validate_parts']), {'instantiate', 'sample_areas', 'full_geometry'}
            )
            self.assertEqual(report['timings']['compile'], report['compile_seconds'])
            self.assertEqual(report['timings']['validate'], report['validation_seconds'])

        with patch.object(simple, 'ProcessPoolExecutor') as pool_mock:
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
            pool_mock.assert_not_called()
        automatic = json.loads(report_path.read_text(encoding='utf-8'))
        self.assertTrue(automatic['passed'], automatic)
        self.assertEqual(automatic['errors'], [])
        self.assertEqual(automatic['jobs'], 'auto')
        self.assertEqual(automatic['checks']['sample_areas'], sequential['checks']['sample_areas'])

    def test_failed_build_preserves_previous_output_and_machine_report(self):
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b'previous font')
        with patch.object(simple, '_compile_variable', side_effect=RuntimeError('synthetic compile failure')):
            self.assertFalse(simple.build_family(self.root, 'wenkai', curve_build=False, clean_work=True, verbose=False))
        self.assertEqual(output.read_bytes(), b'previous font')
        self.assertTrue((self.root / 'sources/build-vf/simple/wenkai/LXGWWenKai-base-Regular.ufo').is_dir())
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertFalse(report['passed'])
        self.assertEqual(report['error'], {'type': 'RuntimeError', 'message': 'synthetic compile failure'})
        self.assertNotIn('output', report)
        self.assertNotIn('cleanup', report)

    def test_fontc_backend_builds_fixture_with_nine_named_instances(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, compiler='fontc', verbose=False))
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
        self.assertEqual(report['stat_postprocess']['axis_values'], 9)
        self.assertIsInstance(report['stat_postprocess']['seconds'], (int, float))
        self.assertGreaterEqual(report['stat_postprocess']['seconds'], 0)
        expected_master_keys = {'weight', 'style', 'path', 'offset', 'adjusted_offsets', 'seconds', 'sha256'}
        for style in ('Regular', 'Thin', 'Black'):
            self.assertEqual(set(provenance['masters'][style]), expected_master_keys)
            self.assertEqual(provenance['masters'][style]['style'], style)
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
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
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

        with TTFont(output) as font:
            errors = []
            summary = simple._check_stat(font, errors)
            self.assertEqual(errors, [])
            self.assertEqual(summary['axis_values'], 9)
            self.assertEqual(summary['values'][400], {'name': 'Regular', 'flags': 2})
            self.assertEqual(summary['values'][100], {'name': 'Thin', 'flags': 0})

        with TTFont(output) as font:
            values = font['STAT'].table.AxisValueArray.AxisValue
            next(record for record in values if record.Value == 400).Value = 123
            errors = []
            simple._check_stat(font, errors)
            self.assertTrue(any('STAT AxisValue coordinates' in message for message in errors), errors)
            self.assertTrue(any('123' in message for message in errors), errors)

        with TTFont(output) as font:
            values = font['STAT'].table.AxisValueArray.AxisValue
            name_ids = {instance.coordinates['wght']: instance.subfamilyNameID for instance in font['fvar'].instances}
            next(record for record in values if record.Value == 100).ValueNameID = name_ids[900]
            errors = []
            simple._check_stat(font, errors)
            self.assertTrue(any('STAT AxisValue name mismatch at 100' in message for message in errors), errors)

        with TTFont(output) as font:
            values = font['STAT'].table.AxisValueArray.AxisValue
            next(record for record in values if record.Value == 400).Flags = 0
            next(record for record in values if record.Value == 100).Flags = 2
            errors = []
            simple._check_stat(font, errors)
            joined = '; '.join(errors)
            self.assertIn('STAT AxisValue flags mismatch at 400', joined)
            self.assertIn('STAT AxisValue flags mismatch at 100', joined)

        for coordinate, flags in ((400, 0x0003), (100, 0x0001)):
            with self.subTest(coordinate=coordinate, flags=flags):
                with TTFont(output) as font:
                    values = font['STAT'].table.AxisValueArray.AxisValue
                    next(record for record in values if record.Value == coordinate).Flags = flags
                    errors = []
                    simple._check_stat(font, errors)
                    joined = '; '.join(errors)
                    self.assertIn(f'STAT AxisValue flags mismatch at {coordinate}', joined)

        with TTFont(output) as font:
            values = font['STAT'].table.AxisValueArray.AxisValue
            record = next(record for record in values if record.Value == 200)
            record.Format = 2
            del record.Value
            errors = []
            simple._check_stat(font, errors)
            self.assertTrue(any('STAT AxisValue coordinates' in message for message in errors), errors)

        missing_table = self.root / 'missing-stat.ttf'
        with TTFont(output) as font:
            del font['STAT']
            font.save(missing_table)
        with self.assertRaisesRegex(ValueError, 'lacks required tables.*STAT'):
            simple._validate_compiled(missing_table, base_metrics, {})

    @unittest.skipUnless(importlib.util.find_spec('fontmake'), 'fontmake optional extra not installed')
    def test_fontmake_fallback_when_optional_extra_installed(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, compiler='fontmake', verbose=False))
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertTrue(report['passed'], report)
        self.assertEqual(report['compiler'], 'fontmake')
        self.assertIn('fontmake', report['compile_command'])
        self.assertNotIn('fontc', report['compile_command'])
        self.assertEqual(report['checks']['stat']['axis_values'], 9)
        self.assertEqual(report['stat_postprocess']['axis_values'], 9)

    def test_clean_work_keeps_outputs_provenance_and_reports(self):
        self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=False, clean_work=True, verbose=False))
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

        self.assertTrue(simple.build_family(self.root, 'wenkai-mono', curve_build=False, verbose=False))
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
            self.assertFalse(simple.build_family(self.root, 'wenkai', curve_build=False, verbose=False))
        compile_mock.assert_not_called()
        self.assertEqual(output.read_bytes(), b'previous font')
        report = json.loads((self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8'))
        self.assertFalse(report['passed'])
        self.assertIn('hash mismatch', report['error']['message'])

    def test_repository_pins_latest_shared_and_declares_four_families(self):
        metadata = json.loads((REPO / 'sources/upstream-inputs.json').read_text(encoding='utf-8'))
        self.assertEqual(metadata['shared']['commit'], '7ec49cd9538e205f1f849c9eb747dea8c97ded9f')
        self.assertEqual(metadata['sources']['wenkai']['commit'], 'b3c80faad2a95745a1733ca96efabf3c169b3746')
        self.assertEqual(metadata['sources']['wenkai-gb']['commit'], '8b36fb73ccc1df2a7c21329bf62ca21cbe54e97a')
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

    def test_curve_build_branch_delegates_atomically_and_records_provenance(self):
        calls = {}

        def fake_curve_build(root, family_key, *, work, output, base_path, base_metrics, **kwargs):
            calls['family'] = family_key
            calls['work'] = work
            calls['base_metrics'] = base_metrics
            output.write_bytes(b'curve-font')
            designspace = work / 'wenkai-curves.designspace'
            designspace.write_text('<designspace/>', encoding='utf-8')
            return {
                'masters': [
                    (100, 'Thin', base_path),
                    (400, 'Regular', base_path),
                    (500, 'Medium', base_path),
                    (900, 'Black', base_path),
                ],
                'generated': {},
                'designspace': designspace,
                'transform': {'method': 'curve-test'},
                'compile_seconds': 1.5,
                'validation_seconds': 0.5,
            }

        baseline = self.root / 'sources/build-vf/curves/wenkai-v0.1.0.ttf'
        baseline.parent.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(b'baseline-font')
        with patch.object(simple.curves, 'build_family_curves', side_effect=fake_curve_build):
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=True, verbose=False))
        report = json.loads(
            (self.root / 'sources/build-vf/reports/simple-wenkai.json').read_text(encoding='utf-8')
        )
        self.assertTrue(report['passed'], report)
        self.assertEqual(report['transform']['method'], 'curve-test')
        self.assertEqual(report['compile_seconds'], 1.5)
        self.assertEqual(report['validation_seconds'], 0.5)
        output = self.root / 'fonts/VF/WenKaiVF[wght].ttf'
        self.assertEqual(output.read_bytes(), b'curve-font')
        provenance = json.loads(
            (self.root / 'sources/build-vf/simple/wenkai/provenance.json').read_text(encoding='utf-8')
        )
        self.assertEqual(provenance['transform']['method'], 'curve-test')
        self.assertIn('skia-pathops', provenance['tool_versions'])
        self.assertEqual(calls['family'], 'wenkai')

    def test_curve_cache_invalidated_when_upstream_inputs_change(self):
        def fake_curve_build(root, family_key, *, work, output, base_path, base_metrics, **kwargs):
            output.write_bytes(b'curve-font')
            designspace = work / 'wenkai-curves.designspace'
            designspace.write_text('<designspace/>', encoding='utf-8')
            return {
                'masters': [(400, 'Regular', base_path)],
                'generated': {},
                'designspace': designspace,
                'transform': {'method': 'curve-test'},
                'compile_seconds': 0.1,
                'validation_seconds': 0.1,
            }

        baseline = self.root / 'sources/build-vf/curves/wenkai-v0.1.0.ttf'
        baseline.parent.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(b'baseline-font')
        work = self.root / 'sources/build-vf/simple/wenkai'
        with patch.object(simple.curves, 'build_family_curves', side_effect=fake_curve_build):
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=True, verbose=False))
        marker_path = work / 'curve-inputs.json'
        self.assertTrue(marker_path.is_file())
        sentinel = work / 'curve-sentinel.cache'
        sentinel.write_text('cached', encoding='utf-8')
        with patch.object(simple.curves, 'build_family_curves', side_effect=fake_curve_build):
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=True, verbose=False))
        self.assertTrue(sentinel.is_file())
        upstream = self.root / 'sources/upstream-inputs.json'
        upstream.write_text(upstream.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        with patch.object(simple.curves, 'build_family_curves', side_effect=fake_curve_build):
            self.assertTrue(simple.build_family(self.root, 'wenkai', curve_build=True, verbose=False))
        self.assertFalse(sentinel.exists())
        self.assertTrue(marker_path.is_file())

if __name__ == '__main__':
    unittest.main()
