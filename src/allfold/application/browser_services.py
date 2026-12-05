"""Saved Service identities for one browser invocation, never a second mapping."""
from dataclasses import dataclass
from functools import cached_property
import hashlib
from pathlib import Path

from allfold.config import AccessService, InstitutionConfig, JournalConfig, ConfiguredSource, load_config
from allfold.persistence.safe_write import ContentChangedError, read_text_exact
from allfold.persistence.user_state import ContentRevision, read_user_state
from allfold.source_identity import SerialSource


def browser_workspace_identity(identity: tuple[int, int]) -> str:
    """Identify one live Workspace without exposing its local path to Electron."""
    device, inode = identity
    return hashlib.sha256(f'{device}:{inode}'.encode('ascii')).hexdigest()


def browser_scope_id(config_path: Path) -> str:
    return hashlib.sha256(str(config_path.resolve()).encode()).hexdigest()


@dataclass(frozen=True)
class BrowserServiceSnapshot:
    config_path: Path
    config_contents: str
    revision: ContentRevision
    journals: tuple[JournalConfig, ...]
    services: tuple[AccessService, ...]
    institution: InstitutionConfig | None
    sources: tuple[ConfiguredSource, ...] = ()
    platform_categories: tuple[tuple[str, tuple[str, ...]], ...] = ()
    retired_access: tuple[tuple[str, str], ...] = ()
    journal_source_ids: tuple[tuple[str, str], ...] = ()

    @classmethod
    def read(cls, config_path: Path, *, config=None, contents=None):
        config_path = config_path.resolve()
        if contents is None:
            contents = read_text_exact(config_path)
        if config is None:
            config = load_config(config_path)
        saved = read_user_state(config_path, allow_missing=True)
        if saved.revision.digest != config.user_state_revision:
            raise ContentChangedError('User state changed while reading browser Services')
        if read_text_exact(config_path) != contents:
            raise ContentChangedError('Saved configuration changed while reading browser Services')
        snapshot = cls(config_path, contents, saved.revision,
                       saved.state.journals, saved.state.access_services, config.institution,
                       saved.state.sources, saved.state.platform_categories, saved.retired_access)
        return snapshot

    @property
    def scope_id(self):
        return browser_scope_id(self.config_path)

    @property
    def scope(self):
        # Paths and configuration contents never cross the browser bridge.
        return dict(scope_id=self.scope_id,
                    config_revision=hashlib.sha256(self.config_contents.encode()).hexdigest(),
                    user_state_revision=self.revision.digest)

    def service_scope(self, service_id: str) -> str:
        return f'service:{self.scope_id}:{service_id}'

    @cached_property
    def journal_access_by_issn(self):
        source_ids = dict(self.journal_source_ids)
        return {issn: (source_ids.get(journal.key, journal.openalex_source_id), journal.access_service_id)
                for journal in self.journals for issn in journal.identifiers}


def paper_access_scope(paper, snapshot: BrowserServiceSnapshot):
    """Resolve direct ISSN access with the accepted identity evidence for each carrier."""
    if paper.effective_publication_type == 'preprint' or paper.source_type not in {None, 'journal'}:
        return None, 'unassigned', ()
    identity = paper.source_identity
    actual_source = identity.openalex_source_id if isinstance(identity, SerialSource) else None
    choices = set()
    for issn in paper.actual_journal_issns:
        carrier = snapshot.journal_access_by_issn.get(issn)
        if carrier is None:
            continue
        configured_source, service_id = carrier
        if actual_source and configured_source and actual_source != configured_source:
            continue
        choices.add(service_id)
    services = tuple(sorted(choices - {None}))
    if len(choices) == 1 and services:
        return services[0], "assigned", services
    return None, "ambiguous" if len(choices) > 1 else "unassigned", services


def service_access(service):
    if service is None:
        return None
    return (service.access_method, service.access_url, service.name if service.access_method == 'carsi' else None)
