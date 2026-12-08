"""Version-bound date facts shared by creation and explicit enrichment."""
from calendar import monthrange
from datetime import date
import re

from allfold.models import EvidenceDate, EvidenceDateKind
from allfold.identifiers import evidence_identifiers, normalize_external_id, related_identifiers, strong_identifiers


def source_date(value, kind=EvidenceDateKind.PUBLISHED, **fields):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}(?:-\d{2}){0,2}", value):
        return None
    parts = [int(part) for part in value.split("-")]
    try:
        return EvidenceDate(kind=kind, year=parts[0], month=parts[1] if len(parts) > 1 else None,
                            day=parts[2] if len(parts) > 2 else None, **fields)
    except ValueError:
        return None


def date_value(item: EvidenceDate) -> str:
    return (f"{item.year:04d}" + (f"-{item.month:02d}" if item.month else "")
            + (f"-{item.day:02d}" if item.day else ""))


def date_key(item: EvidenceDate):
    # Missing parts exist only in the sorting key, never in stored/display dates.
    return item.year, item.month or 1, item.day or 1, item.model_dump_json()


def merge_dates(*collections):
    facts = {}
    for collection in collections:
        for item in collection:
            # A newly discovered alias can refine the derived chain label without
            # making the same sourced event a new fact. Keep saved facts intact.
            facts.setdefault(item.model_dump_json(exclude={'version_family'}), item)
    return tuple(sorted(facts.values(), key=date_key))


def preprint_identity(namespace, identifier):
    if namespace == 'pubmed':
        namespace = 'pmid'
    if namespace in {'biorxiv', 'medrxiv'} and isinstance(identifier, str) and identifier.rpartition(':')[2].isdigit():
        identifier = identifier.rpartition(':')[0]
    if namespace in {'crossref', 'biorxiv', 'medrxiv'}:
        namespace = 'doi'
    value = normalize_external_id(namespace, identifier)
    if namespace == 'doi' and value and value.startswith('10.48550/arxiv.'):
        namespace, value = 'arxiv', normalize_external_id('arxiv', value.removeprefix('10.48550/arxiv.'))
    return f'{namespace}:{value}' if value else None


def _record_type(record):
    return record.publication_type or ('preprint' if record.provenance.provider in {'arxiv', 'biorxiv', 'medrxiv'} else
        'journal' if record.journal else 'conference' if record.conference else None)


def known_preprint_families(records):
    # Union only identities of one preprint version chain. A relation to another
    # preprint of the same research work does not establish the same chain.
    groups = []
    def add(keys):
        keys = set(filter(None, keys))
        if not keys:
            return
        for index in reversed(range(len(groups))):
            if keys & groups[index]:
                keys.update(groups.pop(index))
        groups.append(keys)
    for record in records:
        preprint = _record_type(record) == 'preprint'
        if preprint and record.provenance.provider != 'repository':
            keys = {preprint_identity(ns, value) for ns, value in strong_identifiers(record.external_ids)
                if ns in {'doi', 'arxiv', 'biorxiv', 'medrxiv', 'pmid'} or ns == 'europe_pmc' and value.startswith('PPR:')}
            keys.update(preprint_identity(ref.provider, ref.record_id) for ref in record.related_ids if ref.relation == 'version')
            add(keys or {f'{record.provenance.provider}:{record.provenance.record_id}'})
        elif preprint and record.external_ids.doi:
            # A saved Paper aggregates work identities from distinct systems.
            # Its primary DOI is known, but is not a same-chain assertion.
            add({preprint_identity('doi', record.external_ids.doi)})
        for ref in record.related_ids:
            if (ref.relation == 'preprint' or ref.provider in {'arxiv', 'biorxiv', 'medrxiv'}
                    or preprint and ref.relation == 'version'
                    or ref.provider == 'europe_pmc' and ref.record_id.startswith('PPR:')):
                add({preprint_identity(ref.provider, ref.record_id), ref.version_family})
        # A hosting location in OpenAlex establishes neither a version
        # chain nor an independent preprint-to-publication relationship.
        keys = evidence_identifiers(record) if record.provenance.provider == 'openalex' else related_identifiers(record)
        for namespace, value in keys:
            if (namespace in {'arxiv', 'biorxiv', 'medrxiv'}
                    or namespace == 'doi' and value.startswith(('10.48550/arxiv.', '10.1101/'))
                    or namespace == 'europe_pmc' and value.startswith('PPR:')):
                add({preprint_identity(namespace, value)})
        for item in record.dates:
            if item.kind == EvidenceDateKind.PREPRINT and (item.publication_type == 'preprint' or preprint):
                identity = preprint_identity(item.provider or record.provenance.provider, item.record_id or record.provenance.record_id)
                if item.version_family:
                    add({item.version_family, identity})
                elif not preprint:
                    add({identity})
    def rank(key):
        return ({'arxiv': 0, 'doi': 1, 'europe_pmc': 2}.get(key.partition(':')[0], 3), key)
    return {key: min(group, key=rank) for group in groups for key in group}


def collect_dates(records):
    evidence = []
    families = known_preprint_families(records)
    for record in records:
        dates = list(record.dates)
        record_type = _record_type(record)
        if (record.publication_date and record.provenance.provider != 'repository'
                and not any(item.kind in {EvidenceDateKind.SOURCE, EvidenceDateKind.PUBLISHED, EvidenceDateKind.PUBLISHED_ONLINE,
                    EvidenceDateKind.PREPRINT}
                    and date_value(item) == record.publication_date for item in dates)):
            parts = [int(part) for part in record.publication_date.split("-")]
            # A generic source date is not evidence for Accepted or an online event.
            kind = {"preprint": EvidenceDateKind.PREPRINT, "conference": EvidenceDateKind.SOURCE}.get(record_type, EvidenceDateKind.PUBLISHED)
            dates.append(EvidenceDate(source_label="publication_date" if record_type != "conference" else None, kind=kind, year=parts[0],
                month=parts[1] if len(parts) > 1 else None, day=parts[2] if len(parts) > 2 else None))
        for item in dates:
            family = item.version_family
            if item.kind == EvidenceDateKind.PREPRINT and (item.publication_type == 'preprint' or record_type == 'preprint'):
                identity = preprint_identity(item.provider or record.provenance.provider, item.record_id or record.provenance.record_id)
                family = families.get(family or identity)
                if family is None and record_type == 'preprint':
                    family = next((families[key] for ns, value in sorted(strong_identifiers(record.external_ids))
                        if (key := preprint_identity(ns, value)) in families), None)
            version = item.version
            if version is None and (record.provenance.provider != 'europe_pmc'
                                    or item.record_id in (None, record.provenance.record_id)):
                version = record.provenance.version
            evidence.append(item.model_copy(update={
                "provider": item.provider or record.provenance.provider,
                "record_id": item.record_id or record.provenance.record_id,
                "version": version,
                "version_family": family,
                "publication_type": item.publication_type or record_type,
                "url": item.url or record.provenance.url,
            }))
    return merge_dates(evidence)


def earliest_public_date(*values, today=None):
    today = (today or date.today()).isoformat()
    return min((value for value in values if value and value <= today), default=None)


def _preprint_date_families(item):
    identity = preprint_identity(item.provider, item.record_id)
    return {key for key in (item.version_family, identity) if key is not None}


def later_version_ends(evidence):
    ends = {}
    for item in evidence:
        if (item.kind == EvidenceDateKind.PREPRINT and not item.first_version
                and re.fullmatch(r'[vV]?(?:[2-9]|[1-9][0-9]+)', item.version or '')):
            month = item.month or 12
            end = date(item.year, month, item.day or monthrange(item.year, month)[1])
            for key in _preprint_date_families(item):
                ends[key] = min(end, ends.get(key, end))
    return ends


def inconsistent_first_versions(evidence, *, observed_ends=None):
    """Find v1 claims a dated later revision in the same family rules out."""
    later = later_version_ends(evidence)
    observed = observed_ends or {}
    return {item for item in evidence if item.kind == EvidenceDateKind.PREPRINT and item.first_version and any(
        min(later.get(key, date.max), observed.get(key, date.max)) < date(item.year, item.month or 1, item.day or 1)
        for key in _preprint_date_families(item))}


def native_publication_date(item):
    return (item.provider == 'pmlr' and item.publication_type == 'conference'
            and item.kind == EvidenceDateKind.PUBLISHED and item.source_label == 'citation_publication_date'
            or item.provider == 'crossref' and item.publication_type != 'preprint'
            and item.kind in {EvidenceDateKind.PUBLISHED, EvidenceDateKind.PUBLISHED_ONLINE}
            and item.source_label in {'published', 'published-print', 'published-online', 'issued'})


def aggregate_publication_date(item):
    # The fallback OpenAlex date for a conference is stored as an unlabelled SOURCE fact.
    return (item.provider == 'openalex' and item.publication_type != 'preprint'
            and (item.source_label == 'publication_date' or (
                item.source_label is None and item.publication_type == 'conference' and item.kind == EvidenceDateKind.SOURCE)))


def first_public_date(evidence, *, today=None):
    """Take the earliest known qualified public event at its original precision."""
    evidence = tuple(evidence)
    inconsistent = inconsistent_first_versions(evidence)
    return earliest_public_date(*(date_value(item) for item in evidence if (
        item.kind in {EvidenceDateKind.PUBLISHED, EvidenceDateKind.PUBLISHED_ONLINE}
        and item.publication_type != 'preprint'
        or item.kind == EvidenceDateKind.PREPRINT and item.first_version and item not in inconsistent
    )), today=today)


def journal_dates(evidence):
    return tuple(item for item in merge_dates(evidence)
        if item.publication_type == "journal" and item.kind != EvidenceDateKind.PREPRINT)
