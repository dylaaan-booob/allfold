"""Production Paper collection and explicit single-Paper retry composition."""
from dataclasses import replace
from uuid import UUID

from allfold.application.collection_runtime import BranchSpec
from allfold.application.document_metadata import document_metadata_branch
from allfold.application.necessary_metadata import necessary_metadata_branch, necessary_work_requests
from allfold.persistence.paper_repository import InvalidPaperState, StaleWriteError
from allfold.providers.integrated import PROVIDERS


class ProductionCollectionService:
    """Own only composition; the Workspace registry owns every task and resource."""
    def __init__(self, host):
        self.host = host

    def plan(self, *, paper=None, metadata=None, identities=(), records=(), facts=(), required=(), config=None, browser=None):
        if paper is not None:
            metadata = paper.metadata
            identities = set(identities) | {(item.namespace, item.value) for item in paper.identities}
        if metadata is None:
            raise InvalidPaperState('Collection requires complete Paper metadata')
        if config is None:
            inputs = self.host.capture_inputs()
            config = inputs.config
            if browser is None:
                browser = inputs.browser
        records, facts = tuple(records), tuple(facts)
        if paper is not None and not records:
            from allfold.application.necessary_metadata import paper_evidence_records
            records = paper_evidence_records(paper)
        # A declared related Work is a purpose; an ordinary field gap is not.
        required = tuple(sorted(set(required) | necessary_work_requests(records)))
        if any(namespace == 'doi' for namespace, _ in identities):
            if browser is None:
                from allfold.application.workspace import paper_service_assignment
                service_id, assignment = paper_service_assignment(metadata, config.journals)
            else:
                from allfold.application.browser_services import paper_access_scope
                service_id, assignment, _ = paper_access_scope(metadata, browser)
            if assignment == 'ambiguous':
                def fail_access(context):
                    raise InvalidPaperState('Paper has ambiguous Access Service assignment')
                document = BranchSpec('document', fail_access, service_id=None)
            else:
                document = replace(document_metadata_branch(), service_id=service_id)
        else:
            document = BranchSpec('document', skip_reason='No reliable DOI or confirmed article entrance', service_id=None)
        api = replace(necessary_metadata_branch(providers=PROVIDERS, records=records, facts=facts,
            required=tuple(sorted(required))), service_id=None, mailto=config.crossref_mailto)
        return document, api

    def retry(self, paper_id, *, repository_id, expected_token, expected_attempt, caller_deadline=None):
        if expected_token is None or type(expected_attempt) is not int or expected_attempt < 1:
            raise StaleWriteError('Retry requires the exact Paper token and collection attempt')
        inputs = self.host.capture_inputs()
        registry = self.host.current(inputs=inputs)
        if UUID(str(repository_id)) != registry.repository_id:
            raise StaleWriteError('Retry belongs to another Repository')
        return registry.retry(paper_id, branches=lambda paper: self.plan(paper=paper, config=inputs.config,
                                                                        browser=inputs.browser),
            expected_token=expected_token, expected_attempt=expected_attempt, caller_deadline=caller_deadline, inputs=inputs)
