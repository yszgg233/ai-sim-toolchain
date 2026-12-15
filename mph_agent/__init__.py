"""mph_agent — AI-assisted COMSOL .mph inspection / audit / probe toolkit.

Stdlib-only core:

* :mod:`mph_agent.mph_archive` — read-only parsing of COMSOL ``.mph``
  archives (ZIP containers holding ``modelinfo.xml`` / ``dmodel.xml``).
* :mod:`mph_agent.audit` — rule-based, evidence-first model audit.
* :mod:`mph_agent.cli` — command line interface
  (``python -m mph_agent`` or ``mph-agent``).

Optional (requires COMSOL + MPh, not needed for anything above):

* :mod:`mph_agent.probe_mph` — live read-only probes via the MPh
  Python API (lazy import; a clear error is raised when MPh/COMSOL
  are unavailable).
"""

__version__ = "0.1.0"

from .mph_archive import (  # noqa: F401
    MphArchive,
    MphArchiveError,
    inspect_model,
    render_markdown,
)

__all__ = [
    "__version__",
    "MphArchive",
    "MphArchiveError",
    "inspect_model",
    "render_markdown",
]