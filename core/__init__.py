import os

__version__ = "0.1.0"


def code_version() -> str:
    """Version recorded on every trace. A deploy can set GIT_SHA."""
    sha = os.getenv("GIT_SHA", "")
    return f"{__version__}+{sha[:8]}" if sha else __version__
