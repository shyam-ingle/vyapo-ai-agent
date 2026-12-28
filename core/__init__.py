import os

__version__ = "0.1.0"


def commit() -> str | None:
    """The deployed commit, shortened. Render sets RENDER_GIT_COMMIT; another host can set GIT_SHA."""
    sha = os.getenv("GIT_SHA") or os.getenv("RENDER_GIT_COMMIT")
    return sha[:8] if sha else None


def code_version() -> str:
    """Version recorded on every trace."""
    sha = commit()
    return f"{__version__}+{sha}" if sha else __version__
