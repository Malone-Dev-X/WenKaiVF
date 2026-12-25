#!/usr/bin/env python3
"""Watch pinned lxgw upstream repositories and track relevant updates in one issue."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol
from urllib.error import HTTPError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
INPUTS_PATH = Path('sources/upstream-inputs.json')
SHARED_GITLINK_PATH = 'sources/shared'
ISSUE_LABEL = 'upstream-update'
ISSUE_TITLE = '上游输入有更新 / Upstream inputs updated'
SHARED_INPUT_PREFIXES = ('lite/', 'gblite/', 'fulldiff/', 'monolgc/')
SOURCE_INPUT_PREFIXES = ('sources/fontinfo/',)
DEFAULT_API_URL = 'https://api.github.com'
REVIEW_STATUSES = frozenset({'diverged', 'behind'})
MAX_FILES_SHOWN = 50


@dataclass(frozen=True)
class UpstreamPin:
    key: str
    repo: str
    commit: str


@dataclass(frozen=True)
class ChangedFile:
    filename: str
    status: str
    previous_filename: str | None = None


@dataclass(frozen=True)
class RepoUpdate:
    pin: UpstreamPin
    head: str
    status: str
    ahead_by: int
    compare_url: str
    relevant_files: tuple[ChangedFile, ...]
    ignored_files: int

    @property
    def requires_review(self) -> bool:
        return self.status in REVIEW_STATUSES

    @property
    def is_relevant(self) -> bool:
        return bool(self.relevant_files) or self.requires_review


@dataclass(frozen=True)
class WatchResult:
    updates: tuple[RepoUpdate, ...]
    issue_url: str | None
    issue_action: str
    summary: str


class GetClient(Protocol):
    def get(self, path: str) -> Any: ...


class GitHubAPIError(RuntimeError):
    def __init__(self, method: str, path: str, status: int, detail: str) -> None:
        super().__init__(f'GitHub API {method} {path} failed with HTTP {status}: {detail}')
        self.status = status


class GitHubClient:
    def __init__(self, token: str | None = None, api_url: str = DEFAULT_API_URL) -> None:
        self.token = token
        self.api_url = api_url.rstrip('/')

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        url = f'{self.api_url}/{path.lstrip("/")}'
        headers = {
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'WenKaiVF-upstream-watch',
        }
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        data = None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(payload).encode('utf-8')
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=30) as response:
                body = response.read().decode('utf-8')
        except HTTPError as error:
            detail = error.read().decode('utf-8', errors='replace')[:1000]
            raise GitHubAPIError(method, path, error.code, detail) from error
        if not body.strip():
            return None
        return json.loads(body)

    def get(self, path: str) -> Any:
        return self.request('GET', path)

    def post(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request('POST', path, payload)

    def patch(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request('PATCH', path, payload)


def repo_slug_from_url(url: str) -> str:
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split('/') if part]
    if len(parts) < 2:
        raise ValueError(f'Unsupported repository URL: {url}')
    owner = parts[0]
    repo = parts[1].removesuffix('.git')
    if not owner or not repo:
        raise ValueError(f'Unsupported repository URL: {url}')
    return f'{owner}/{repo}'


def read_gitlink(root: Path, path: str = SHARED_GITLINK_PATH) -> str:
    result = subprocess.run(
        ['git', '-C', str(root), 'ls-tree', 'HEAD', '--', path], check=True, capture_output=True, text=True
    )
    for line in result.stdout.splitlines():
        parts = line.split('\t', 1)
        meta = parts[0].split()
        if len(parts) == 2 and parts[1] == path and len(meta) == 3 and meta[0] == '160000' and meta[1] == 'commit':
            if re.fullmatch(r'[0-9a-f]{40}', meta[2]):
                return meta[2]
    raise ValueError(f'Git tree entry {path} is not a submodule gitlink.')


def load_pins(root: Path = ROOT) -> list[UpstreamPin]:
    metadata = json.loads((root / INPUTS_PATH).read_text(encoding='utf-8'))
    if not isinstance(metadata, dict) or metadata.get('schema') != 1:
        raise ValueError('Unsupported upstream input metadata schema.')
    shared = metadata.get('shared')
    sources = metadata.get('sources')
    if not isinstance(shared, dict) or not isinstance(sources, dict):
        raise ValueError('Upstream input metadata lacks shared or sources sections.')
    shared_commit = shared.get('commit')
    shared_url = shared.get('url')
    if not isinstance(shared_commit, str) or not isinstance(shared_url, str):
        raise ValueError('Upstream input metadata has an invalid shared entry.')
    actual_gitlink = read_gitlink(root)
    if actual_gitlink != shared_commit:
        raise ValueError(f'sources/shared gitlink {actual_gitlink} does not match pinned {shared_commit}')
    pins = [UpstreamPin('shared', repo_slug_from_url(shared_url), shared_commit)]
    for key, entry in sources.items():
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get('commit'), str)
            or not isinstance(entry.get('url'), str)
        ):
            raise ValueError(f'Upstream input metadata has an invalid source entry: {key}')
        pins.append(UpstreamPin(str(key), repo_slug_from_url(entry['url']), entry['commit']))
    return pins


def is_relevant_path(key: str, path: str) -> bool:
    if path == 'OFL.txt':
        return True
    if key == 'shared':
        return path.startswith(SHARED_INPUT_PREFIXES)
    return path.startswith(SOURCE_INPUT_PREFIXES)


def select_changes(key: str, raw_files: list[Any]) -> tuple[tuple[ChangedFile, ...], int]:
    relevant: list[ChangedFile] = []
    ignored = 0
    for raw in raw_files:
        if not isinstance(raw, dict):
            continue
        filename = raw.get('filename')
        if not isinstance(filename, str) or not filename:
            continue
        status = raw.get('status')
        status_text = status if isinstance(status, str) else 'modified'
        previous_raw = raw.get('previous_filename')
        previous = previous_raw if isinstance(previous_raw, str) else None
        if is_relevant_path(key, filename) or (previous is not None and is_relevant_path(key, previous)):
            relevant.append(ChangedFile(filename, status_text, previous))
        else:
            ignored += 1
    return tuple(relevant), ignored


def latest_head(client: GetClient, repo: str) -> str:
    commits = client.get(f'/repos/{repo}/commits?per_page=1')
    if not isinstance(commits, list) or not commits:
        raise RuntimeError(f'Upstream repository {repo} returned no commits.')
    first = commits[0]
    sha = first.get('sha') if isinstance(first, dict) else None
    if not isinstance(sha, str) or not sha:
        raise RuntimeError(f'Upstream repository {repo} returned an invalid commit payload.')
    return sha


def check_repo(client: GetClient, pin: UpstreamPin) -> RepoUpdate | None:
    head = latest_head(client, pin.repo)
    if head == pin.commit:
        return None
    compare = client.get(f'/repos/{pin.repo}/compare/{pin.commit}...{head}')
    if not isinstance(compare, dict):
        raise RuntimeError(f'Upstream repository {pin.repo} returned an invalid compare payload.')
    status_raw = compare.get('status')
    status = status_raw if isinstance(status_raw, str) else 'unknown'
    ahead_raw = compare.get('ahead_by')
    ahead_by = ahead_raw if isinstance(ahead_raw, int) else 0
    files_raw = compare.get('files')
    files = files_raw if isinstance(files_raw, list) else []
    relevant, ignored = select_changes(pin.key, files)
    html_url_raw = compare.get('html_url')
    fallback_url = f'https://github.com/{pin.repo}/compare/{pin.commit}...{head}'
    compare_url = html_url_raw if isinstance(html_url_raw, str) and html_url_raw else fallback_url
    return RepoUpdate(
        pin=pin,
        head=head,
        status=status,
        ahead_by=ahead_by,
        compare_url=compare_url,
        relevant_files=relevant,
        ignored_files=ignored,
    )


def collect_updates(client: GetClient, pins: Iterable[UpstreamPin]) -> list[RepoUpdate]:
    updates: list[RepoUpdate] = []
    for pin in pins:
        update = check_repo(client, pin)
        if update is not None and update.is_relevant:
            updates.append(update)
    return updates


def format_changed_file(entry: ChangedFile) -> str:
    text = f'`{entry.filename}`（{entry.status}'
    if entry.previous_filename is not None:
        text += f'，原路径 `{entry.previous_filename}`'
    return text + '）'


def render_issue_body(updates: Iterable[RepoUpdate]) -> str:
    lines = [
        '> 由 `.github/workflows/upstream-watch.yml` 自动维护；请勿手动编辑。',
        '',
        '## 检测到上游输入更新',
        '',
        '以下上游仓库存在本仓库消费的输入文件更新，请评估并更新固定点：',
        '',
    ]
    for update in updates:
        pin = update.pin
        lines.append(f'### `{pin.repo}`（`{pin.key}`）')
        lines.append('')
        lines.append(f'- 固定提交：`{pin.commit}`')
        lines.append(f'- 最新提交：`{update.head}`')
        lines.append(f'- Compare 状态：`{update.status}`，新增提交：{update.ahead_by}')
        if update.relevant_files:
            lines.append(f'- 相关变更文件（{len(update.relevant_files)}）：')
            for entry in update.relevant_files[:MAX_FILES_SHOWN]:
                lines.append(f'  - {format_changed_file(entry)}')
            remaining = len(update.relevant_files) - MAX_FILES_SHOWN
            if remaining > 0:
                lines.append(f'  - 其余 {remaining} 个相关文件请见 compare 链接。')
        else:
            lines.append('- 相关变更文件：未能按 compare 文件列表判定，上游历史状态需要人工确认。')
        lines.append(f'- 查看对比：{update.compare_url}')
        lines.append('')
    lines.extend([
        '## 后续处理',
        '',
        '1. 审阅上游字形、fontinfo 与许可变更；',
        '2. 更新 `sources/shared`、`sources/fontinfo/`、`licenses/` 与 `sources/upstream-inputs.json`；',
        '3. 运行完整构建、校验与审计后再发布。',
        '',
        '当固定点与上游输入一致后，本 Issue 会在下次检查时自动关闭。',
    ])
    return '\n'.join(lines) + '\n'


def find_open_issue(client: GetClient, repository: str) -> dict[str, Any] | None:
    issues = client.get(f'/repos/{repository}/issues?state=open&labels={quote(ISSUE_LABEL, safe="")}&per_page=100')
    if not isinstance(issues, list):
        raise RuntimeError('GitHub issue list response was not an array.')
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if issue.get('title') != ISSUE_TITLE or 'pull_request' in issue:
            continue
        return issue
    return None


def ensure_label(client: GitHubClient, repository: str) -> None:
    try:
        client.get(f'/repos/{repository}/labels/{quote(ISSUE_LABEL, safe="")}')
    except GitHubAPIError as error:
        if error.status != 404:
            raise
        client.post(
            f'/repos/{repository}/labels',
            {'name': ISSUE_LABEL, 'color': 'fbca04', 'description': '上游输入有新提交，需要评估并更新固定点'},
        )


def render_summary(updates: tuple[RepoUpdate, ...], issue_url: str | None, action: str, checked_at: str) -> str:
    lines = ['## Upstream Watch', '', f'- 检查时间（UTC）：`{checked_at}`']
    if not updates:
        lines.append('- 结果：未发现需要处理的上游输入更新。')
        if action == 'closed' and issue_url:
            lines.append(f'- 已自动关闭 Issue：{issue_url}')
        return '\n'.join(lines) + '\n'
    lines.append(f'- 结果：发现 {len(updates)} 个上游仓库存在相关更新。')
    lines.extend([
        '',
        '| 仓库 | 固定提交 | 最新提交 | 状态 | 新增提交 | 相关文件 |',
        '| --- | --- | --- | --- | ---: | ---: |',
    ])
    for update in updates:
        lines.append(
            f'| `{update.pin.repo}` | `{update.pin.commit[:12]}` | `{update.head[:12]}` '
            f'| `{update.status}` | {update.ahead_by} | {len(update.relevant_files)} |'
        )
    labels = {'created': '已创建', 'updated': '已更新', 'unchanged': '无变化', 'dry-run': '预演（未修改 Issue）'}
    if issue_url:
        lines.extend(['', f'- Issue：{issue_url}（{labels.get(action, action)}）'])
    else:
        lines.extend(['', f'- Issue 操作：{labels.get(action, action)}'])
    return '\n'.join(lines) + '\n'


def run_watch(
    root: Path,
    repository: str,
    token: str | None,
    *,
    api_url: str = DEFAULT_API_URL,
    dry_run: bool = False,
    client: GitHubClient | None = None,
) -> WatchResult:
    checked_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    pins = load_pins(root)
    github = client if client is not None else GitHubClient(token, api_url)
    updates = collect_updates(github, pins)
    if dry_run:
        summary = render_summary(tuple(updates), None, 'dry-run', checked_at)
        if updates:
            summary += '\n---\n\n' + render_issue_body(updates)
        return WatchResult(tuple(updates), None, 'dry-run', summary)
    existing = find_open_issue(github, repository)
    if updates:
        ensure_label(github, repository)
        body = render_issue_body(updates)
        if existing is None:
            created = github.post(
                f'/repos/{repository}/issues', {'title': ISSUE_TITLE, 'body': body, 'labels': [ISSUE_LABEL]}
            )
            if not isinstance(created, dict) or not isinstance(created.get('html_url'), str):
                raise RuntimeError('GitHub issue creation returned an invalid payload.')
            issue_url = created['html_url']
            action = 'created'
        else:
            number_raw = existing.get('number')
            if not isinstance(number_raw, int):
                raise RuntimeError('Existing issue lacks a numeric number.')
            number = number_raw
            html_url = existing.get('html_url')
            issue_url = html_url if isinstance(html_url, str) else f'https://github.com/{repository}/issues/{number}'
            if existing.get('body') == body:
                action = 'unchanged'
            else:
                github.patch(f'/repos/{repository}/issues/{number}', {'body': body})
                action = 'updated'
        summary = render_summary(tuple(updates), issue_url, action, checked_at)
        return WatchResult(tuple(updates), issue_url, action, summary)
    if existing is not None:
        number_raw = existing.get('number')
        if not isinstance(number_raw, int):
            raise RuntimeError('Existing issue lacks a numeric number.')
        number = number_raw
        html_url = existing.get('html_url')
        issue_url = html_url if isinstance(html_url, str) else f'https://github.com/{repository}/issues/{number}'
        github.post(
            f'/repos/{repository}/issues/{number}/comments',
            {'body': f'固定点已与上游最新输入一致，未再检测到相关更新（{checked_at}），自动关闭。'},
        )
        github.patch(f'/repos/{repository}/issues/{number}', {'state': 'closed', 'state_reason': 'completed'})
        summary = render_summary((), issue_url, 'closed', checked_at)
        return WatchResult((), issue_url, 'closed', summary)
    summary = render_summary((), None, 'none', checked_at)
    return WatchResult((), None, 'none', summary)


def write_step_summary(text: str) -> None:
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        Path(path).write_text(text, encoding='utf-8')
    print(text)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT, help='repository root')
    parser.add_argument('--repository', default=os.environ.get('GITHUB_REPOSITORY', ''), help='owner/name')
    parser.add_argument('--token', default=os.environ.get('GITHUB_TOKEN'), help='GitHub API token')
    parser.add_argument('--api-url', default=os.environ.get('GITHUB_API_URL', DEFAULT_API_URL))
    parser.add_argument('--dry-run', action='store_true', help='only print detected updates without touching issues')
    args = parser.parse_args(argv)
    if not args.dry_run and not args.repository:
        parser.error('--repository or GITHUB_REPOSITORY is required unless --dry-run is used.')
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.dry_run and not args.token:
        raise SystemExit('GITHUB_TOKEN is required unless --dry-run is used.')
    result = run_watch(args.root, args.repository, args.token, api_url=args.api_url, dry_run=args.dry_run)
    write_step_summary(result.summary)
    return 0


if __name__ == '__main__':
    sys.exit(main())
