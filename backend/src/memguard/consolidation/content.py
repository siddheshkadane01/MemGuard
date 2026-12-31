"""Text construction for consolidated memories."""

from collections.abc import Sequence


def consolidated_content(contents: Sequence[str]) -> str:
    """Preserve source text in order, subject to the memory size limit."""
    content = "\n".join(f"- {value}" for value in contents)
    return content if len(content) <= 8000 else content[:7997] + "..."
