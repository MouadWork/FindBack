"""The six AI tasks (architecture section 8.3).

Each module states its routing mode, its fixed instructions, what it sends and how
sensitive that is, and how it checks the reply. A task raises ``AIUnavailableError``
when there is no usable answer; the services then apply the documented fallback.

Item secrets, claim answers, user IDs and names are never part of any prompt.
"""
