"""Exact Markdown revisions and proofs for Research Notes."""

from hashlib import sha256
import hmac
from typing import Annotated

from merge3 import Merge3
from pydantic import BaseModel, ConfigDict, StringConstraints

from allfold.pagination import PageOffset


class NoteSnapshot(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    revision: PageOffset
    markdown: str
    base_token: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]


class NoteUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    revision: PageOffset
    markdown: str
    base: NoteSnapshot | None = None


def note_snapshot(key, owner, object_id, markdown, revision):
    digest = hmac.new(key, digestmod=sha256)
    digest.update(f'{owner}:{object_id}:{revision}:'.encode('ascii'))
    digest.update(markdown.encode('utf-8'))
    return NoteSnapshot(revision=revision, markdown=markdown, base_token=digest.hexdigest())


def verifies_base(key, owner, object_id, update, current):
    base = update.base
    if base is None or base.revision != update.revision or base.revision >= current.revision:
        return False
    expected = note_snapshot(key, owner, object_id, base.markdown, base.revision)
    return hmac.compare_digest(base.base_token, expected.base_token)


def _conflict_lines(lines):
    text = ''.join(lines)
    return text + '\n' if text and not text.endswith(('\n', '\r')) else text


def merge_note(base, proposed, current):
    merge = Merge3(base.splitlines(keepends=True), proposed.splitlines(keepends=True), current.splitlines(keepends=True))
    chunks = []
    conflicted = False
    for change, *lines in merge.merge_groups():
        if change == 'conflict':
            conflicted = True
            _, mine, theirs = lines
            chunks.extend(('<<<<<<< Proposed\n', _conflict_lines(mine), '=======\n',
                           _conflict_lines(theirs), '>>>>>>> Current\n'))
        else:
            chunks.extend(lines[0])
    return dict(markdown=''.join(chunks), conflicted=conflicted)
