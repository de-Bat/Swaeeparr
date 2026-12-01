"""Duplicate-copy selection. Stub: Task 7 replaces this with the full keep ordering."""


def suggest_keep(copies):
    """Copy to keep: first tracked copy, else the first copy."""
    return next((c for c in copies if c.tracked), copies[0] if copies else None)
