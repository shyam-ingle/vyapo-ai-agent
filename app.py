"""Local start: python3 app.py

Switches to the project's .venv by itself, so there is nothing to activate.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"

if __name__ == "__main__":
    python = VENV / "bin" / "python"
    if python.exists() and Path(sys.prefix).resolve() != VENV:
        os.execv(python, [str(python), str(ROOT / "app.py")])
    os.chdir(ROOT)
    import uvicorn

    uvicorn.run("core.main:app", port=int(os.getenv("PORT", 8000)), reload=True)
