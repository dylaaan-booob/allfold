from dataclasses import replace

from allfold.application.browser_services import BrowserServiceSnapshot, paper_access_scope
from allfold.application.collection_planner import ProductionCollectionService
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from allfold.source_identity import OpenAlexSource, SerialSource
from safety_config_helpers import current_library


def test_unfollowing_preserves_access_to_the_actual_source(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    before = read_user_state(config)
    actual = PaperMetadata(title="An existing Paper", source_identity=SerialSource(issn_l=journal.key))
    unrelated = PaperMetadata(title="Another Paper", journal_issns=("0028-0836",))
    other_source = PaperMetadata(title="An OpenAlex source", journal_issns=(journal.key,),
                                 source_identity=OpenAlexSource(source_id="S101"))

    assert before.state.followed_journal_issns == frozenset(journal.identifiers)
    assert paper_access_scope(actual, BrowserServiceSnapshot.read(config)) == (
        service.id, "assigned", (service.id,),
    )
    assert paper_access_scope(unrelated, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())
    assert paper_access_scope(other_source, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())

    compare_write_user_state(config, replace(before.state, journals=()), before.revision)
    after = read_user_state(config)
    assert after.state.followed_journal_issns == frozenset()
    assert paper_access_scope(actual, BrowserServiceSnapshot.read(config)) == (
        service.id, "assigned", (service.id,),
    )
    document, _ = ProductionCollectionService(WorkspaceTaskHost(config)).plan(
        metadata=actual, identities={('doi', '10.1234/example')})
    assert document.service_id == service.id

    compare_write_user_state(config, replace(after.state, access_services=()), after.revision)
    assert paper_access_scope(actual, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())


def test_refollowing_retains_access_until_the_user_clears_it(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    before = read_user_state(config)
    unfollowed = compare_write_user_state(config, replace(before.state, journals=()), before.revision)
    unassigned = journal.model_copy(update={"access_service_id": None})

    followed = compare_write_user_state(config, replace(unfollowed.state, journals=(unassigned,)), unfollowed.revision)
    assert followed.state.journals[0].access_service_id == service.id
    assert followed.state.detached_source_access == ()

    cleared = compare_write_user_state(config, replace(followed.state, journals=(unassigned,)), followed.revision)
    assert cleared.state.journals[0].access_service_id is None
