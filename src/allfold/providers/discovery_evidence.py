"""Keep only explicit identity, location and version/date facts from native hits."""
from datetime import datetime, timezone
import re
from urllib.parse import quote

from allfold.identifiers import (normalize_external_id, normalize_openalex_source_id, pmlr_article_identity,
    valid_doi, supported_preprint_uri)
from allfold.models import (Author, CitationCount, EvidenceDateKind, ExternalIds,
    MetadataSource, ProviderRecordRef, ProviderTopic, ProviderWorkEvidence)
from allfold.providers.integrated import DiscoveryError
from allfold.paper_dates import source_date
from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource, reliable_serial_identifiers
from allfold.pdf_facts import openalex_discovery_facts, openalex_location_dois, stable_discovery_url




def _openalex_associations(raw, now):
    related, refs, locations = set(), set(), []
    for location in raw.get('locations', []):
        if not isinstance(location, dict):
            continue
        related.update(openalex_location_dois(location))
        for field in ('landing_page_url', 'pdf_url'):
            url = location.get(field)
            if stable_discovery_url(url) is None:
                continue
            venue = location.get('source') or {}
            locations.append(MetadataSource(provider='openalex', record_id=venue.get('id') or venue.get('display_name') or url,
                retrieved_at=now, url=url, version=location.get('version')))
            if target := supported_preprint_uri(url):
                platform, identifier = target
                refs.add(ProviderRecordRef(provider=platform, record_id=identifier, kind='hosted_location'))
                if platform in {'biorxiv', 'medrxiv'}:
                    related.add(identifier)
    return related, refs, locations


def _published_pmlr_location(locations):
    candidates = {}
    for location in locations:
        if not isinstance(location, dict) or location.get('version') != 'publishedVersion':
            continue
        venue = location.get('source') or {}
        if venue.get('type') == 'conference' and (identifier := pmlr_article_identity(location.get('landing_page_url'))):
            candidates[(identifier, normalize_openalex_source_id(venue.get('id')))] = location
    if len(candidates) == 1:
        (identifier, _), location = candidates.popitem()
        return identifier, location
    return None, None


def _records(values):
    return (item for item in values if isinstance(item, dict)) if isinstance(values, list) else ()


def _citation_counts(provider, count, observed_at):
    return (CitationCount(provider=provider, count=count, observed_at=observed_at),) if type(count) is int and count >= 0 else ()


def _openalex_terms(raw):
    topics, indexed = {}, []
    primary = raw.get('primary_topic')
    primary_id = primary.get('id') if isinstance(primary, dict) else None
    for item in _records([*(raw.get('topics') or ()), primary]):
        identifier = item.get('id')
        if isinstance(identifier, str) and re.fullmatch(r'(?:https://openalex[.]org/)?T[0-9]+', identifier):
            if isinstance(name := item.get('display_name'), str) and name.strip():
                key = identifier.rsplit('/', 1)[-1]
                topics[key] = ProviderTopic(value=name, source='openalex', kind='topic', identifier=key,
                    namespace='openalex_topic', role='primary' if identifier == primary_id else None)
    for item in _records(raw.get('keywords')):
        identifier, name = item.get('id'), item.get('display_name')
        if not isinstance(name, str) or not name.strip():
            continue
        key = identifier.removeprefix('https://openalex.org/keywords/') if isinstance(identifier, str) else ''
        if re.fullmatch(r'[a-zA-Z0-9_-]+', key):
            indexed.append(ProviderTopic(value=name, source='openalex', kind='keyword', identifier=key,
                namespace='openalex_keyword'))
    for item in _records(raw.get('mesh')):
        identifier, name = item.get('descriptor_ui'), item.get('descriptor_name')
        if isinstance(name, str) and name.strip():
            indexed.append(ProviderTopic(value=name, source='openalex', kind='mesh',
                identifier=identifier if isinstance(identifier, str) and re.fullmatch(r'D[0-9]+', identifier) else None,
                namespace='mesh_descriptor', role='major' if item.get('is_major_topic') is True else None))
    return tuple(indexed), tuple(topics.values())


def _openalex_refs(values, root):
    return tuple(dict.fromkeys(ProviderRecordRef(provider='openalex', record_id=identifier)
        for value in values if (identifier := normalize_external_id('openalex', value)) and identifier != root))


def normalize_openalex(raw, _source, *, selected_location=None):
    primary = raw.get('primary_location') or {}
    location = selected_location if selected_location is not None else primary
    if location.get('raw_type') == 'journal-issue':
        return None
    record_id = str(raw.get('id') or '')
    root = normalize_external_id('openalex', record_id)
    if not root:
        raise DiscoveryError('OpenAlex record lacks reliable Work identity')
    now = datetime.now(timezone.utc)
    abstract = raw.get('abstract_inverted_index') or {}
    tokens = {i: word for word, positions in abstract.items() for i in positions}
    aggregate_doi = valid_doi(raw.get('doi'))
    # A Source-scoped result can describe a secondary publication on the same Work.
    secondary = selected_location is not None and location != primary
    reported = openalex_location_dois(location)
    doi = next(iter(reported)) if len(reported) == 1 else None
    if secondary and doi == aggregate_doi and doi in openalex_location_dois(primary):
        doi = None
    if not secondary and not reported and not pmlr_article_identity(location.get('landing_page_url')):
        doi = aggregate_doi
    pmlr_locations = (location,) if selected_location is not None else (primary, *(raw.get('locations') or ()))
    pmlr_id, pmlr_location = _published_pmlr_location(pmlr_locations)
    if (pmlr_location is not None and (not doi or doi.startswith('10.48550/arxiv.'))
            and raw.get('type') not in {'preprint', 'posted-content'}):
        location = pmlr_location
    identifiers = {'openalex': record_id, 'doi': doi}
    related, hosted, locations = _openalex_associations(raw, now)
    refs = set()
    # A Work can retain a preprint's PMID when its top DOI is formal.
    for namespace in ('pmid', 'pmcid'):
        if identifier := normalize_external_id(namespace, (raw.get('ids') or {}).get(namespace)):
            refs.add(ProviderRecordRef(provider=namespace, record_id=identifier))
    venue = location.get('source') or {}
    venue_type = venue.get('type')
    source_id = normalize_openalex_source_id(venue.get('id'))
    issns, linking = (), ()
    if venue_type in {None, 'journal'}:
        issns = reliable_serial_identifiers(value for value in venue.get('issn') or [] if isinstance(value, str))
        linking = reliable_serial_identifiers([venue['issn_l']]) if isinstance(venue.get('issn_l'), str) else ()
    source_identity = None
    if linking or issns:
        source_identity = SerialSource(issn_l=linking[0] if linking else None, other_issns=issns,
                                       openalex_source_id=source_id)
    elif source_id:
        source_identity = OpenAlexSource(source_id=source_id)
    source_name = venue.get('display_name')
    preprint = raw.get('type') in {'preprint', 'posted-content'}
    if preprint:
        primary = {ref for key in ('landing_page_url', 'pdf_url')
                   if (ref := supported_preprint_uri(location.get(key)))}
        if len(primary) == 1:
            platform, identifier = primary.pop()
            source_identity = PreprintPlatform(platform=platform)
            if platform == 'arxiv':
                identifiers['arxiv'] = identifier
                if doi and normalize_external_id('doi', doi) != '10.48550/arxiv.' + identifier:
                    related.add(doi)
                    identifiers['doi'] = None
            else:
                if doi and doi != identifier:
                    related.add(doi)
                identifiers['doi'] = identifier
        # MED identifiers seen in OpenAlex can point at a different version.
        # Confirm them through Exact Lookup before promoting them to identity.
        if isinstance(source_identity, SerialSource):
            source_identity = OpenAlexSource(source_id=source_id) if source_id else None
        issns = ()
    if not preprint and doi and (doi.startswith('10.48550/arxiv.') or any(
            ref.provider in {'biorxiv', 'medrxiv'} and ref.record_id == doi for ref in hosted)):
        # A Work can point to a formal venue while carrying the preprint's DOI.
        related.add(doi)
        identifiers['doi'] = None
    if not preprint and aggregate_doi and aggregate_doi != identifiers['doi']:
        related.add(aggregate_doi)
    if not preprint and identifiers['doi'] is None and pmlr_id:
        hosted.add(ProviderRecordRef(provider='pmlr', record_id=pmlr_id, kind='hosted_location'))
        if not any(item.url == pmlr_location['landing_page_url'] for item in locations):
            locations.append(MetadataSource(provider='openalex', record_id=source_id or source_name or pmlr_id,
                retrieved_at=now, url=pmlr_location['landing_page_url'], version='publishedVersion'))
    conference = source_name if not preprint and venue_type == 'conference' else None
    is_journal = not preprint and venue_type in {None, 'journal'} and bool(source_name)
    work_type = 'preprint' if preprint else 'conference' if conference else 'journal' if is_journal else None
    indexed_terms, topics = _openalex_terms(raw)
    publication_date = raw.get('publication_date')
    precision = raw.get('publication_date_precision')
    if isinstance(publication_date, str) and precision in {'month', 'year'}:
        publication_date = publication_date[:7 if precision == 'month' else 4]
    biblio = raw.get('biblio') or {}
    pages = '-'.join(dict.fromkeys(value for key in ('first_page', 'last_page')
                                  if isinstance(value := biblio.get(key), str) and value.strip())) or None
    for field in ('parent_works', 'pull_notice_works'):
        for item in _records(raw.get(field)):
            if (identifier := normalize_external_id('openalex', item.get('id'))) and identifier != root:
                hosted.add(ProviderRecordRef(provider='openalex', record_id=identifier, kind='work_link',
                                             note=item.get('link_type') or None))
    return ProviderWorkEvidence(provenance=MetadataSource(provider='openalex', record_id=record_id, retrieved_at=now, url=record_id),
        title=raw.get('title'), journal=source_name if is_journal else None, journal_issns=issns,
        source_identity=source_identity, source_name=source_name, source_type=venue_type,
        conference=conference, publication_type=work_type, publication_date=publication_date,
        volume=biblio.get('volume'), issue=biblio.get('issue'), pages=pages,
        related_dois=tuple(sorted(related - {identifiers['doi']})),
        related_ids=tuple(sorted(refs, key=lambda x: (x.provider, x.record_id))),
        associations=tuple(sorted(hosted, key=lambda x: (x.provider, x.record_id, x.note or ''))),
        references=_openalex_refs(raw.get('referenced_works') or (), root),
        related_works=_openalex_refs(raw.get('related_works') or (), root),
        citation_counts=_citation_counts('openalex', raw.get('cited_by_count'), now),
        indexed_terms=indexed_terms, provider_topics=topics,
        locations=tuple(locations), abstract=' '.join(tokens[i] for i in sorted(tokens)) or None,
        discovery_facts=(openalex_discovery_facts(raw, now),)
            if not secondary and identifiers['doi'] == aggregate_doi else (),
        external_ids=ExternalIds(**identifiers),
        authors=tuple(Author(name=x['author']['display_name']) for x in raw.get('authorships', []) if x.get('author', {}).get('display_name')))


def _europe_pmc_associations(raw):
    source_id, record_id = raw.get('source'), raw.get('id')
    if not isinstance(source_id, str) or not isinstance(record_id, str):
        raise DiscoveryError('Europe PMC record lacks reliable source/identity')
    identity = normalize_external_id('europe_pmc', f'{source_id}:{record_id}')
    if identity is None or not source_id.isupper():
        raise DiscoveryError('Europe PMC record lacks reliable source/identity')
    preprint = source_id == 'PPR'
    ids = {'europe_pmc': identity, 'doi': normalize_external_id('doi', raw.get('doi'))}
    if source_id == 'MED':
        pmid = normalize_external_id('pmid', record_id)
        if not pmid or raw.get('pmid') and normalize_external_id('pmid', raw['pmid']) != pmid:
            raise DiscoveryError('Europe PMC MED record has inconsistent PMID')
        ids['pmid'] = pmid
    related, refs, dates = set(), set(), []
    if pmcid := normalize_external_id('pmcid', raw.get('pmcid')):
        if preprint:
            refs.add(ProviderRecordRef(provider='pmcid', record_id=pmcid))
        else:
            ids['pmcid'] = pmcid
    if source_id == 'PMC' and (pmcid := normalize_external_id('pmcid', record_id)):
        if ids.get('pmcid') not in {None, pmcid}:
            raise DiscoveryError('Europe PMC PMC record has inconsistent PMCID')
        ids['pmcid'] = pmcid
    publisher = str((raw.get('bookOrReportDetails') or {}).get('publisher') or '').strip().casefold()
    source_identity = None
    if preprint and publisher in {'biorxiv', 'medrxiv'} and ids['doi'] and ids['doi'].startswith(('10.1101/', '10.64898/')):
        source_identity = PreprintPlatform(platform=publisher)
        refs.add(ProviderRecordRef(provider=publisher, record_id=ids['doi'], relation='preprint', version_family='doi:' + ids['doi']))
    for relation in _records((raw.get('commentCorrectionList') or {}).get('commentCorrection')):
        if str(relation.get('type', '')).strip().casefold() not in {'preprint in', 'preprint of'}:
            continue
        target_preprint = str(relation.get('type', '')).strip().casefold() == 'preprint in'
        doi = normalize_external_id('doi', relation.get('doi'))
        reference = normalize_external_id('europe_pmc', f"{relation.get('source', '')}:{relation.get('id', '')}")
        if not target_preprint and doi and doi == ids['doi'] and preprint:
            ids['doi'] = None
        target_family = ('doi:' + doi if doi else 'europe_pmc:' + reference if reference else None) if target_preprint else None
        note = str(relation.get('note') or '').strip() or None
        if doi:
            related.add(doi)
        if reference or doi:
            refs.add(ProviderRecordRef(provider='europe_pmc' if reference else 'doi', record_id=reference or doi,
                relation='preprint' if target_preprint else 'published', kind='version_relation',
                version_family=target_family, peer_doi=doi if reference else None, note=note))
    version = str(raw.get('versionNumber') or '') or None
    versions = tuple(_records((raw.get('versionList') or {}).get('version')))
    family = ('doi:' + ids['doi'] if ids['doi'] else 'europe_pmc:' + identity) if preprint else None
    if not family:
        family = next(('europe_pmc:' + f"{item['source']}:{item['id']}" for item in versions
            if item.get('source') == 'PPR' and item.get('id')), None)
    current = source_date(raw.get('firstPublicationDate'), kind=EvidenceDateKind.PREPRINT if preprint else EvidenceDateKind.PUBLISHED,
        source_label='firstPublicationDate', record_id=identity, version=version, version_family=family if preprint else None,
        publication_type='preprint' if preprint else 'journal', first_version=preprint and version == '1')
    if current:
        dates.append(current)
    for item in versions:
        src, key = item.get('source'), item.get('id')
        if not src or not key:
            continue
        reference = normalize_external_id('europe_pmc', f'{src}:{key}')
        if not reference:
            continue
        relation = ('version' if preprint else 'preprint') if src == 'PPR' else 'published' if preprint else None
        doi = normalize_external_id('doi', item.get('doi'))
        if doi:
            if relation == 'published' and doi == ids['doi']:
                ids['doi'] = None
            related.add(doi)
        refs.add(ProviderRecordRef(provider='europe_pmc', record_id=reference, relation=relation,
            kind='version_relation' if relation in {'preprint', 'published'} else None,
            version_family=family if relation in {'version', 'preprint'} else None,
            peer_doi=doi if relation in {'preprint', 'published'} else None))
        if doi and relation == 'version':
            refs.add(ProviderRecordRef(provider='doi', record_id=doi, relation=relation, version_family=family))
        number = str(item.get('versionNumber') or '') or None
        event = source_date(item.get('firstPublishDate'), kind=EvidenceDateKind.PREPRINT if src == 'PPR' else EvidenceDateKind.PUBLISHED,
            source_label='firstPublishDate', record_id=reference, version=number, version_family=family if src == 'PPR' else None,
            publication_type='preprint' if src == 'PPR' else 'journal',
            first_version=src == 'PPR' and number == '1')
        if event:
            dates.append(event)
    return identity, preprint, ids, related, refs, dates, version, source_identity


def normalize_europe_pmc(raw, _source):
    if not isinstance(raw.get('title'), str) or not raw['title'].strip():
        raise DiscoveryError('Europe PMC record lacks title')
    source_id, record_id = raw.get('source'), raw.get('id')
    identity, preprint, ids, related, refs, dates, version, source_identity = _europe_pmc_associations(raw)
    notes = sorted({f"{ref.provider}:{ref.record_id}: {ref.note}" for ref in refs if ref.note})
    keywords = (raw.get('keywordList') or {}).get('keyword') or ()
    journal_info = raw.get('journalInfo') or {}
    journal = journal_info.get('journal') or {}
    journal_name = journal.get('title') or raw.get('journalTitle')
    print_issn = reliable_serial_identifiers(value for value in (journal.get('issn'),) if isinstance(value, str))
    electronic = reliable_serial_identifiers(value for value in (journal.get('essn'),) if isinstance(value, str))
    issns = reliable_serial_identifiers((*print_issn, *electronic,
        *(value for value in (raw.get('journalIssn'),) if isinstance(value, str))))
    if issns and not preprint:
        source_identity = SerialSource(issn=print_issn[0] if print_issn else None,
            eissn=electronic[0] if electronic else None, other_issns=issns)
    indexed_terms = [ProviderTopic(value=value, source='europe_pmc', kind='keyword')
                     for value in keywords if isinstance(value, str) and value.strip()]
    for item in _records((raw.get('meshHeadingList') or {}).get('meshHeading')):
        name = item.get('descriptorName')
        if not isinstance(name, str) or not name.strip():
            continue
        identifier = item.get('descriptorUI') or item.get('descriptorUi')
        indexed_terms.append(ProviderTopic(value=name, source='europe_pmc', kind='mesh',
            identifier=identifier if isinstance(identifier, str) and re.fullmatch(r'D[0-9]+', identifier) else None,
            namespace='mesh_descriptor', role='major' if item.get('majorTopic_YN') == 'Y' else None))
    publisher = (raw.get('bookOrReportDetails') or {}).get('publisher')
    url = 'https://europepmc.org/article/' + quote(source_id, safe='') + '/' + quote(record_id, safe='')
    now = datetime.now(timezone.utc)
    publication_type = 'preprint' if preprint else 'journal' if journal_name or issns else None
    if publication_type is None:
        dates = [item.model_copy(update={'publication_type': None}) for item in dates]
    if (fact := source_date(raw.get('electronicPublicationDate'), EvidenceDateKind.PUBLISHED_ONLINE,
                            source_label='electronicPublicationDate', publication_type=publication_type)) and not preprint:
        dates.append(fact)
    source_type = 'repository' if preprint else 'journal' if publication_type == 'journal' else None
    references = []
    if not preprint and (links := raw.get('referenceList')):
        for entry in _records(links.get('reference')) if isinstance(links, dict) else ():
            native = normalize_external_id('europe_pmc', f"{entry.get('source', '')}:{entry.get('id', '')}")
            if native and native != identity and entry.get('match') != 'N':
                references.append(ProviderRecordRef(provider='europe_pmc', record_id=native))
            if (doi := normalize_external_id('doi', entry.get('doi'))) and doi != ids['doi']:
                references.append(ProviderRecordRef(provider='doi', record_id=doi))
    return ProviderWorkEvidence(provenance=MetadataSource(provider='europe_pmc', record_id=identity,
        retrieved_at=now, version=version, note='; '.join(notes) or None, url=url),
        title=raw['title'], journal=None if preprint else journal_name,
        journal_issns=() if preprint else issns, source_identity=source_identity,
        source_name=publisher if preprint else journal_name, source_type=source_type,
        publication_type=publication_type, publication_date=raw.get('firstPublicationDate'),
        volume=journal_info.get('volume'), issue=journal_info.get('issue'), pages=raw.get('pageInfo'),
        related_dois=tuple(sorted(related - {ids['doi']})),
        related_ids=tuple(sorted(refs, key=lambda x: (x.provider, x.record_id, x.relation or ''))),
        references=tuple(dict.fromkeys(references)),
        citation_counts=_citation_counts('europe_pmc', raw.get('citedByCount'), now),
        dates=tuple(dates), abstract=raw.get('abstractText'), external_ids=ExternalIds(**ids),
        indexed_terms=tuple(indexed_terms), authors=tuple(Author(name=item['fullName'])
            for item in _records((raw.get('authorList') or {}).get('author')) if item.get('fullName')))
