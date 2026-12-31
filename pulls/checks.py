"""A source that changes shape usually still answers, only without the values we read. This check stops such an
answer from being saved over good data: the step fails, keeps what is stored and is reported by email."""


def require(records, fields, source):
    """Raises unless every field has a value in at least one of the records."""
    gone = [f for f in fields if not any(r.get(f) for r in records)]
    if gone:
        raise RuntimeError(f"{source}: no {', '.join(gone)} in the answer; kept the stored data")
