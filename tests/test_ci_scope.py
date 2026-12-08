"""Exercise CI selection through its command using disposable Git histories."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'ci_scope.py'
SKILL_REFERENCE = 'ai4research/research-methodology/references/methods/literature-research.md'
DOMAIN_GUIDANCE = {
    'GLOSSARY.md': 'terms',
    'docs/adr/0001-keep-one-paper-across-publication-stages.md': 'publication decision',
    'docs/agents/domain.md': 'domain entry point',
    'docs/agents/issue-tracker.md': 'integration guidance',
}


def git(repo, *args):
    return subprocess.check_output(['git', *args], cwd=repo, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / 'repo'
    path.mkdir()
    git(path, 'init', '-q', '-b', 'main')
    git(path, 'config', 'user.name', 'CI fixture')
    git(path, 'config', 'user.email', 'fixture@example.invalid')
    commit(path, {
        'docs/development.md': 'guide',
        'src/example.py': 'original',
        SKILL_REFERENCE: 'research method',
    })
    return path


def commit(repo, files):
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            target.unlink()
        else:
            target.write_text(content, encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'fixture change')
    return git(repo, 'rev-parse', 'HEAD')


def run_scope(repo, event_name, event, *args):
    event_path = repo.parent / 'event.json'
    event_path.write_text(json.dumps(event))
    output = repo.parent / 'output'
    summary = repo.parent / 'summary'
    output.write_text('')
    summary.write_text('')
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=repo, capture_output=True, text=True,
        env={**os.environ, 'GITHUB_EVENT_NAME': event_name,
             'GITHUB_EVENT_PATH': str(event_path), 'GITHUB_OUTPUT': str(output),
             'GITHUB_STEP_SUMMARY': str(summary)},
    )
    return result, output.read_text(), summary.read_text()


def select(repo, event_name, event):
    result, output, summary = run_scope(repo, event_name, event)
    assert result.returncode == 0, result.stderr
    values = dict(line.split('=', 1) for line in output.splitlines())
    assert result.stdout.strip().startswith('CI scope:')
    assert result.stdout.strip() == summary.strip()
    assert set(values) == {'docs', 'skills', 'full'}
    return {check for check, enabled in values.items() if enabled == 'true'}


def test_pr_uses_entire_diff_even_when_last_commit_is_only_documentation(repo):
    base = git(repo, 'rev-parse', 'HEAD')
    commit(repo, {'src/example.py': 'changed'})
    head = commit(repo, {'docs/development.md': 'updated guide'})
    assert select(repo, 'pull_request', {
        'pull_request': {'base': {'sha': base}, 'head': {'sha': head}},
    }) == {'full', 'docs'}


def test_document_pr_excludes_changes_only_on_base_branch(repo):
    git(repo, 'checkout', '-qb', 'feature')
    head = commit(repo, DOMAIN_GUIDANCE)
    git(repo, 'checkout', '-q', 'main')
    base = commit(repo, {'src/example.py': 'independent main change'})
    assert select(repo, 'pull_request', {
        'pull_request': {'base': {'sha': base}, 'head': {'sha': head}},
    }) == {'docs'}


def test_skill_reference_pr_uses_lightweight_validation(repo):
    base = git(repo, 'rev-parse', 'HEAD')
    head = commit(repo, {SKILL_REFERENCE: 'updated method'})
    assert select(repo, 'pull_request', {
        'pull_request': {'base': {'sha': base}, 'head': {'sha': head}},
    }) == {'skills'}


@pytest.mark.parametrize(('changes', 'checks'), [
    ({'docs/development.md': 'updated', 'AGENTS.md': 'agent guide'}, {'docs'}),
    (DOMAIN_GUIDANCE, {'docs'}),
    ({'docs/adr/0002-new-decision.md': 'unreviewed decision'}, {'full'}),
    ({'docs/research.md': 'guide', 'docs/paper-tasks.md': 'guide',
      'docs/document-processing.md': 'guide', 'ai4research/requirements.md': 'spec'}, {'docs'}),
    ({'docs/development.md': None}, {'docs'}),
    # Both ends of a rename count, even when Git detects identical content.
    ({'docs/development.md': None, 'docs/safety.md': 'guide'}, {'docs'}),
    ({'src/example.py': None, 'docs/safety.md': 'original'}, {'full', 'docs'}),
    ({'docs/development.md': None, 'tools/example.py': 'guide'}, {'full', 'docs'}),
    ({SKILL_REFERENCE: None}, {'skills'}),
    ({SKILL_REFERENCE: None, 'docs/research.md': 'research method'}, {'skills', 'docs'}),
    ({SKILL_REFERENCE: None, 'ai4research/unclassified.md': 'research method'}, {'full', 'skills'}),
    ({'ai4research/theoretical-reasoning/SKILL.md': 'instructions'}, {'skills'}),
    ({'ai4research/theoretical-reasoning/LICENSE': 'license copy'}, {'skills'}),
    ({'ai4research/research-methodology/scripts/check.py': 'code'}, {'full', 'skills'}),
    ({'ai4research/unknown/SKILL.md': 'unreviewed package'}, {'full'}),
    ({'docs/development.md': 'updated', SKILL_REFERENCE: 'revised'}, {'docs', 'skills'}),
    ({'docs/development.md': 'updated', SKILL_REFERENCE: 'revised',
      'src/example.py': 'changed'}, {'full', 'docs', 'skills'}),
    ({'.github/workflows/ci.yml': 'changed'}, {'full'}),
    ({'tools/ci_scope.py': 'changed'}, {'full', 'skills'}),
    ({'tests/fixtures/example.md': 'test input'}, {'full'}),
    ({'tests/fixtures/http/README.md': 'explain the public TLS fixture'}, {'docs'}),
    ({'tests/fixtures/http/localhost-cert.pem': 'test input'}, {'full'}),
    ({'docs/pdf-source-discovery.md': 'updated rule contract'}, {'full'}),
    ({'pyproject.toml': 'changed'}, {'full'}),
    ({'uv.lock': 'changed'}, {'full'}),
    ({'config.template.yaml': 'changed'}, {'full'}),
    ({'.gitignore': 'data exclusion rules'}, {'full'}),
    ({'README.md': 'package description'}, {'full'}),
    ({'LICENSE': 'package license'}, {'full', 'skills'}),
    ({'examples/research-scope.md': 'research scope exchange'}, {'full'}),
    ({'resources/LICENSE-OpenAlex.txt': 'Registry build input'}, {'full'}),
    ({'frontend/ui/licenses/Geist-OFL.txt': 'distribution input'}, {'full'}),
    ({'tools/prepare_array_cases.py': 'generates shipped UI artwork'}, {'full'}),
    ({'docs/unclassified.md': 'unknown purpose'}, {'full'}),
])
def test_push_classifies_changes_including_deletions_and_renames(repo, changes, checks):
    before = git(repo, 'rev-parse', 'HEAD')
    after = commit(repo, changes)
    assert select(repo, 'push', {'before': before, 'after': after}) == checks


def test_push_classifies_the_whole_range(repo):
    before = git(repo, 'rev-parse', 'HEAD')
    commit(repo, {'src/example.py': 'updated'})
    after = commit(repo, {'docs/logging.md': 'last commit is documentation'})
    assert select(repo, 'push', {'before': before, 'after': after}) == {'full', 'docs'}


def test_explanatory_path_replaced_by_symlink_runs_full_suite(repo):
    before = git(repo, 'rev-parse', 'HEAD')
    path = repo / 'docs/development.md'
    path.unlink()
    path.symlink_to('../src/example.py')
    git(repo, 'add', 'docs/development.md')
    git(repo, 'commit', '-qm', 'replace doc with symlink')
    after = git(repo, 'rev-parse', 'HEAD')
    assert select(repo, 'push', {'before': before, 'after': after}) == {'full'}


def test_manual_dispatch_always_runs_full_suite(repo):
    before = git(repo, 'rev-parse', 'HEAD')
    after = commit(repo, {'docs/development.md': 'updated'})
    assert select(repo, 'workflow_dispatch', {'before': before, 'after': after}) == {'full', 'skills'}


@pytest.mark.parametrize('event', [
    {}, {'before': '0' * 40, 'after': '1' * 40},
    {'before': 'not-a-sha', 'after': '1' * 40},
    {'pull_request': {'base': {'sha': '1' * 40}, 'head': {'sha': '2' * 40}}},
])
def test_missing_or_unavailable_history_runs_full_suite(repo, event):
    event_name = 'pull_request' if 'pull_request' in event else 'push'
    assert select(repo, event_name, event) == {'full', 'skills'}


def test_empty_diff_runs_full_suite(repo):
    sha = git(repo, 'rev-parse', 'HEAD')
    assert select(repo, 'push', {'before': sha, 'after': sha}) == {'full', 'skills'}


def test_unrecognized_event_runs_full_suite(repo):
    assert select(repo, 'unknown', {}) == {'full', 'skills'}


def test_doc_diff_check_accepts_markdown_hard_breaks_and_checks_only_docs(repo):
    before = git(repo, 'rev-parse', 'HEAD')
    after = commit(repo, {
        'docs/development.md': 'hard break  \nnext line\n',
        'src/example.py': '<<<<<<< non-documentation path\n',
    })
    result, _, _ = run_scope(repo, 'push', {'before': before, 'after': after}, '--check-docs')
    assert result.returncode == 0, result.stdout + result.stderr


def test_doc_diff_check_fails_for_an_added_conflict_marker(repo):
    before = git(repo, 'rev-parse', 'HEAD')
    commit(repo, {'docs/development.md': 'text\n<<<<<<< unresolved\n'})
    after = commit(repo, {'docs/logging.md': 'last commit\n'})
    result, _, _ = run_scope(repo, 'push', {'before': before, 'after': after}, '--check-docs')
    assert result.returncode != 0
    assert 'docs/development.md:2: leftover conflict marker' in result.stdout
