"""Errors the worker is allowed to retry, and errors it must not."""


class TransientError(Exception):
    """A blip worth retrying: database unavailable, or the LLM rate limit."""


class OutputError(Exception):
    """The model returned something that still failed validation after retries."""


class ResumeError(Exception):
    """Resume was called for a ticket that is not waiting on a person."""
