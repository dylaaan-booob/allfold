"""Local paging across SQLite and in-memory projections."""

from typing import Annotated

from pydantic import Field


SQLITE_MAX_INTEGER = 2**63 - 1
PageOffset = Annotated[int, Field(strict=True, ge=0, le=SQLITE_MAX_INTEGER)]
PageLimit = Annotated[int, Field(strict=True, ge=1, le=SQLITE_MAX_INTEGER)]


def sqlite_page(limit, offset):
    if type(offset) is not int or not 0 <= offset <= SQLITE_MAX_INTEGER:
        raise ValueError('Invalid local page offset')
    if limit is None:
        return -1, offset
    if type(limit) is not int or not 1 <= limit <= SQLITE_MAX_INTEGER:
        raise ValueError('Invalid local page limit')
    return limit, offset


def fetch_limit(limit):
    return None if limit is None else min(limit + 1, SQLITE_MAX_INTEGER)


def next_offset(count, offset, limit):
    return offset + limit if limit is not None and count > limit else None
