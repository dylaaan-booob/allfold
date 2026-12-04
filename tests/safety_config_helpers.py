"""Journal identity and direct Access Service configuration contracts."""
from dataclasses import replace
from pathlib import Path

from allfold.config import AccessService, JournalConfig
from settings_api_helpers import REGISTRY_FIXTURE, registry, seed_library

A, B = "0006-341X", "0090-5364"
# Provider identifiers are fixture metadata, never configured Publisher entities.
P1, P2 = "https://openalex.org/P1", "https://openalex.org/P2"


def monitor(tmp_path):
    path = tmp_path / "monitor.yaml"
    path.write_text(f"name: Test Monitor\njournal_registry: {REGISTRY_FIXTURE}\ncover_assets_dir: journal-assets\nkeyword_expression: causal\n"
                    "output_dir: workspace\nfrom_month: 2026-01\nto_month: 2026-01\n")
    return path


def document(tmp_path, contents):
    path = tmp_path / "scope-exchange.md"
    path.write_text(contents)
    return path


def current_library(tmp_path, *, method="carsi"):
    service = AccessService.create("University Library", "https://library.example.org", access_method=method)
    journal = JournalConfig(name="Biometrics", issn=A, access_service_id=service.id)
    config = monitor(tmp_path)
    path = document(tmp_path, '# Research Scope\n\n- Biometrics\n\n## Conferences\n\nUser-maintained conference notes.\n')
    registry(tmp_path)
    seed_library(config, journal, access_services=(service,))
    return config, path, journal, service


