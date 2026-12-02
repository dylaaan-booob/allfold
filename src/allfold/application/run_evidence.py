"""Ordered, operation-local joins over Provider evidence and lookup facts."""
from collections import defaultdict

from allfold.identifiers import related_identifiers, strong_identifiers


class EvidenceIndex:
    """Find rows by direct keys, expanding outgoing links only from accepted rows."""

    def __init__(self, records):
        self.records = tuple(records)
        self.direct = []
        self._links = [None] * len(self.records)
        self._postings = defaultdict(list)
        for position, record in enumerate(self.records):
            direct = strong_identifiers(record.external_ids)
            self.direct.append(direct)
            for key in direct:
                self._postings[key].append(position)

    def matching(self, keys):
        return sorted({position for key in keys for position in self._postings.get(key, ())})

    def formal(self, roots):
        return tuple(self.records[position] for _, position in self._walk((self,), roots, formal=True))

    def bound(self, roots, prefix=()):
        # The combined input starts with the group's own records on every wave.
        indexes = (EvidenceIndex(prefix), self) if prefix else (self,)
        return tuple(indexes[number].records[position] for number, position in self._walk(indexes, roots))

    def partition(self, roots):
        positions = [position for _, position in self._walk((self,), roots)]
        accepted = set(positions)
        return ([self.records[position] for position in positions],
            [record for position, record in enumerate(self.records) if position not in accepted])

    def _linked_keys(self, position):
        keys = self._links[position]
        if keys is None:
            record = self.records[position]
            keys = related_identifiers(record) if record.related_dois or record.related_ids else self.direct[position]
            self._links[position] = keys
        return keys

    @staticmethod
    def _walk(indexes, roots, *, formal=False):
        frontier = set(roots)
        seen_keys, seen_rows = set(), set()
        while frontier:
            seen_keys.update(frontier)
            next_keys = set()
            # Freeze each wave before expanding it. Position distinguishes equal
            # records and repeated appearances of the very same object.
            for number, index in enumerate(indexes):
                for position in index.matching(frontier):
                    address = (number, position)
                    if address in seen_rows:
                        continue
                    seen_rows.add(address)
                    if formal and index.records[position].publication_type == 'preprint':
                        continue
                    next_keys.update(index.direct[position] if formal else index._linked_keys(position))
                    yield address
            frontier = next_keys - seen_keys


class VerifiedIndex:
    """Retain each original response, including provider, capability and completeness."""

    def __init__(self, facts):
        self._facts = tuple(facts)
        self._postings = defaultdict(list)
        for position, fact in enumerate(self._facts):
            self._postings[fact.request.namespace, fact.request.identifier].append(position)

    def for_records(self, records):
        if not self._facts:
            return ()
        keys = {key for record in records for key in related_identifiers(record)}
        positions = sorted(position for key in keys for position in self._postings.get(key, ()))
        return tuple(self._facts[position] for position in positions)
