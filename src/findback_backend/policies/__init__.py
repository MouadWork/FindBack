"""Authorization policies (architecture sections 5.7 and 7.3).

Every policy is a pure function: it receives the caller (``None`` when signed out)
and the documents the decision depends on, and returns ``Allow`` or ``Deny``. It
never reads the database, the clock or the network. Services re-read the documents
inside a transaction and pass them in (Phase 4).

Together the policies mirror every condition of the original ``firestore.rules``.
Conditions about field shapes and lengths are enforced earlier, by the strict
write contracts (Phase 2).
"""
