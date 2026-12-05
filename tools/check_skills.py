# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Check Allfold's portable Skills without installing the application."""
from html import unescape
from pathlib import Path
import posixpath
import re
import sys
from urllib.parse import unquote, urlsplit

import yaml

from ci_scope import SKILL_PACKAGES, skill_markdown


DESTINATION = r'(?:<([^>\n]+)>|((?:\\[()]|[^\s()\\]|\([^()\s]*\))+))'
LINK = re.compile(r'(?:\]\([ \t]*|^ {0,3}\[[^\]\n]+\]:[ \t]*)' + DESTINATION, re.M)
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
INLINE_CODE = re.compile(r'(`+)[^`]*\1')
HEADINGS = re.compile(
    r'^ {0,3}(?:#{1,6}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*|([^\s#][^\n]*)\n {0,3}(?:=+|-+)[ \t]*)$',
    re.M,
)
NAMED_ANCHORS = re.compile(r'''<[A-Za-z][^>\n]*?[ \t](?:id|name)=["']([^"']+)["']''')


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


def markdown_prose(text):
    lines = []
    opener = ''
    for line in text.splitlines():
        fence = FENCE.match(line)
        if opener:
            if fence and fence[1].startswith(opener) and not line[fence.end():].strip():
                opener = ''
        elif fence:
            opener = fence[1]
            # A fenced example separates the surrounding Markdown blocks.
            lines.append('')
        else:
            lines.append(line)
    return '\n'.join(lines)


def section_anchors(text):
    # The bundles use Markdown heading fragments, including Unicode headings.
    slugs = set()
    for atx, underlined in HEADINGS.findall(text):
        slug = re.sub(r'[^\w -]', '', unescape(atx or underlined).lower()).replace(' ', '-')
        anchor = slug
        suffix = 1
        while anchor in slugs:
            anchor = f'{slug}-{suffix}'
            suffix += 1
        slugs.add(anchor)
    return slugs | set(NAMED_ANCHORS.findall(INLINE_CODE.sub('', text)))


def check_links(text, source, files, markdown):
    prose = INLINE_CODE.sub('', text)
    for bracketed, bare in LINK.findall(prose):
        destination = re.sub(r'\\([()])', r'\1', bracketed or bare)
        link = urlsplit(destination)
        if link.scheme == 'file':
            raise ValueError(f'{source}: local reference must be relative to the Skill: {destination!r}')
        if link.scheme or link.netloc:
            continue
        target = source
        if link.path:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(link.path)))
        if target not in files:
            raise ValueError(f'{source}: missing or non-portable local reference {destination!r}')
        if link.fragment and target in markdown:
            if unquote(link.fragment) not in section_anchors(markdown[target]):
                raise ValueError(f'{source}: missing local section {destination!r}')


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
    documents = {
        source: (package / source).read_text(encoding='utf-8')
        for source in sorted(files) if skill_markdown(source)
    }
    documents['SKILL.md'] = skill_instructions(documents['SKILL.md'], package.name)
    markdown = {source: markdown_prose(text) for source, text in documents.items()}
    for source, text in markdown.items():
        check_links(text, source, files, markdown)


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
