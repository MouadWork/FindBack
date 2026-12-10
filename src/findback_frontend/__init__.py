"""FindBack Streamlit frontend.

Talks to the backend over HTTP only. It may import only the standard library,
``streamlit``, ``httpx`` and ``findback_contracts`` (enforced by
tests/architecture/test_import_boundaries.py). Pages arrive in Phase 10.
"""
