"""Saved Service identities for one browser invocation, never a second mapping."""
from dataclasses import dataclass
import hashlib
from pathlib import Path

from allfold.config import AccessService, InstitutionConfig, JournalConfig, SourcePreference, load_config
from allfold.persistence.safe_write import ContentChangedError, read_text_exact
from allfold.persistence.user_state import ContentRevision, read_user_state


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
    groups: tuple[str, ...] = ()
    custom_labels: tuple[str, ...] = ()
    detached_source_access: tuple[tuple[str, str], ...] = ()
    source_preferences: tuple[SourcePreference, ...] = ()
    unfollowed_journals: tuple[JournalConfig, ...] = ()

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
                       saved.state.groups, saved.state.custom_labels, saved.state.detached_source_access,
                       saved.state.source_preferences, saved.state.unfollowed_journals)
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


def paper_access_scope(paper, snapshot: BrowserServiceSnapshot):
    """Resolve access from the Paper's actual ISSNs and the saved application scope."""
    issns = set(paper.actual_journal_issns)
    choices = {journal.access_service_id for journal in snapshot.journals if issns.intersection(journal.identifiers)}
    choices.update(service for issn, service in snapshot.detached_source_access if issn in issns)
    services = tuple(sorted(choices - {None}))
    if len(choices) == 1 and services:
        return services[0], "assigned", services
    return None, "ambiguous" if len(choices) > 1 else "unassigned", services


def service_access(service):
    if service is None:
        return None
    return (service.access_method, service.access_url, service.name if service.access_method == 'carsi' else None)
