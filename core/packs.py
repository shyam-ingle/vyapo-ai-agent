"""Industry packs load by ID. The core never imports a pack by name."""
import importlib


def load_pack(pack_id: str):
    if not pack_id.isidentifier():
        raise ValueError(f"Invalid pack id: {pack_id!r}")
    try:
        return importlib.import_module(f"packs.{pack_id}")
    except ModuleNotFoundError as exc:
        raise ValueError(f"Unknown pack: {pack_id!r}") from exc
