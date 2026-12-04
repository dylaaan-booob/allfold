class EmptyLookup:
    def __init__(self, provider, **kwargs): self.provider=provider
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def lookup_many(self, namespace, ids, **kwargs): return {identity:() for identity in ids}
    def lookup(self,*args): return ()
    def lookup_preprints(self,ids): return {identity:() for identity in ids}
    def resolve_pubmed_dois(self, ids): return {identity:() for identity in ids}
