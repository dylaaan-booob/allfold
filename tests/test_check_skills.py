"""Exercise the same portable Skill check used by the Safety checks job."""
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'check_skills.py'


@pytest.fixture
def skills_tree(tmp_path):
    license_text = 'repository license\n'
    (tmp_path / 'LICENSE').write_text(license_text, encoding='utf-8')
    for name in ('research-methodology', 'theoretical-reasoning'):
        package = tmp_path / 'ai4research' / name
        (package / 'references').mkdir(parents=True)
        (package / 'LICENSE').write_text(license_text, encoding='utf-8')
        (package / 'SKILL.md').write_text(
            f'---\nname: {name}\ndescription: |\n  An example Skill.\n---\n'
            '\nSee [source notes](references/sources.md).\n',
            encoding='utf-8',
        )
        (package / 'references' / 'sources.md').write_text(
            '# Example\n\n[External source](https://example.invalid/sample)\n'
            '[Skill instructions](../SKILL.md)\n'
            '\n[This section][example]\n\n[example]: #example\n'
            '\n`[Example only](placeholder.md)`\n'
            '\n```markdown\n[Example only](placeholder.md)\n```\n',
            encoding='utf-8',
        )
    return tmp_path


def check(tree):
    return subprocess.run([sys.executable, str(SCRIPT)], cwd=tree, capture_output=True, text=True)


def test_check_accepts_both_complete_portable_skills(skills_tree):
    result = check(skills_tree)
    assert result.returncode == 0, result.stderr
    assert 'research-methodology' in result.stdout
    assert 'theoretical-reasoning' in result.stdout


@pytest.mark.parametrize(('metadata', 'diagnostic'), [
    ('name: research-methodology\ndescription: [', 'while parsing'),
    ('name: research-methodology\ndescription: 12', 'description must be'),
    ('name: research-methodology\nother: a value', 'description must be'),
    ('name: different-name\ndescription: a value', 'name must match'),
    ('name: research-methodology\ndescription: first\ndescription: second', 'duplicate YAML key'),
])
def test_invalid_skill_metadata_fails_check(skills_tree, metadata, diagnostic):
    entry = skills_tree / 'ai4research/research-methodology/SKILL.md'
    entry.write_text(f'---\n{metadata}\n---\n# Instructions\n', encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 1
    assert 'ai4research/research-methodology' in result.stderr
    assert diagnostic in result.stderr


def test_deleting_a_reference_fails_check_of_unchanged_entrypoint(skills_tree):
    (skills_tree / 'ai4research/research-methodology/references/sources.md').unlink()
    result = check(skills_tree)
    assert result.returncode == 1
    assert 'SKILL.md: missing or non-portable local reference' in result.stderr
    assert 'references/sources.md' in result.stderr


@pytest.mark.parametrize('target', ['example(v2).md', 'example((v2)).md'])
def test_link_to_file_with_parentheses_is_valid(skills_tree, target):
    package = skills_tree / 'ai4research/research-methodology'
    (package / 'references/sources.md').write_text(
        f'[Example]({target})\n', encoding='utf-8',
    )
    (package / 'references' / target).write_text('example notes\n', encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('heading', ['_Getting started_', '[Getting started](https://example.invalid)'])
def test_section_link_uses_the_visible_heading_text(skills_tree, heading):
    reference = skills_tree / 'ai4research/research-methodology/references/sources.md'
    reference.write_text(f'## {heading}\n\n[Back](#getting-started)\n', encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(('markdown', 'broken_target'), [
    ('~~~text\ncode example\n~~~~\n\n[Details](missing.md)\n', 'missing.md'),
    ('[Details][doc]\n\n[doc]: missing.md\n', 'missing.md'),
    ('[Details](../SKILL.md#missing-heading)\n', 'missing-heading'),
    ('[Details](#missing-section)\n', 'missing-section'),
])
def test_broken_markdown_file_and_section_links_fail_check(skills_tree, markdown, broken_target):
    reference = skills_tree / 'ai4research/research-methodology/references/sources.md'
    reference.write_text(markdown, encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 1
    assert broken_target in result.stderr


@pytest.mark.parametrize('target', ['Missing.md', 'Sources.md', '../../../LICENSE'])
def test_reference_files_must_link_to_existing_files_inside_the_package(skills_tree, target):
    reference = skills_tree / 'ai4research/research-methodology/references/sources.md'
    reference.write_text(f'[Details]({target})\n', encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 1
    assert 'references/sources.md: missing or non-portable local reference' in result.stderr
    assert target in result.stderr


@pytest.mark.parametrize(('name', 'replacement', 'diagnostic'), [
    ('SKILL.md', None, 'missing SKILL.md'),
    ('SKILL.md', '# Instructions without frontmatter\n', 'needs a YAML frontmatter block'),
    ('SKILL.md', '---\nname: theoretical-reasoning\ndescription: description\n---\n',
     'needs instructions'),
    ('LICENSE', None, 'bundled LICENSE must match'),
    ('LICENSE', 'truncated', 'bundled LICENSE must match'),
])
def test_broken_skill_package_files_fail_check(skills_tree, name, replacement, diagnostic):
    path = skills_tree / 'ai4research/theoretical-reasoning' / name
    if replacement is None:
        path.unlink()
    else:
        path.write_text(replacement, encoding='utf-8')
    result = check(skills_tree)
    assert result.returncode == 1
    assert diagnostic in result.stderr
