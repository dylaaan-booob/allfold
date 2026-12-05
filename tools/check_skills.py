# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Check Allfold's portable Skills without installing the application."""
from pathlib import Path
import posixpath
import re
import sys
from urllib.parse import unquote, urlsplit

import yaml

from ci_scope import SKILL_PACKAGES


LINK = re.compile(r'\]\((?:<([^>\n]*)>|([^\s)]+))')
FENCED_CODE = re.compile(r'^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)', re.M | re.S)
INLINE_CODE = re.compile(r'(`+)[^`]*\1')


class UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise yaml.YAMLError('duplicate YAML key')
        return mapping


def skill_instructions(text, name):
    lines = text.splitlines()
    if not lines or lines[0] != '---' or '---' not in lines[1:]:
        raise ValueError('SKILL.md needs a YAML frontmatter block')
    end = lines.index('---', 1)
    data = yaml.load('\n'.join(lines[1:end]), Loader=UniqueKeyLoader)
    if not isinstance(data, dict) or data.get('name') != name:
        raise ValueError(f'SKILL.md name must match the directory name {name!r}')
    description = data.get('description')
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        raise ValueError('SKILL.md description must be a nonempty string of at most 1024 characters')
    body = '\n'.join(lines[end + 1:])
    if not body.strip():
        raise ValueError('SKILL.md needs instructions after its frontmatter')
    return body


def check_links(text, source, files):
    prose = INLINE_CODE.sub('', FENCED_CODE.sub('', text))
    for bracketed, bare in LINK.findall(prose):
        destination = bracketed or bare
        link = urlsplit(destination)
        if link.scheme == 'file':
            raise ValueError(f'{source}: local reference must be relative to the Skill: {destination!r}')
        if link.scheme or link.netloc or not link.path:
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(link.path)))
        if target not in files:
            raise ValueError(f'{source}: missing or non-portable local reference {destination!r}')


def check_package(package, repository_license):
    if not package.is_dir() or package.resolve() != package:
        raise ValueError('missing standalone Skill directory')
    files = {
        path.relative_to(package).as_posix()
        for path in package.rglob('*') if not path.is_symlink() and path.is_file()
    }
    if 'SKILL.md' not in files:
        raise ValueError('missing SKILL.md')
    if 'LICENSE' not in files or (package / 'LICENSE').read_bytes() != repository_license:
        raise ValueError('bundled LICENSE must match the repository LICENSE')
    body = skill_instructions((package / 'SKILL.md').read_text(encoding='utf-8'), package.name)
    check_links(body, 'SKILL.md', files)
    for source in sorted(files):
        if source.startswith('references/') and source.endswith('.md'):
            check_links((package / source).read_text(encoding='utf-8'), source, files)


def main():
    root = Path.cwd()
    repository_license = (root / 'LICENSE').read_bytes()
    passed = True
    for directory in SKILL_PACKAGES:
        try:
            check_package(root / directory, repository_license)
        except (OSError, ValueError, yaml.YAMLError) as error:
            print(f'{directory}: {error}', file=sys.stderr)
            passed = False
        else:
            print(f'{directory}: Skill metadata, local references and bundled LICENSE passed.')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
