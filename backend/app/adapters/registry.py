from __future__ import annotations

import os

from backend.app.adapters.austin_adapter import AustinAdapter
from backend.app.adapters.memray_adapter import MemrayAdapter
from backend.app.adapters.pyroscope_adapter import PyroscopeAdapter
from backend.app.adapters.pyinstrument_adapter import PyInstrumentAdapter
from backend.app.adapters.pyspy_adapter import PySpyAdapter
from backend.app.adapters.scalene_adapter import ScaleneAdapter
from backend.app.adapters.viztracer_adapter import VizTracerAdapter


def get_adapter(name: str):
    normalized = name.strip().lower().replace("_", "-")
    aliases = {
        "pyspy": "py-spy",
        "py-spy": "py-spy",
        "austin": "austin",
        "austinp": "austin",
        "pyinstrument": "pyinstrument",
        "viztracer": "viztracer",
        "scalene": "scalene",
        "memray": "memray",
        "pyroscope": "pyroscope",
    }
    canonical = aliases.get(normalized)
    if canonical is None:
        raise KeyError(f"unknown profiler adapter: {name}")
    if canonical == "pyroscope":
        if not _pyroscope_configured():
            raise KeyError("unknown profiler adapter: pyroscope")
        return PyroscopeAdapter()
    return {
        "py-spy": PySpyAdapter,
        "austin": AustinAdapter,
        "pyinstrument": PyInstrumentAdapter,
        "viztracer": VizTracerAdapter,
        "scalene": ScaleneAdapter,
        "memray": MemrayAdapter,
    }[canonical]()


def list_adapters() -> list[dict[str, object]]:
    adapters = [
        PySpyAdapter(),
        AustinAdapter(),
        PyInstrumentAdapter(),
        VizTracerAdapter(),
        ScaleneAdapter(),
        MemrayAdapter(),
    ]
    payload = [{"name": adapter.name, "supports_attach": adapter.supports_attach} for adapter in adapters]
    if _pyroscope_configured():
        payload.append(
            {
                "name": PyroscopeAdapter.name,
                "supports_attach": PyroscopeAdapter.supports_attach,
                "supports_ingest": PyroscopeAdapter.supports_ingest,
                "backend_kind": PyroscopeAdapter.backend_kind,
                "optional": PyroscopeAdapter.optional,
                "configured": True,
            }
        )
    return payload


def _pyroscope_configured() -> bool:
    value = os.getenv("PROFBOARD_ENABLE_PYROSCOPE", "")
    return value.strip().lower() in {"1", "true", "yes", "on"}
