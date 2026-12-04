"""Identity of the bibliographic source of a Work."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from allfold.identifiers import normalize_journal_issn

def normalize_openalex_source(value: str) -> str:
    match = re.fullmatch(r"(?:https://openalex[.]org/)?(S[0-9]+)", value.strip(), re.IGNORECASE)
    if not match:
        raise ValueError("Invalid OpenAlex Source ID")
    return match[1].upper()


class SerialSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["serial"] = "serial"
    issn: str | None = None
    eissn: str | None = None
    issn_l: str | None = None
    other_issns: tuple[str, ...] = ()
    openalex_source_id: str | None = None

    @field_validator("openalex_source_id")
    @classmethod
    def openalex_identifier(cls, value):
        return normalize_openalex_source(value) if value is not None else None

    @field_validator("issn", "eissn", "issn_l")
    @classmethod
    def serial_identifier(cls, value):
        return normalize_journal_issn(value) if value is not None else None

    @field_validator("other_issns")
    @classmethod
    def serial_identifiers(cls, values):
        return tuple(sorted({normalize_journal_issn(value) for value in values}))

    @model_validator(mode="after")
    def requires_identity(self):
        if not self.identifiers:
            raise ValueError("A serial source requires a reliable ISSN")
        return self

    @property
    def identifiers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(filter(None, (self.issn_l, self.issn, self.eissn, *self.other_issns))))


class OpenAlexSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["openalex"] = "openalex"
    source_id: str

    @field_validator("source_id")
    @classmethod
    def source_identifier(cls, value):
        return normalize_openalex_source(value)


class PreprintPlatform(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["platform"] = "platform"
    platform: Literal["arxiv", "biorxiv", "medrxiv"]


SourceIdentity = Annotated[SerialSource | OpenAlexSource | PreprintPlatform, Field(discriminator="kind")]


def reliable_serial_identifiers(values) -> tuple[str, ...]:
    """Extract reliable serial identifiers while preserving other bibliography."""
    result = set()
    for value in values:
        try:
            result.add(normalize_journal_issn(value))
        except ValueError:
            continue
    return tuple(sorted(result))
