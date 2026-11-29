"""Displayable input captured at Run admission and used for the next Run preview."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RunInputs:
    keyword_expression: str
    enabled_providers: tuple[str, ...]
    from_month: str
    to_month: str
    journal_count: int

    @classmethod
    def from_config(cls, config):
        return cls(config.keyword_expression, config.enabled_providers,
                   config.date_spec.from_month, config.date_spec.to_month, len(config.journals))
