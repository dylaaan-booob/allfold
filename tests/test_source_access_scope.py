from dataclasses import replace

from allfold.application.browser_services import BrowserServiceSnapshot, paper_access_scope
from allfold.config import JournalConfig
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from allfold.source_identity import OpenAlexSource, SerialSource
from safety_config_helpers import current_library


def test_removing_configuration_unassigns_access_for_the_actual_source(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    before = read_user_state(config)
    actual = PaperMetadata(title="An existing Paper", source_identity=SerialSource(issn_l=journal.key))
    unrelated = PaperMetadata(title="Another Paper", journal_issns=("0028-0836",))
    other_source = PaperMetadata(title="An OpenAlex source", journal_issns=(journal.key,),
                                 source_identity=OpenAlexSource(source_id="S101"))

    assert before.state.journals == (journal,)
    assert paper_access_scope(actual, BrowserServiceSnapshot.read(config)) == (
        service.id, "assigned", (service.id,),
    )
    assert paper_access_scope(unrelated, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())
    assert paper_access_scope(other_source, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())

    compare_write_user_state(config, replace(before.state, journals=()), before.revision)
    after = read_user_state(config)
    assert after.state.journals == ()
    assert paper_access_scope(actual, BrowserServiceSnapshot.read(config)) == (None, "unassigned", ())
    assert after.state.access_services == (service,)


def test_configuring_a_previous_source_does_not_restore_the_removed_mapping(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    before = read_user_state(config)
    removed = compare_write_user_state(config, replace(before.state, journals=()), before.revision)
    unassigned = journal.model_copy(update={"access_service_id": None})

    configured = compare_write_user_state(config, replace(removed.state, journals=(unassigned,)), removed.revision)
    assert configured.state.journals[0].access_service_id is None
    assert configured.state.access_services == (service,)


def test_direct_carriers_keep_no_service_as_a_distinct_assignment(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    online = JournalConfig(name='Online archive', eissn='1541-0420')
    saved = BrowserServiceSnapshot.read(config)
    snapshot = replace(saved, journals=(journal, online), journal_source_ids=((journal.key, 'S1'), (online.key, 'S44')))
    serial = SerialSource(issn=journal.key, eissn=online.key)
    ambiguous = PaperMetadata(title='Two carriers', source_identity=serial)
    assert paper_access_scope(ambiguous, snapshot) == (None, 'ambiguous', (service.id,))
    unassigned = PaperMetadata(title='Only the unassigned carrier agrees',
        source_identity=serial.model_copy(update={'openalex_source_id': 'S44'}))
    assert paper_access_scope(unassigned, snapshot) == (None, 'unassigned', ())
    for fields in ({'source_type': 'conference'}, {'publication_type': 'preprint'}):
        non_journal = PaperMetadata(title='Non-journal record', source_identity=serial, **fields)
        assert paper_access_scope(non_journal, snapshot) == (None, 'unassigned', ())
