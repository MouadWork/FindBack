"""Shared request/response schemas for the FindBack frontend and backend.

Contains Pydantic models and enums only. No business logic, no I/O, and no
imports other than the standard library and pydantic (enforced by
tests/architecture/test_import_boundaries.py).
"""
