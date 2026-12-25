"""Tests for the scheduled upstream input monitor."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from sources import check_upstream_updates as watch

SHARED_PIN = watch.UpstreamPin('shared', 'lxgw/LxgwWenKai-shared', 'a' * 40)
WENKAI_GB_PIN = watch.UpstreamPin('wenkai-gb', 'lxgw/LxgwWenkaiGB', 'b' * 40)
HEAD = 'c' * 40


class FakeGetClient:
    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def get(self, path: str) -> Any:
        self.calls.append(path)
        if path not in self.responses:
            raise AssertionError(f'unexpected GET {path}')
        return self.responses[path]


class FakeGitHubClient(watch.GitHubClient):
    def __init__(self, upstream: dict[str, dict[str, Any]] | None = None, issue: dict[str, Any] | None = None) -> None:
        super().__init__(token='test-token')
        self.upstream = upstream or {}
        self.issue: dict[str, Any] | None = copy.deepcopy(issue)
        self.calls: list[tuple[str, str, Any]] = []
        self.next_issue_number = 1 if self.issue is None else int(self.issue['number']) + 1

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, path, copy.deepcopy(payload)))
        for repo, data in self.upstream.items():
            if path == f'/repos/{repo}/commits?per_page=1':
                return [{'sha': data['head']}]
            if path == f'/repos/{repo}/compare/{data["pinned"]}...{data["head"]}':
                return copy.deepcopy(data['compare'])
        if method == 'GET' and path == f'/repos/test/repo/labels/{watch.ISSUE_LABEL}':
            return {'name': watch.ISSUE_LABEL}
        if method == 'GET' and path.startswith('/repos/test/repo/issues?'):
            if self.issue is not None and self.issue.get('state', 'open') == 'open':
                return [copy.deepcopy(self.issue)]
            return []
        if method == 'POST' and path == '/repos/test/repo/issues':
            assert payload is not None
            number = self.next_issue_number
            self.next_issue_number += 1
            self.issue = {
                'number': number,
                'title': payload.get('title'),
                'body': payload.get('body'),
                'labels': [{'name': label} for label in payload.get('labels', [])],
                'state': 'open',
                'html_url': f'https://github.com/test/repo/issues/{number}',
            }
            return copy.deepcopy(self.issue)
        if method == 'PATCH' and self.issue is not None and path == f'/repos/test/repo/issues/{self.issue["number"]}':
            assert payload is not None
            self.issue.update(payload)
            return copy.deepcopy(self.issue)
        if (
            method == 'POST'
            and self.issue is not None
            and path == f'/repos/test/repo/issues/{self.issue["number"]}/comments'
        ):
            return {'id': 1}
        raise AssertionError(f'unexpected {method} {path}')


def make_compare(files: list[dict[str, str]], *, status: str = 'ahead') -> dict[str, Any]:
    return {
        'status': status,
        'ahead_by': 2,
        'html_url': 'https://github.com/lxgw/example/compare/base...head',
        'files': files,
    }


def make_issue() -> dict[str, Any]:
    return {
        'number': 3,
        'title': watch.ISSUE_TITLE,
        'body': 'old body',
        'state': 'open',
        'html_url': 'https://github.com/test/repo/issues/3',
    }


class UpstreamWatchTests(unittest.TestCase):
    def test_repo_slug_from_url(self) -> None:
        self.assertEqual(
            watch.repo_slug_from_url('https://github.com/lxgw/LxgwWenKai-shared.git'), 'lxgw/LxgwWenKai-shared'
        )
        self.assertEqual(watch.repo_slug_from_url('https://github.com/lxgw/LxgwWenkaiGB'), 'lxgw/LxgwWenkaiGB')
        with self.assertRaises(ValueError):
            watch.repo_slug_from_url('https://github.com/only-owner')

    def test_load_pins_checks_metadata_and_gitlink(self) -> None:
        metadata = {
            'schema': 1,
            'shared': {'url': 'https://github.com/lxgw/LxgwWenKai-shared.git', 'commit': 'a' * 40},
            'sources': {'wenkai-gb': {'url': 'https://github.com/lxgw/LxgwWenkaiGB', 'commit': 'b' * 40}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sources').mkdir(parents=True)
            (root / 'sources' / 'upstream-inputs.json').write_text(json.dumps(metadata), encoding='utf-8')
            with patch.object(watch, 'read_gitlink', return_value='a' * 40):
                self.assertEqual(watch.load_pins(root), [SHARED_PIN, WENKAI_GB_PIN])
            with patch.object(watch, 'read_gitlink', return_value='c' * 40):
                with self.assertRaises(ValueError):
                    watch.load_pins(root)

    def test_relevant_path_filtering(self) -> None:
        cases = [
            ('shared', 'lite/Regular.ufoz', True),
            ('shared', 'gblite/features.fea', True),
            ('shared', 'fulldiff/Regular.ufoz', True),
            ('shared', 'monolgc/Regular.ufo/glyphs/A_.glif', True),
            ('shared', 'OFL.txt', True),
            ('shared', 'README.md', False),
            ('shared', 'scripts/post.py', False),
            ('wenkai', 'sources/fontinfo/LXGWWenKai-Regular.plist', True),
            ('wenkai', 'OFL.txt', True),
            ('wenkai', 'README.md', False),
            ('wenkai-gb', 'documentation/dlig-han.pdf', False),
            ('wenkai-gb', 'lite/Regular.ufoz', False),
        ]
        for key, path, expected in cases:
            with self.subTest(key=key, path=path):
                self.assertEqual(watch.is_relevant_path(key, path), expected)

    def test_select_changes_filters_and_tracks_renames(self) -> None:
        raw = [
            {'filename': 'lite/Regular.ufoz', 'status': 'modified'},
            {'filename': 'README.md', 'status': 'modified'},
            {'filename': 'docs/OFL.txt', 'status': 'renamed', 'previous_filename': 'OFL.txt'},
            {'filename': 'sources/fontinfo/X.plist', 'status': 'added'},
            {'bad': 'entry'},
        ]
        relevant, ignored = watch.select_changes('shared', raw)
        self.assertEqual([entry.filename for entry in relevant], ['lite/Regular.ufoz', 'docs/OFL.txt'])
        self.assertEqual(relevant[1].previous_filename, 'OFL.txt')
        self.assertEqual(ignored, 2)

    def test_check_repo_ignores_non_input_commits(self) -> None:
        compare_path = f'/repos/{WENKAI_GB_PIN.repo}/compare/{WENKAI_GB_PIN.commit}...{HEAD}'
        client = FakeGetClient({
            f'/repos/{WENKAI_GB_PIN.repo}/commits?per_page=1': [{'sha': HEAD}],
            compare_path: make_compare([
                {'filename': 'README.md', 'status': 'modified'},
                {'filename': 'documentation/dlig-han.pdf', 'status': 'added'},
            ]),
        })
        update = watch.check_repo(client, WENKAI_GB_PIN)
        self.assertIsNotNone(update)
        assert update is not None
        self.assertFalse(update.is_relevant)
        self.assertEqual(update.relevant_files, ())
        self.assertEqual(update.ignored_files, 2)

    def test_check_repo_flags_relevant_and_diverged_updates(self) -> None:
        compare_path = f'/repos/{SHARED_PIN.repo}/compare/{SHARED_PIN.commit}...{HEAD}'
        client = FakeGetClient({
            f'/repos/{SHARED_PIN.repo}/commits?per_page=1': [{'sha': HEAD}],
            compare_path: make_compare([
                {'filename': 'lite/Regular.ufoz', 'status': 'modified'},
                {'filename': 'README.md', 'status': 'modified'},
            ]),
        })
        update = watch.check_repo(client, SHARED_PIN)
        self.assertIsNotNone(update)
        assert update is not None
        self.assertTrue(update.is_relevant)
        self.assertEqual(len(update.relevant_files), 1)
        self.assertEqual(update.relevant_files[0].filename, 'lite/Regular.ufoz')
        self.assertEqual(update.ignored_files, 1)
        self.assertFalse(update.requires_review)

        diverged_client = FakeGetClient({
            f'/repos/{SHARED_PIN.repo}/commits?per_page=1': [{'sha': HEAD}],
            compare_path: make_compare([], status='diverged'),
        })
        diverged = watch.check_repo(diverged_client, SHARED_PIN)
        self.assertIsNotNone(diverged)
        assert diverged is not None
        self.assertTrue(diverged.requires_review)
        self.assertTrue(diverged.is_relevant)

        same_client = FakeGetClient({f'/repos/{SHARED_PIN.repo}/commits?per_page=1': [{'sha': SHARED_PIN.commit}]})
        self.assertIsNone(watch.check_repo(same_client, SHARED_PIN))
        self.assertEqual(len(same_client.calls), 1)

    def test_render_issue_body_lists_details_without_timestamp(self) -> None:
        update = watch.RepoUpdate(
            pin=SHARED_PIN,
            head=HEAD,
            status='ahead',
            ahead_by=3,
            compare_url='https://github.com/lxgw/LxgwWenKai-shared/compare/a...c',
            relevant_files=(
                watch.ChangedFile('lite/Regular.ufoz', 'modified'),
                watch.ChangedFile('docs/OFL.txt', 'renamed', 'OFL.txt'),
            ),
            ignored_files=4,
        )
        body = watch.render_issue_body([update])
        self.assertEqual(body, watch.render_issue_body([update]))
        self.assertIn('lxgw/LxgwWenKai-shared', body)
        self.assertIn('lite/Regular.ufoz', body)
        self.assertIn('原路径 `OFL.txt`', body)
        self.assertIn(update.compare_url, body)
        self.assertNotIn('检查时间', body)

    def test_watch_creates_updates_and_closes_issue(self) -> None:
        compare = make_compare([
            {'filename': 'lite/Regular.ufoz', 'status': 'modified'},
            {'filename': 'README.md', 'status': 'modified'},
        ])
        upstream: dict[str, dict[str, Any]] = {
            SHARED_PIN.repo: {'pinned': SHARED_PIN.commit, 'head': HEAD, 'compare': compare}
        }
        client = FakeGitHubClient(upstream)
        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            created = watch.run_watch(REPO, 'test/repo', None, client=client)
        self.assertEqual(created.issue_action, 'created')
        self.assertEqual(created.issue_url, 'https://github.com/test/repo/issues/1')
        self.assertEqual(len(created.updates), 1)
        self.assertIsNotNone(client.issue)
        assert client.issue is not None
        self.assertEqual(client.issue['state'], 'open')
        self.assertIn('lite/Regular.ufoz', client.issue['body'])
        self.assertEqual(client.issue['labels'], [{'name': watch.ISSUE_LABEL}])

        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            unchanged = watch.run_watch(REPO, 'test/repo', None, client=client)
        self.assertEqual(unchanged.issue_action, 'unchanged')
        patch_calls = [call for call in client.calls if call[0] == 'PATCH']
        self.assertEqual(patch_calls, [])

        new_head = 'd' * 40
        upstream[SHARED_PIN.repo]['head'] = new_head
        upstream[SHARED_PIN.repo]['compare'] = make_compare([
            {'filename': 'lite/Regular.ufoz', 'status': 'modified'},
            {'filename': 'gblite/Regular.ufoz', 'status': 'modified'},
        ])
        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            updated = watch.run_watch(REPO, 'test/repo', None, client=client)
        self.assertEqual(updated.issue_action, 'updated')
        self.assertIn(new_head, client.issue['body'])
        self.assertIn('gblite/Regular.ufoz', client.issue['body'])

        caught_up = watch.UpstreamPin('shared', SHARED_PIN.repo, new_head)
        with patch.object(watch, 'load_pins', return_value=[caught_up]):
            closed = watch.run_watch(REPO, 'test/repo', None, client=client)
        self.assertEqual(closed.issue_action, 'closed')
        self.assertEqual(closed.updates, ())
        self.assertEqual(client.issue['state'], 'closed')
        actions = [(method, path) for method, path, _ in client.calls]
        self.assertIn(('POST', '/repos/test/repo/issues/1/comments'), actions)
        self.assertIn(('PATCH', '/repos/test/repo/issues/1'), actions)

    def test_run_watch_handles_existing_issue_and_dry_run(self) -> None:
        upstream: dict[str, dict[str, Any]] = {
            SHARED_PIN.repo: {
                'pinned': SHARED_PIN.commit,
                'head': HEAD,
                'compare': make_compare([{'filename': 'lite/Regular.ufoz', 'status': 'modified'}]),
            }
        }
        no_issue_client = FakeGitHubClient(upstream)
        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            result = watch.run_watch(REPO, 'test/repo', None, dry_run=True, client=no_issue_client)
        self.assertEqual(result.issue_action, 'dry-run')
        self.assertIsNone(result.issue_url)
        self.assertTrue(all(method == 'GET' for method, _, _ in no_issue_client.calls))
        self.assertFalse(any('/issues' in path for _, path, _ in no_issue_client.calls))
        self.assertIn('检测到上游输入更新', result.summary)
        self.assertIn('预演', result.summary)

        existing_client = FakeGitHubClient(upstream, issue=make_issue())
        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            updated = watch.run_watch(REPO, 'test/repo', None, client=existing_client)
        self.assertEqual(updated.issue_action, 'updated')
        self.assertEqual(updated.issue_url, 'https://github.com/test/repo/issues/3')
        self.assertIsNotNone(existing_client.issue)
        assert existing_client.issue is not None
        self.assertIn('lite/Regular.ufoz', existing_client.issue['body'])

        no_update_client = FakeGitHubClient({
            SHARED_PIN.repo: {'pinned': SHARED_PIN.commit, 'head': SHARED_PIN.commit, 'compare': {}}
        })
        with patch.object(watch, 'load_pins', return_value=[SHARED_PIN]):
            none = watch.run_watch(REPO, 'test/repo', None, client=no_update_client)
        self.assertEqual(none.issue_action, 'none')
        self.assertIsNone(none.issue_url)
        self.assertEqual(
            [(method, path) for method, path, _ in no_update_client.calls],
            [
                ('GET', f'/repos/{SHARED_PIN.repo}/commits?per_page=1'),
                ('GET', f'/repos/test/repo/issues?state=open&labels={watch.ISSUE_LABEL}&per_page=100'),
            ],
        )


if __name__ == '__main__':
    unittest.main()
