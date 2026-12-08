"""Application-owned Research Search, progressive Read and Workspace screening."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from functools import partial
import json
from itertools import islice
import logging
from threading import Event, Thread
import time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from allfold.application.browser_runtime import ElectronDisconnected
from allfold.application.browser_services import paper_access_scope
from allfold.application.completion_evidence import lookup_targets
from allfold.application.library_sources import RepositorySources, configured_scope
from allfold.application.paper_projection import material_page_payload, version_relations_payload
from allfold.application.research_queries import (
    ConceptSearch, ExactSearch, KeywordSearch, RelationSearch, SearchPlan, SearchQuery,
    is_short_search, prepare_search, provider_query_guide,
)
from allfold.application.workspace_tasks import CapturedTaskInputs, WorkspaceTaskHost
from allfold.application.wos_discovery import WoSBrowserQuery
from allfold.identifiers import strong_identifiers
from allfold.integrations.openalex_credentials import OpenAlexCredentialError
from allfold.pagination import PageLimit, PageOffset, fetch_limit, next_offset
from allfold.persistence.paper_database import PaperDatabaseBusy, PaperDatabaseMissing
from allfold.persistence.research_notes import NoteUpdate, merge_note
from allfold.persistence.paper_models import DirectIdentity, MaterialId, SearchCandidate
from allfold.persistence.paper_repository import InvalidPaperState, PaperNotFoundError, PaperStorageError, StaleWriteError
from allfold.persistence.safe_write import ContentChangedError
from allfold.progress import ActivityKind
from allfold.providers.provider_http import Cancelled, ProviderBudgetExceeded, ProviderFailure, ProviderHTTPError
from allfold.providers.wos import direct_search_ids


class ResearchTarget(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    repository_id: UUID
    workspace_id: UUID


class PaperTarget(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    repository_id: UUID
    paper_id: UUID


class MaterialRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    kind: Literal['body', 'supplement']
    operation: Literal['download', 'import']
    mode: Literal['initial', 'repair', 'replace'] = 'initial'
    expected_material_id: MaterialId | None = None
    expected_original_task_id: UUID | None = None
    url: Annotated[str, StringConstraints(min_length=1, max_length=8192)] | None = None
    handoff_id: UUID | None = None
    filename: Annotated[str, StringConstraints(min_length=1, max_length=255)] | None = None
    source_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)] | None = None

    @model_validator(mode='after')
    def validate_operation(self):
        if any((value is None) != (self.mode == 'initial')
               for value in (self.expected_material_id, self.expected_original_task_id)):
            raise ValueError('Repair or replacement requires the observed material and original task IDs')
        if self.operation == 'import':
            if self.url is not None:
                raise ValueError('Import requires a local file')
        elif (self.kind == 'supplement') != (self.url is not None) or any(
            value is not None for value in (self.handoff_id, self.source_version)
        ):
            raise ValueError('Only Supplement Download takes a selected URL. Import takes a handoff or file selection')
        return self


class RecordRef(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    staging_id: UUID | None = None
    paper_id: UUID | None = None

    @model_validator(mode='after')
    def one_identity(self):
        if (self.staging_id is None) == (self.paper_id is None):
            raise ValueError('Choose one staging_id or paper_id')
        return self


class ReadRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    scope: Literal['workspaces', 'workspace_note', 'paper_notes', 'staging', 'papers', 'exclusions', 'library_papers',
                   'search_history', 'search', 'current_results', 'new_records', 'paper',
                   'completion', 'query_guide',
                   'relation_facts', 'configured_sources', 'access']
    repository_id: UUID | None = None
    workspace_id: UUID | None = None
    search_id: UUID | None = None
    paper_id: UUID | None = None
    paper_ids: tuple[UUID, ...] | None = None
    staging_id: UUID | None = None
    source_key: Annotated[str, StringConstraints(min_length=1, max_length=1024)] | None = None
    fields: tuple[Literal['abstract', 'terms', 'dates', 'relations', 'sources'], ...] = ()
    offset: PageOffset = 0
    limit: PageLimit | None = None

    @model_validator(mode='after')
    def note_selectors(self):
        if self.scope == 'paper_notes':
            if (self.paper_id is None) == (self.paper_ids is None) or self.paper_ids == ():
                raise ValueError('Supply one paper_id or a nonempty paper_ids list')
            if self.workspace_id is not None or self.staging_id is not None:
                raise ValueError('Paper Notes require Repository Paper IDs')
        elif self.paper_ids is not None:
            raise ValueError('paper_ids is available for the paper_notes scope')
        if self.scope == 'workspace_note' and (self.paper_id is not None or self.staging_id is not None):
            raise ValueError('Workspace Note requires a Workspace ID')
        return self


class ScreeningRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    action: Literal['select', 'exclude', 'undo_exclusion', 'reset_staging']
    records: tuple[RecordRef, ...] = ()
    exclusion_ids: tuple[UUID, ...] = ()

    @model_validator(mode='after')
    def validate_items(self):
        if bool(self.records) != (self.action in {'select', 'exclude'}):
            raise ValueError('Supply records for Select or Exclude')
        if bool(self.exclusion_ids) != (self.action == 'undo_exclusion'):
            raise ValueError('Supply exclusion_ids for Undo Exclusion')
        return self


WorkspaceName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


@dataclass
class _SearchJob:
    target: ResearchTarget
    inputs: CapturedTaskInputs
    plan: SearchPlan
    search_id: UUID
    cancel: Event = field(default_factory=Event)
    settled: Event = field(default_factory=Event)
    stop_reason: str | None = None
    state: str = 'running'
    completion_changes: dict = field(default_factory=dict)

    def stop(self, reason):
        if self.stop_reason is None:
            self.stop_reason = reason
            self.cancel.set()


_BIBLIOGRAPHY = {'title', 'authors', 'publication_type', 'publication_date', 'journal', 'conference',
                 'source_identity', 'source_name', 'source_type', 'journal_issns', 'volume', 'issue', 'pages', 'article_number'}
_DETAIL_FIELDS = {
    'abstract': {'abstract'},
    'terms': {'author_keywords', 'indexed_terms', 'topics'},
    'dates': {'date_evidence', 'ordinary_dates', 'preprint_evidence', 'first_public_at', 'preprints'},
    'relations': {'references', 'citations', 'related_works', 'preprint_relations', 'associations', 'citation_counts'},
    'sources': {'sources'},
}
_WORKSPACE_LISTS = {'staging': 'list_staging', 'exclusions': 'list_exclusions', 'search_history': 'list_search_history'}
_SEARCH_READS = {'search', 'current_results', 'new_records', 'relation_facts'}


def _candidate(record):
    if record.provenance.provider == 'wos':
        record = record.model_copy(update={'external_ids': direct_search_ids(record)})
    if not strong_identifiers(record.external_ids):
        return None
    versions = SearchCandidate.native_version_identities(record)
    if record.title is None:
        return SearchCandidate(record.external_ids, additional_identities=versions, titleless_evidence=record)
    return SearchCandidate(record.external_ids, SearchCandidate.normalize_evidence(record), additional_identities=versions)


def _record_detail(detail, fields):
    data = {'summary': detail.summary, 'identities': detail.identities, 'metadata': None}
    if detail.metadata is not None:
        include = _BIBLIOGRAPHY.union(*(_DETAIL_FIELDS[name] for name in fields))
        data['metadata'] = detail.metadata.model_dump(mode='json', include=include)
        if 'relations' in fields:
            data['metadata']['version_relations'] = version_relations_payload(detail.version_relations)
    return data


def _page(items, query):
    return dict(items=items[:query.limit], next_offset=next_offset(len(items), query.offset, query.limit))


class ResearchService:
    def __init__(self, host: WorkspaceTaskHost, *, login, bridge, browser_lock, publish, completion=None, materials=None):
        self.host, self._publish = host, publish
        self.completion, self._materials = completion, materials
        self._login = login
        self._wos = WoSBrowserQuery(login, bridge=bridge, browser_lock=browser_lock, workspace_tasks=host)
        # The Host's settings admission lock also orders Search admission, batch
        # commits, cancellation and Workspace screening.
        self._jobs = {}
        self._short_queries: dict[Event, ResearchTarget] = {}
        self._relation_binding = None
        self._relation_facts = {}

    def read(self, query: ReadRequest) -> dict:
        if query.scope == 'access':
            if query.staging_id is not None:
                raise ValueError('Access requires a saved Paper')
            if query.paper_id is None:
                return self.access_state()
            if query.repository_id is None:
                raise ValueError('Paper Access requires repository_id')
            with self.host.research_repository(read_only=True, expected_repository_id=query.repository_id) as repository:
                paper = repository.get(query.paper_id)
                saved = self.host.read_browser_services()
                service_id, assignment, service_ids = paper_access_scope(paper.metadata, saved)
                state = self._login.snapshot(saved)
                return state | {'repository_id': repository.repository_id,
                    'paper': dict(id=paper.id, assignment=assignment, service_id=service_id, service_ids=service_ids),
                    'services': [row for row in state['services'] if row['id'] in service_ids]}
        if query.scope == 'query_guide':
            configuration = self.host.accepted
            return provider_query_guide(configuration.browser if configuration else None)
        if query.scope == 'configured_sources':
            configuration = self.host.accepted
            return configured_scope(configuration.browser if configuration else None, offset=query.offset, limit=query.limit)
        if query.scope != 'workspaces' and query.repository_id is None:
            raise ValueError('Supply repository_id from the Workspace list')
        try:
            with self.host.research_repository(read_only=True, expected_repository_id=query.repository_id) as repository:
                return {'repository_id': repository.repository_id, **self._read(repository, query)}
        except PaperDatabaseMissing:
            accepted, epoch = self.host.capture_paper_configuration()
            if (query.scope != 'workspaces' or query.repository_id is not None
                    or accepted is not None and (accepted.workspace_database is not None
                                                  or self.host.has_observed_database(accepted, epoch))):
                raise
            return dict(repository_id=None, items=[], next_offset=None)

    def access_state(self):
        return self._login.snapshot(self.host.read_browser_services())

    def prepare_access(self, service_ids):
        return self._login.start(self.host.config_path, service_ids=service_ids)

    def _read(self, repository, query):
        scope, workspace, search = query.scope, query.workspace_id, query.search_id
        paging = dict(limit=fetch_limit(query.limit), offset=query.offset)
        if scope == 'completion':
            if query.paper_id is None:
                raise ValueError('Completion status requires paper_id')
            paper = repository.get(query.paper_id)
            return {'completion': self.completion.observed_state(
                repository.database_identity, repository.repository_id, query.paper_id, paper.completion),
                'lookup_targets': [target._asdict() for target in sorted(lookup_targets(paper))]}
        if scope == 'workspaces':
            return _page(repository.list_workspaces(active_only=True, **paging), query)
        if scope == 'library_papers':
            paging['include_abstract'] = 'abstract' in query.fields
            if query.source_key is not None:
                configuration, _ = self.host.capture_paper_configuration()
                def select_source(facts):
                    return RepositorySources.read(configuration.browser, facts).papers.get(query.source_key, ())
                return _page(repository.list_library(select_source_papers=select_source, **paging), query)
            return _page(repository.list_library(**paging), query)
        if scope == 'paper_notes':
            return dict(items=repository.read_paper_notes(query.paper_ids or (query.paper_id,)))
        if scope == 'paper':
            ref = RecordRef(staging_id=query.staging_id, paper_id=query.paper_id)
            if ref.staging_id is not None and workspace is None:
                raise ValueError('A staging record requires workspace_id')
            registry = self.host.peek()
            gate = registry.paper_gate() if registry is not None and registry._identity == repository.database_identity else nullcontext()
            with gate:
                detail = repository.get_literature(workspace, **ref.model_dump(),
                    include_versions=bool({'dates', 'relations'}.intersection(query.fields)))
                paper = _record_detail(detail, query.fields)
                if (paper_id := detail.summary.paper_id) is not None:
                    paper['workspaces'] = repository.paper_workspaces(paper_id)
                    page = self._materials.materials(repository, paper_id, offset=query.offset, limit=query.limit)
                    paper['materials'] = material_page_payload(repository, paper_id, page, self.host.document_processing)
            return {'paper': paper}
        if workspace is None:
            raise ValueError('This Read scope requires workspace_id')
        if scope == 'workspace_note':
            return dict(workspace_id=workspace, note=repository.read_workspace_note(workspace))
        if scope == 'papers':
            return _page(repository.list_workspace_papers(workspace, include_abstract='abstract' in query.fields, **paging), query)
        if scope in _WORKSPACE_LISTS:
            if scope == 'staging':
                paging['include_abstract'] = 'abstract' in query.fields
            items = getattr(repository, _WORKSPACE_LISTS[scope])(workspace, **paging)
            if scope == 'search_history':
                items = [self._history(item) for item in items]
            return _page(items, query)
        if scope in _SEARCH_READS:
            if search is None:
                raise ValueError('This Read scope requires search_id')
            history = self._history(repository.get_search_history(workspace, search))
            if scope == 'search':
                return {'search': history}
            if scope == 'relation_facts':
                self._bind_relation_facts(repository)
                retained = self._relation_facts.get((workspace, search))
                items, truncated = retained if retained is not None else ({}, False)
                limit = paging['limit']
                start = min(query.offset, len(items))
                stop = None if limit is None else min(len(items), start + limit)
                facts = tuple(islice(items.values(), start, stop))
                return {'search': history, 'available': retained is not None, 'truncated': truncated,
                        **_page(facts, query)}
            items = repository.list_search_results(workspace, search,
                view='new' if scope == 'new_records' else 'current', include_abstract='abstract' in query.fields, **paging)
            return {'search': history, **_page(items, query)}
        raise ValueError('Unsupported Read scope')

    def complete_metadata(self, target: PaperTarget, operation: Literal['api', 'web'], refresh=False, refresh_targets=None):
        return self.completion.start(target.repository_id, target.paper_id, operation,
                                     refresh=refresh, refresh_targets=refresh_targets)

    def retry_completion(self, target: PaperTarget, task_id: UUID):
        return self.completion.retry(target.repository_id, target.paper_id, task_id)

    def material_handoff(self, target: PaperTarget):
        return self._materials.handoff(target.paper_id, target.repository_id)

    def acquire_material(self, target: PaperTarget, request: MaterialRequest, *, selected_path=None, selected_identity=None):
        if request.operation == 'import' and (selected_path is None) == (request.handoff_id is None):
            raise ValueError('Import requires one approved local file or handoff')
        if selected_path is not None and request.operation != 'import':
            raise ValueError('Only Import accepts a selected local file')
        options = request.model_dump()
        if selected_path is not None:
            options.update(selected_path=selected_path, selected_identity=selected_identity)
        try:
            result = self._materials.start_material(target.paper_id, target.repository_id, **options)
        except (InvalidPaperState, PaperDatabaseBusy, PaperNotFoundError, StaleWriteError):
            raise
        except PaperStorageError:
            raise PaperStorageError('Material acquisition storage could not be read or updated.') from None
        except OSError:
            raise InvalidPaperState('The material file could not be accessed safely.') from None
        receipt = dict(repository_id=target.repository_id, paper_id=target.paper_id)
        if getattr(result, 'download_token', None) is None:
            return dict(receipt, outcome=result.status, material_id=result.paper.material.material_id)
        return dict(receipt, outcome='accepted', task_id=result.task_id, attempt=result.download_token.attempt,
                    material_id=result.download_token.material_id)

    def locate_material(self, target: PaperTarget, material_id: MaterialId,
                        representation: Literal['original', 'processed'] = 'original', result_id: UUID | None = None):
        if representation == 'processed':
            return self.host.document_processing.locate(target, material_id, result_id)
        if result_id is not None:
            raise ValueError('A result ID requires the processed representation')
        return self._materials.locate(target.paper_id, target.repository_id, material_id)

    def process_material(self, target: PaperTarget, material_id: MaterialId, task_id: UUID):
        return self.host.document_processing.start(target, material_id, task_id)

    def cancel_paper_task(self, target: PaperTarget, task_id: UUID, attempt: int | None = None,
                          material_id: MaterialId | None = None):
        if material_id is not None:
            if attempt is not None:
                raise ValueError('Use a material ID for document processing or an attempt for acquisition')
            return dict(accepted=self.host.document_processing.cancel(target, material_id, task_id))
        if attempt is None:
            return {'completion': self.completion.cancel(target.repository_id, target.paper_id, task_id)}
        # Runtime material task IDs use the hexadecimal UUID spelling.
        accepted = self._materials.cancel(target.paper_id, target.repository_id, task_id.hex, attempt)
        return dict(accepted=accepted)

    def _history(self, history):
        job = self._jobs.get(history.id)
        state = 'finished' if history.ended_at is not None else job.state if job else 'interrupted'
        if job is not None and history.ended_at is None and job.cancel.is_set():
            state = 'cancelling'
        if history.ended_at is None:
            finding = None
        elif history.reason == 'zero_matches' or (history.reason == 'exhausted' and history.matched_count == 0):
            finding = 'zero_matches'
        elif history.retrieved_count and not history.identified_count:
            finding = 'no_usable_records'
        elif history.identified_count and not history.new_count:
            finding = 'no_new_records'
        else:
            finding = None
        return asdict(history) | dict(state=state, finding=finding,
                                      retrieved_from=[history.query['provider']]
                                      if history.retrieved_count and history.query.get('provider') else [])

    def create_workspace(self, name: str, repository_id: UUID | None):
        with self.host.settings_lock:
            inputs = self.host.capture_inputs(credentials=False)
            if repository_id is None and inputs.workspace_database is not None:
                raise StaleWriteError('Repository was initialized; refresh before creating a Workspace')
            with self.host.research_repository(inputs, initialize=True, expected_repository_id=repository_id) as repository:
                return dict(repository_id=repository.repository_id, workspace=repository.create_workspace(name))

    def change_workspace(self, target: ResearchTarget, action: Literal['rename', 'remove', 'restore'], name):
        with self.host.research_repository(expected_repository_id=target.repository_id) as repository:
            if action == 'rename':
                workspace = repository.rename_workspace(target.workspace_id, name)
            elif action == 'restore':
                workspace = repository.restore_workspace(target.workspace_id)
            elif action == 'remove':
                workspace = repository.remove_workspace(target.workspace_id)
                jobs = self._stop_workspace(target, 'workspace_removed')
            else:
                raise ValueError('Unsupported Workspace action')
        if action == 'remove':
            for job in jobs:
                self._cancel_native(job)
        return dict(repository_id=target.repository_id, workspace=workspace)

    def save_note(self, target: ResearchTarget | PaperTarget, update: NoteUpdate):
        owner, object_id = ('paper', target.paper_id) if isinstance(target, PaperTarget) else ('workspace', target.workspace_id)
        with self.host.research_repository(expected_repository_id=target.repository_id) as repository:
            outcome, note = repository.save_note(owner, object_id, update)
        reply = target.model_dump() | dict(outcome=outcome, note=note)
        if outcome == 'merge_required':
            reply['merge'] = merge_note(update.base.markdown, update.markdown, note.markdown)
        return reply

    def screen(self, target: ResearchTarget, request: ScreeningRequest):
        from allfold.persistence.paper_models import LiteratureRef

        first_selections = []
        with self.host.research_repository(expected_repository_id=target.repository_id) as repository:
            origin = self.host.capture_inputs(credentials=False)
            workspace = target.workspace_id
            if request.action == 'reset_staging':
                result = dict(removed=repository.reset_staging(workspace))
                jobs = self._stop_workspace(target, 'staging_reset')
                self.clear_relation_facts(repository.database_identity, repository.repository_id, workspace)
            elif request.action == 'undo_exclusion':
                result = {'items': [dict(exclusion_id=key, removed=repository.remove_exclusion(workspace, key))
                                    for key in request.exclusion_ids]}
            else:
                items = tuple(LiteratureRef(**ref.model_dump()) for ref in request.records)
                if request.action == 'select':
                    result = {'items': repository.select_batch(workspace, items, first_selections=first_selections)}
                else:
                    result = {'items': repository.exclude_batch(workspace, items)}
        if request.action == 'reset_staging':
            for job in jobs:
                self._cancel_native(job)
        if completion := getattr(self, 'completion', None):
            for paper_id in first_selections:
                completion.start_selected(target.repository_id, paper_id, origin=origin)
        if request.action == 'select' and self._materials is not None:
            for paper_id in {item.paper_id for item in result['items'] if item.status in {'selected', 'unchanged'}}:
                self._materials.start_formal(target.repository_id, paper_id, origin=origin)
        return {'repository_id': target.repository_id, **result}

    @staticmethod
    def resolve_admitted(admitted):
        return admitted() if callable(admitted) else admitted

    def admit_search(self, target: ResearchTarget, query: SearchQuery):
        # Captured configuration supplies the effective journal range and the
        # Provider credential snapshot. Reads and previous queries supply neither.
        with self.host.settings_lock:
            inputs = self.host.capture_inputs()
            plan = prepare_search(query, inputs.browser)
            empty_scope = isinstance(query, KeywordSearch) and query.effective_scope == 'journal' and not plan.issns
            if is_short_search(query):
                return self._admit_short(target, query, inputs, plan, empty_scope)
            if not empty_scope:
                inputs.verify(**plan.scope)
            with self.host.research_repository(inputs, expected_repository_id=target.repository_id) as repository:
                if not empty_scope:
                    # Bind the Repository once before starting new work. Its
                    # initialization settles only histories from past lifetimes.
                    self.host.current(inputs=inputs)
                search_id = repository.start_search(target.workspace_id, plan.facts)
                if empty_scope:
                    history = repository.finish_search(target.workspace_id, search_id, reason='empty_scope')
                    return dict(repository_id=target.repository_id, search_id=search_id, search=self._history(history))

                job = _SearchJob(target, inputs, plan, search_id=search_id)
                registration = self.host.register_foreground(inputs, **plan.scope,
                    cancel=lambda: self._cancel_native(job), wait=job.settled.wait,
                    request_cancel=lambda: job.stop('interrupted'))
                self._jobs[search_id] = job
                try:
                    Thread(target=self._run, args=(job, query, registration), name=f'research-{search_id.hex[:8]}').start()
                except (RuntimeError, OSError):
                    self._jobs.pop(search_id)
                    registration.release()
                    repository.finish_search(target.workspace_id, search_id, reason='application_error',
                                             issue='Search worker could not start')
                    raise
        return dict(repository_id=target.repository_id, search_id=search_id)

    def _admit_short(self, target, query, inputs, plan, empty_scope):
        with self.host.research_repository(inputs, read_only=True, expected_repository_id=target.repository_id) as repository:
            repository.require_active_workspace(target.workspace_id)
        cancel, settled = Event(), Event()
        registration = self.host.register_foreground(inputs, **plan.scope, cancel=cancel.set, wait=settled.wait,
                                                     request_cancel=cancel.set)
        self._short_queries[cancel] = target
        return partial(self._short_result, target, query, inputs, plan, empty_scope, cancel, settled, registration)

    def _short_result(self, target, query, inputs, plan, empty_scope, cancel, settled, registration):
        from allfold.application.provider_search import keyword_aggregate
        from allfold.application.research_vocabulary import concept_lookup

        def guard():
            if cancel.is_set():
                raise Cancelled('Search cancelled')
            inputs.verify(**plan.scope)

        result = {'repository_id': target.repository_id, 'query': plan.facts}
        if isinstance(query, ConceptSearch):
            result['items'] = []
        else:
            result['matched_count'] = None
            if query.result == 'group_by':
                result['groups'] = []
        try:
            guard()
            if empty_scope:
                outcome = keyword_aggregate(None, query, plan.issns)
            else:
                with self.host.factory.open(cancel_event=cancel, request_guard=guard,
                                            deadline=time.monotonic() + inputs.config.workflow.short_query_seconds,
                                            mailto=inputs.config.crossref_mailto, providers=(query.provider,),
                                            credential=inputs.credential, limits=inputs.config.workflow.provider_http) as clients:
                    client = clients.provider(query.provider)
                    outcome = (concept_lookup(client, query) if isinstance(query, ConceptSearch)
                               else keyword_aggregate(client, query, plan.issns,
                                                      journal_issn_groups=plan.journal_issn_groups))
            guard()
        except Cancelled:
            outcome = {'reason': 'cancelled'}
        except ProviderBudgetExceeded:
            outcome = {'reason': 'budget_exhausted'}
        except OpenAlexCredentialError:
            outcome = {'reason': 'access_unavailable', 'detail': 'Provider credentials are unavailable'}
        except ProviderFailure as error:
            reason = 'access_unavailable' if error.kind == 'access' else 'upstream_failure'
            outcome = {'reason': reason, 'detail': str(error)}
        except OSError as error:
            logging.getLogger(__name__).warning('Direct query Provider I/O failed (%s)', type(error).__name__)
            outcome = {'reason': 'upstream_failure', 'detail': 'Provider transport could not be used or closed'}
        except ValueError:
            outcome = {'reason': 'upstream_failure', 'detail': 'Provider returned an unreadable or incomplete response'}
        finally:
            with self.host.settings_lock:
                # Remove can win while an outcome is still waiting for client cleanup.
                stopped = cancel.is_set()
                self._short_queries.pop(cancel)
                registration.release()
                settled.set()
        return result | ({'reason': 'cancelled'} if stopped else outcome)

    def cancel(self, target: ResearchTarget, search_id: UUID):
        with self.host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
            history = repository.get_search_history(target.workspace_id, search_id)
            job = self._jobs.get(search_id)
            accepted = job is not None and job.target == target and history.ended_at is None
            if accepted:
                job.stop('cancelled')
                self._publish('research-search', str(target.workspace_id))
        if accepted:
            self._cancel_native(job)
        return dict(repository_id=target.repository_id, search_id=search_id, cancellation_requested=accepted)

    def _stop_workspace(self, target, reason):
        if reason == 'workspace_removed':
            for cancel, workspace in self._short_queries.items():
                if workspace == target:
                    cancel.set()
        jobs = [job for job in self._jobs.values() if job.target == target]
        for job in jobs:
            job.stop(reason)
        return jobs

    def _cancel_native(self, job):
        if job.plan.wos_expression is not None:
            self._wos.cancel(job.search_id.hex)

    @staticmethod
    def _guard(job):
        if job.cancel.is_set():
            raise Cancelled('Search cancelled')
        job.inputs.verify(**job.plan.scope)

    def _progress(self, job, progress):
        activity = progress.activity
        waiting = activity.kind == ActivityKind.WAITING and activity.detail == 'Complete login or verification in BROWSER'
        state = 'waiting_for_authentication' if waiting else 'running'
        if job.state != state:
            job.state = state
            self._publish('research-search', str(job.target.workspace_id))

    def _save(self, job, records, retrieved, matched_total):
        candidates = tuple(candidate for record in records if (candidate := _candidate(record)) is not None)
        target = job.target
        with self.host.research_repository(job.inputs, expected_repository_id=target.repository_id) as repository:
            self._guard(job)
            repository.save_search_batch(target.workspace_id, job.search_id, candidates,
                                         retrieved_count=retrieved, matched_count=matched_total,
                                         completion_changes=job.completion_changes if self.completion else None)

    def _save_relations(self, job, count, unresolved, truncated):
        target = job.target
        with self.host.research_repository(job.inputs, expected_repository_id=target.repository_id) as repository:
            self._guard(job)
            self._bind_relation_facts(repository)
            key = target.workspace_id, job.search_id
            if count:
                repository.save_search_batch(target.workspace_id, job.search_id, (), retrieved_count=0, relation_count=count)
            elif repository.get_search_history(target.workspace_id, job.search_id).ended_at is not None:
                raise StaleWriteError('This Search no longer has authority to save relations')
            facts, previous_truncated = self._relation_facts.get(key, ({}, False))
            for fact in unresolved:
                facts.setdefault(json.dumps(fact, sort_keys=True, separators=(',', ':')), fact)
            self._relation_facts[key] = facts, previous_truncated or truncated

    def _bind_relation_facts(self, repository):
        _, epoch = self.host.capture_paper_configuration()
        binding = repository.database_identity, repository.repository_id, epoch
        if self._relation_binding != binding:
            self._relation_facts.clear()
            self._relation_binding = binding

    def clear_relation_facts(self, database_identity, repository_id, workspace_id):
        with self.host.settings_lock:
            if self._relation_binding is not None and self._relation_binding[:2] == (database_identity, repository_id):
                for key in tuple(self._relation_facts):
                    if key[0] == workspace_id:
                        del self._relation_facts[key]

    def _retrieve(self, job, query):
        from allfold.application.conference_evidence import conference_publication
        from allfold.application.provider_search import SearchOutcome, exact_lookup, keyword_search, relation_search

        def batch(records, retrieved, matched_total):
            self._save(job, records, retrieved, matched_total)

        def save_lookups(lookups):
            target = job.target
            with self.host.research_repository(job.inputs, expected_repository_id=target.repository_id) as repository:
                self._guard(job)
                repository.save_search_lookups(target.workspace_id, job.search_id, lookups)

        if job.plan.wos_expression is not None:
            try:
                outcome = self._wos.execute(inputs=job.inputs, service_id=query.service_id, query=job.plan.wos_expression,
                    cancel_event=job.cancel, workflow_id=job.search_id.hex, limit=query.limit, records_callback=batch,
                    scope_issns=job.plan.issns, progress_callback=lambda event: self._progress(job, event))
            except Cancelled:
                raise
            except (ElectronDisconnected, ValueError):
                return SearchOutcome('access_unavailable',
                    detail='WoS access is unavailable for the saved Web of Science Service. Check Settings Access.')
            reasons = {'caller_limit': 'limit_reached', 'export_failed': 'upstream_failure',
                       'query_failed': 'upstream_failure', 'timeout': 'budget_exhausted',
                       'authority_revoked': 'interrupted', 'cleanup_unconfirmed': 'application_error'}
            reason = reasons.get(outcome.reason, outcome.reason)
            return SearchOutcome(reason, outcome.total, '; '.join(outcome.limitations)[:800] or None)

        publisher_check = isinstance(query, ExactSearch) and query.provider == 'openalex' and query.namespace == 'openalex'
        with self.host.factory.open(cancel_event=job.cancel, request_guard=lambda: self._guard(job),
                                    deadline=None, mailto=job.inputs.config.crossref_mailto,
                                    providers=job.plan.scope['providers'], credential=job.inputs.credential,
                                    limits=job.inputs.config.workflow.provider_http) as clients:
            client = clients.provider(query.provider)
            if isinstance(query, ExactSearch):
                def exact_batch(records, retrieved, matched_total):
                    if publisher_check:
                        records = tuple(conference_publication(clients, record) for record in records)
                    batch(records, retrieved, matched_total)

                return exact_lookup(client, namespace=query.namespace, identifiers=job.plan.facts['identifiers'], batch=exact_batch,
                                    save_lookups=save_lookups)
            if isinstance(query, RelationSearch):
                return relation_search(client, query_type=query.query_type, direction=query.direction,
                    namespace=query.namespace, identifier=job.plan.facts['identifier'], limit=query.limit,
                    batch=batch, note=lambda count, rows, truncated: self._save_relations(job, count, rows, truncated))
            return keyword_search(client, expression=query.expression, issns=job.plan.issns,
                                  start=query.from_date, end=query.to_date, limit=query.limit, batch=batch,
                                  scope=query.effective_scope, source_ids=query.source_ids,
                                  keyword_ids=query.keyword_ids, topic_ids=query.topic_ids,
                                  primary_topic_ids=query.primary_topic_ids, sort=query.sort, category=query.category,
                                  sort_by=query.sort_by, sort_order=query.sort_order)

    def _run(self, job, query, registration):
        reason, issue = 'application_error', None
        counts = {}
        try:
            outcome = self._retrieve(job, query)
            reason, issue = outcome.reason, outcome.detail
            counts['matched_count'] = outcome.matched_total
        except Cancelled:
            reason = 'cancelled'
        except ProviderBudgetExceeded:
            reason, issue = 'budget_exhausted', 'Provider request budget expired'
        except ProviderHTTPError as error:
            reason, issue = 'upstream_failure', f'Provider HTTP failure ({error.status})'
        except OpenAlexCredentialError:
            reason, issue = 'access_unavailable', 'Provider credentials are unavailable'
        except (PaperStorageError, ContentChangedError):
            reason, issue = 'storage_error', 'Repository batch could not be saved'
        except (OSError, ValueError, RuntimeError) as error:
            reason, issue = 'upstream_failure', type(error).__name__
        except Exception as error:
            issue = type(error).__name__
            logging.getLogger(__name__).error('Search worker failed with %s', issue)
        finally:
            with self.host.settings_lock:
                try:
                    self.host.settle_search(job.inputs, job.target.repository_id, job.target.workspace_id, job.search_id,
                        reason=job.stop_reason or reason, issue=issue, **counts)
                except (PaperStorageError, ContentChangedError, OSError) as error:
                    logging.getLogger(__name__).error('Search History could not be settled: %s', type(error).__name__)
                finally:
                    self._jobs.pop(job.search_id, None)
                    registration.release()
                    job.settled.set()
            for before, after in job.completion_changes.values():
                if self._materials is not None:
                    self._materials.metadata_updated(before, after, origin=job.inputs)
                if self.completion is not None and not job.cancel.is_set():
                    self.completion.start_enriched(job.target.repository_id, before, after, origin=job.inputs)
