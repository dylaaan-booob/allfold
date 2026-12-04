"""Failure-isolated observations at coordinator boundaries, never workflow authority."""
import sys


def observe(store, method, *args, **kwargs):
    if store is None:
        return None
    try:
        return getattr(store, method)(*args, **kwargs)
    except Exception:
        print('Allfold diagnostics: coordinator observation unavailable.', file=sys.stderr)
        return None
