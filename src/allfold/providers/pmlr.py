"""Native PMLR article and proceedings evidence."""

from collections import defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import urljoin

from allfold.identifiers import PMLR_ORIGIN, pmlr_article_identity, pmlr_article_path, pmlr_body_url
from allfold.models import Author, ExternalIds, MetadataSource, ProviderWorkEvidence, with_metadata_lookup
from allfold.paper_dates import source_date
from allfold.pdf_facts import PdfCandidateFact, PdfDiscoveryFacts
from allfold.providers.provider_http import DiscoveryError, ProviderHTTPError


def bibliography_key(value):
    """Normalize printed spelling and spacing, retaining token and author order."""
    text = unicodedata.normalize('NFKC', value or '').casefold()
    return ' '.join(re.findall(r'\w+', text.replace('_', ' ')))


class _Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.head = False
        self.meta = defaultdict(list)
        self.sections = defaultdict(list)
        self.section = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'head':
            self.head = True
        if self.head and tag == 'meta':
            name = attrs.get('name') or attrs.get('property')
            if name and (content := attrs.get('content')):
                self.meta[name].append(content.strip())
        section = tag, attrs.get('id')
        if section in {('code', 'bibtex'), ('div', 'abstract')}:
            self.section = section

    def handle_endtag(self, tag):
        if tag == 'head':
            self.head = False
        if self.section and tag == self.section[0]:
            self.section = None

    def handle_data(self, data):
        if self.section:
            self.sections[self.section[1]].append(data)

    def one(self, name):
        values = set(self.meta.get(name, ()))
        return values.pop() if len(values) == 1 else None


def lookup_publication(client, identifier):
    """Require the article's own published citation key and canonical URL."""
    path = pmlr_article_path(identifier)
    try:
        html = client.request(path, {}, response_format='html')
    except ProviderHTTPError as error:
        if error.status == 404:
            return None
        raise
    article = _Article()
    article.feed(html)
    article.close()
    urls = {*article.meta['citation_abstract_html_url'], *article.meta['og:url']}
    bibtex = ''.join(article.sections['bibtex'])
    citation = re.match(r'\s*@\w+\{\s*([^,]+),', bibtex)
    title, authors = article.one('citation_title'), article.meta['citation_author']
    conference = article.one('citation_conference_title')
    if (article.one('citation_publisher') != 'PMLR' or not urls
            or any(pmlr_article_identity(url) != identifier for url in urls)
            or not citation or citation[1].strip() != identifier or not title or not authors or not all(authors)
            or not conference or article.meta['citation_doi']):
        raise DiscoveryError('PMLR article did not confirm the exact DOI-free publication')

    url = PMLR_ORIGIN + path
    published = (article.one('citation_publication_date') or '').replace('/', '-') or None
    date = source_date(published, source_label='citation_publication_date', publication_type='conference')
    now = datetime.now(timezone.utc)
    pdf = article.one('citation_pdf_url')
    pdf = pdf if pmlr_body_url(identifier, pdf) else None
    volume = identifier.split('-', 2)[1][1:]
    pages = '-'.join(dict.fromkeys(value for field in ('citation_firstpage', 'citation_lastpage')
                                    if (value := article.one(field)))) or None
    candidates = (PdfCandidateFact(stage='P2', rule_id='R036', url=pdf, referer=url,
                                   field='citation_pdf_url', source_version='publishedVersion'),) if pdf else ()
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=now, target_pmlr=identifier, platform='pmlr', landing_url=url,
        content_type='conference-paper', candidates=candidates)
    record = ProviderWorkEvidence(
        provenance=MetadataSource(provider='pmlr', record_id=identifier, retrieved_at=now,
                                  url=url, landing_url=url, pdf_url=pdf, version='publishedVersion'),
        external_ids=ExternalIds(pmlr=identifier), title=title, authors=tuple(Author(name=name) for name in authors),
        abstract=''.join(article.sections['abstract']).strip() or None, publication_type='conference',
        publication_date=published if date else None, dates=(date,) if date else (),
        conference=conference, source_name=conference, source_type='conference',
        volume=volume, pages=pages, discovery_facts=(fact,))
    return with_metadata_lookup(record, 'pmlr', identifier, 'native', complete=True)


class _Volume(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = set()
        self.headings = []
        self.papers = []
        self.complete = False
        self.depth = 0
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        classes = (attrs.get('class') or '').split()
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonical.add(attrs.get('href'))
        if tag == 'div':
            if self.row is not None:
                self.depth += 1
            elif 'paper' in classes:
                self.row, self.depth = defaultdict(list), 1
        if self.row is not None:
            if tag == 'p' and 'title' in classes:
                self.field = ('p', self.row['title'])
            if tag == 'span' and 'authors' in classes:
                self.field = ('span', self.row['authors'])
            if tag == 'a' and attrs.get('href'):
                self.row['links'].append(attrs['href'])
        elif tag == 'h2':
            self.headings.append([])
            self.field = ('h2', self.headings[-1])

    def handle_endtag(self, tag):
        if self.field and tag == self.field[0]:
            self.field = None
        if tag == 'div' and self.row is not None:
            self.depth -= 1
            if self.depth == 0:
                self.papers.append(self.row)
                self.row = self.field = None
        if tag == 'html':
            self.complete = self.row is None

    def handle_data(self, data):
        if self.field:
            self.field[1].append(data)


def check_proceedings(client, publication, cache):
    """Prove the title and complete ordered byline occur once in the official volume."""
    directory = f'/v{publication.volume}/'
    url = PMLR_ORIGIN + directory
    key = 'pmlr-volume', directory
    if key not in cache:
        page = _Volume()
        page.feed(client.request(directory, {}, response_format='html'))
        page.close()
        cache[key] = page
    page = cache[key]
    if not page.complete or page.canonical != {url}:
        return None
    heading = bibliography_key(f'Volume {publication.volume}: {publication.conference}')
    names = (' '.join(parts) for parts in page.headings)
    years = {year for name in names if bibliography_key(name).startswith(heading + ' ')
             for year in re.findall(r'\b(?:19|20)[0-9]{2}\b', name)}
    if len(years) != 1:
        return None
    title = bibliography_key(publication.title)
    authors = tuple(bibliography_key(author.name) for author in publication.authors)
    records = []
    for paper in page.papers:
        if bibliography_key(''.join(paper['title'])) != title:
            continue
        byline = tuple(bibliography_key(name) for name in ''.join(paper['authors']).split(','))
        if not all(byline):
            return None
        if byline == authors:
            records.append({identifier for link in paper['links']
                            if (identifier := pmlr_article_identity(urljoin(url, link)))})
    if records == [{publication.provenance.record_id}]:
        return years.pop(), url
    return None
