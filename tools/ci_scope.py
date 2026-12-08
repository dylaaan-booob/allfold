"""Select checks from the complete PR or push diff before installing dependencies.

Uses only Git and the Python standard library, before dependency installation.
"""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess


# Reviewed against runtime, build scripts and tests. New/unknown paths run full CI.
# README.md is Python package metadata. Library resources, the Research Scope example,
# UI and third-party notices are tracked inputs outside this set.
# docs/pdf-source-discovery.md is an input to the PDF rule catalog contract test.
EXPLANATORY_DOCS = frozenset({
    'AGENTS.md',
    'GLOSSARY.md',
    'ai4research/requirements.md',
    'docs/adr/0001-keep-one-paper-across-publication-stages.md',
    'docs/agents/domain.md',
    'docs/agents/issue-tracker.md',
    'docs/agents/triage-labels.md',
    'docs/architecture.md',
    'docs/body-downloads.md',
    'docs/browser-documents.md',
    'docs/browser-pages.md',
    'docs/browser-session.md',
    'docs/collection-runtime.md',
    'docs/development.md',
    'docs/document-processing.md',
    'docs/gokb-api.md',
    'docs/http.md',
    'docs/logging.md',
    'docs/paper-identity.md',
    'docs/paper-library.md',
    'docs/paper-tasks.md',
    'docs/providers.md',
    'docs/release.md',
    'docs/research-scope.md',
    'docs/research.md',
    'docs/safety.md',
    'docs/third-party.md',
    'docs/workspace-layout.md',
    'docs/wos-export.md',
    'tests/fixtures/http/README.md',
})

# These packages are copied to Skill hosts independently of the Allfold app.
SKILL_PACKAGES = (
    'ai4research/research-methodology',
    'ai4research/theoretical-reasoning',
)
SKILL_CHECK_INPUTS = frozenset({'LICENSE', 'tools/check_skills.py', 'tools/ci_scope.py'})


@dataclass(frozen=True)
class ValidationScope:
    reason: str
    full: bool = False
    skills: bool = False
    docs: tuple[str, ...] = ()
    revisions: tuple[str, ...] = ()


def skill_markdown(package_file):
    return package_file == 'SKILL.md' or (
        package_file.startswith('references/') and package_file.endswith('.md')
    )


def git(*args):
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE)


def commit_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('missing commit')
    # Also rejects zero SHAs, unavailable history and non-commit objects.
    git('cat-file', '-e', value + '^{commit}')
    return value


def select_scope(event_name, event):
    if event_name == 'workflow_dispatch':
        return ValidationScope('manual dispatch runs the complete offline suite', full=True, skills=True)
    try:
        if event_name == 'pull_request':
            pr = event['pull_request']
            base = commit_sha(pr['base']['sha'])
            head = commit_sha(pr['head']['sha'])
            bases = git('merge-base', '--all', base, head).decode().splitlines()
            if len(bases) != 1:
                raise ValueError('ambiguous merge base')
            base = bases[0]
            comparison = 'entire PR'
        elif event_name == 'push':
            base = commit_sha(event['before'])
            head = commit_sha(event['after'])
            comparison = 'entire push'
        else:
            return ValidationScope('unrecognized event', full=True, skills=True)
        # Disabling rename detection includes both old and new paths. NUL framing
        # preserves spaces/newlines. Modes keep special files out of light scope.
        raw = git('diff', '--raw', '--no-renames', '--no-relative', '--ignore-submodules=none',
                  '-z', base, head, '--')
        fields = raw.decode('utf-8').split('\0')
        if fields.pop() or len(fields) % 2:
            raise ValueError('unexpected Git diff format')
        changes = []
        for header, path in zip(fields[::2], fields[1::2]):
            before, after, _, _, status = header.removeprefix(':').split()
            regular = {before, after} <= {'000000', '100644'} and status in {'A', 'M', 'D'}
            changes.append((path, regular))
    except (KeyError, TypeError, ValueError, OSError, subprocess.CalledProcessError):
        return ValidationScope('complete change set unavailable', full=True, skills=True)
    if not changes:
        return ValidationScope('empty change set', full=True, skills=True)

    docs = []
    full_paths = []
    skills = False
    for path, regular in changes:
        group, _, subpath = path.partition('/')
        package, _, package_file = subpath.partition('/')
        in_skill = f'{group}/{package}' in SKILL_PACKAGES
        skill_content = in_skill and (package_file == 'LICENSE' or skill_markdown(package_file))
        skills = skills or in_skill or path in SKILL_CHECK_INPUTS
        if regular and path in EXPLANATORY_DOCS:
            docs.append(path)
        elif not (regular and skill_content):
            full_paths.append(path)

    reasons = []
    if docs:
        reasons.append(f'{len(docs)} reviewed explanatory paths')
    if skills:
        reasons.append('portable Skill paths or inputs')
    if full_paths:
        reasons.append(
            f'{len(full_paths)} application, repository or unclassified paths (including {full_paths[0]!r})'
        )
    return ValidationScope(
        f'{comparison} includes ' + ', '.join(reasons),
        full=bool(full_paths), skills=skills, docs=tuple(docs), revisions=(base, head),
    )


def check_docs(scope):
    if not scope.docs:
        raise SystemExit(f'No explanatory paths selected ({scope.reason}).')
    result = subprocess.run([
        'git', '--literal-pathspecs', '-c', 'core.whitespace=-blank-at-eol',
        'diff', '--check', '--no-renames', '--no-relative', *scope.revisions, '--', *scope.docs,
    ])
    if result.returncode:
        raise SystemExit(result.returncode)
    print(f'Git diff check passed for {len(scope.docs)} explanatory paths.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-docs', action='store_true', help='check the selected documentation diff')
    args = parser.parse_args()
    try:
        event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    except (KeyError, OSError, ValueError):
        event = {}
    scope = select_scope(os.environ.get('GITHUB_EVENT_NAME', ''), event)
    if args.check_docs:
        check_docs(scope)
        return
    checks = {
        'docs': ('documentation diff', bool(scope.docs)),
        'skills': ('portable Skills', scope.skills),
        'full': ('full offline application validation', scope.full),
    }
    selected = ' + '.join(label for label, enabled in checks.values() if enabled)
    message = f'CI scope: {selected} — {scope.reason}.'
    print(message)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        for name, (_, enabled) in checks.items():
            output.write(f'{name}={str(enabled).lower()}\n')
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
        summary.write(message + '\n')


if __name__ == '__main__':
    main()
