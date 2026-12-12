"""Firestore repositories (architecture sections 7.2 and 7.3).

Repositories only move documents between Firestore and the domain records. They
make no authorization decisions: services call the policies inside the same
transaction before any write.
"""
