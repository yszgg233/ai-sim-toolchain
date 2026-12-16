"""Optional LIVE read-only probes of a COMSOL model via MPh.

Requirements (all optional — the rest of the toolkit never imports this
module eagerly):

* COMSOL Multiphysics installed (proprietary license required), and
* `MPh <https://mph.readthedocs.io>`_ (``pip install MPh``), which needs
  a compatible JRE/JDK bundled or discoverable by COMSOL.

Everything here is *read-only with respect to the .mph file*: the model
is loaded into a COMSOL session, queried, and any temporary evaluation
features created for probing are removed again.  The file on disk is
never modified.  Note that a live session reflects the *runtime* model,
which can differ from the saved XML (unsaved edits, in-memory solver
state).

Generalization note: unlike ad-hoc probe scripts, nothing is hardcoded —
components, physics tags, datasets, meshes and geometry tags are
discovered from the loaded model (including the space dimension used for
geometric selections, with :data:`DEFAULT_GEOM_DIM` as the documented
fallback), and domain/variable/time arguments come from the caller
(or CLI).
"""

from __future__ import annotations

import importlib
import re
from typing import Any, Sequence

__all__ = [
    "MphUnavailableError",
    "load_mph",
    "probe_model",
]

#: Geometric entity level (space dimension) used for ``selection().geom(...)``
#: when the loaded model does not expose its own.  3 = solid mechanics/CFD/
#: heat transfer style 3D domains; a 2D or axisymmetric model discovers 2.
DEFAULT_GEOM_DIM = 3


class MphUnavailableError(RuntimeError):
    """Raised when MPh (or the COMSOL runtime it drives) is not usable."""


def _import_module(name: str):
    """Indirection point so tests can simulate a missing module."""
    return importlib.import_module(name)


def load_mph():
    """Lazily import and return the ``mph`` module.

    Raises :class:`MphUnavailableError` with an actionable message when
    MPh is not installed.
    """
    try:
        return _import_module("mph")
    except ImportError as exc:
        raise MphUnavailableError(
            "MPh is not importable in this Python environment "
            f"({exc}). Install it with `pip install MPh` inside a COMSOL-"
            "configured environment (COMSOL itself requires a proprietary "
            "license). Offline XML inspection (`inspect`/`search`/`audit`) "
            "works without COMSOL."
        ) from exc


def _repair_surrogates(s: str) -> str:
    """Repair JPype/COMSOL text that arrived with lone-surrogate mangling.

    On some Windows setups, Java strings can reach Python as UTF-8 bytes
    decoded one byte at a time with ``surrogateescape`` (mojibake like
    ``\\udcad``).  Re-encoding with ``surrogateescape`` recovers the
    original bytes, which decode cleanly as UTF-8 again.
    """
    try:
        if any("\udc80" <= ch <= "\udcff" for ch in s):
            return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return s


def _txt(value) -> str:
    """``str(value)`` with surrogate-mangling repair (labels, errors, ...)."""
    return _repair_surrogates(str(value))


def _safe(fn, default: Any = None):
    """Call ``fn``; on any exception return ``default`` (probes must not crash)."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — probes record errors verbatim
        return {"error": _repair_surrogates(f"{type(exc).__name__}: {exc}")}


def _java_to_py(obj):
    """Recursively convert Java arrays/strings/numbers to JSON-friendly Python."""
    if obj is None or isinstance(obj, (int, float, str, bool)):
        return _repair_surrogates(str(obj)) if isinstance(obj, str) else obj
    if isinstance(obj, dict):  # _safe error sentinel
        return obj
    try:
        n = len(obj)
    except TypeError:
        return _txt(obj)
    return [_java_to_py(obj[i]) for i in range(n)]


def _scalar(value):
    """Flatten single-value nested results like ``[[8.4e-9]]`` -> ``8.4e-9``."""
    v = value
    while isinstance(v, list) and len(v) == 1:
        v = v[0]
    return v


def _sanitize_tag(tag: str, max_len: int = 64) -> str:
    """Sanitize a COMSOL feature tag into a safe identifier.

    Temporary probe features must use a valid tag; anything else (spaces,
    parentheses, non-ASCII characters, leading digits) makes COMSOL fail
    with an opaque error.  Every character outside ``[0-9A-Za-z_]`` is
    replaced by ``_``, a leading digit is prefixed, and the result is
    capped at ``max_len`` characters.  The *original* name is still
    reported in the result entries (``variable`` field), so nothing is
    lost in the output.
    """
    tag = re.sub(r"[^0-9A-Za-z_]", "_", tag)
    if tag and tag[0].isdigit():
        tag = "f_" + tag
    return tag[:max_len]


def _tag_list(group) -> list[str]:
    """``model.java.<group>().tags()`` style helper -> list[str] or error dict.

    Java API tag lists contain ``java.lang.String`` objects; they are
    stringified so results stay JSON-serializable.
    """
    res = _safe(lambda: [str(t) for t in group.tags()])
    return res if isinstance(res, list) else [res]


def _first_working(calls: list):
    """Return the result of the first callable that does not raise.

    If all raise, returns the last error dict (so the caller can report
    why discovery failed).
    """
    result = {"error": "no candidate"}
    for call in calls:
        result = _safe(call)
        if not isinstance(result, dict) or "error" not in result:
            return result
    return result


def _discover_geom_dim(java, comps: list[str]) -> int:
    """Space dimension (1/2/3) of the loaded model, discovered (not hardcoded).

    Uses the COMSOL Java API ``MeshSequence.getSDim()`` ("gets space
    dimension of mesh") at model level, then per component.  Falls back to
    :data:`DEFAULT_GEOM_DIM` when nothing answers (e.g. no mesh sequence
    available); the probe still works because the fallback is only a
    default, and callers can override via ``probe_model(geom_dim=...)``.
    """
    candidates = [lambda: java.mesh().getSDim()]
    candidates += [
        (lambda c=c: java.component(c).mesh().getSDim()) for c in comps
    ]
    for call in candidates:
        res = _safe(call)
        if isinstance(res, int) and res in (1, 2, 3):
            return res
    return DEFAULT_GEOM_DIM


def _discover_component_tags(model) -> list[str]:
    """Component tags of the loaded model, discovered (not hardcoded).

    Prefers the MPh Python API (``model.components()``); falls back to the
    Java model tree.
    """
    # MPh's model.components() returns *names* (labels); the Java API needs
    # *tags*, so walk the MPh node tree instead and fall back to Java.
    res = _safe(lambda: [c.tag() for c in model / "components"])
    if isinstance(res, list) and res and all(isinstance(t, str) and t for t in res):
        return res
    res = _safe(lambda: [str(t) for t in model.java.node().names()])
    if isinstance(res, list) and res:
        return res
    return []


def probe_model(
    model_path: str,
    *,
    physics_tag: str | None = None,
    component_tag: str | None = None,
    variables: Sequence[str] = (),
    domains: Sequence[int] = (),
    times: Sequence[float] = (),
    mesh_tag: str | None = None,
    dataset_tag: str | None = None,
    geom_tag: str | None = None,
    cores: int | None = None,
    geom_dim: int | None = None,
) -> dict[str, Any]:
    """Live read-only probe of a COMSOL model.

    Parameters mirror the CLI.  ``physics_tag`` restricts feature
    enumeration to one interface; without it, all interfaces of all
    components are enumerated.  ``variables``/``times`` drive integral
    and min/max evaluations (mass-conservation style checks);
    ``domains`` restricts the evaluation selection (default: whatever the
    probe's numerical features get, i.e. all entities of the geometry).
    ``geom_dim`` is the geometric entity level (space dimension) used for
    geometric selections; by default it is discovered from the loaded
    model (see :func:`_discover_geom_dim`) with
    :data:`DEFAULT_GEOM_DIM` as fallback.

    Returns a JSON-serializable dict with per-section results; individual
    failures are recorded as ``{"error": ...}`` entries instead of
    aborting the whole probe.
    """
    mph = load_mph()

    out: dict[str, Any] = {"model": str(model_path), "mph_version": None}
    out["mph_version"] = _safe(lambda: _txt(mph.__version__))

    try:
        client = mph.start(cores=cores) if cores else mph.start()
    except Exception as exc:  # noqa: BLE001
        raise MphUnavailableError(
            _repair_surrogates(
                f"Could not start a COMSOL client via MPh ({type(exc).__name__}: {exc}). "
                "Check that COMSOL is installed and that COMSOL_ROOT / the MPh "
                "server configuration is correct."
            )
        ) from exc

    try:
        # NOTE: MPh's Client exposes ``version`` as an attribute (str).
        out["comsol_version"] = _safe(lambda: _txt(client.version))
        model = client.load(model_path)
    except Exception as exc:  # noqa: BLE001
        _safe(lambda: client.disconnect())
        raise MphUnavailableError(_repair_surrogates(f"Failed to load {model_path}: {exc}")) from exc

    try:
        java = model.java

        # --- components -------------------------------------------------
        comps = _discover_component_tags(model)
        out["components"] = comps
        if component_tag:
            comps = [component_tag]

        # --- physics interfaces & features --------------------------------
        physics: dict[str, Any] = {}
        for comp in comps:
            comp_obj = _safe(lambda c=comp: java.component(c))
            if isinstance(comp_obj, dict):
                physics[comp] = {"error": comp_obj["error"]}
                continue
            tags = _tag_list(comp_obj.physics())
            if isinstance(tags, dict):
                physics[comp] = {"error": tags["error"]}
                continue
            per_phys: dict[str, Any] = {}
            for ptag in tags:
                if physics_tag and ptag != physics_tag:
                    continue
                phys = _safe(lambda t=ptag: comp_obj.physics(t))
                if isinstance(phys, dict):
                    per_phys[ptag] = {"error": phys["error"]}
                    continue
                feat_group = _safe(lambda: phys.feature())
                if isinstance(feat_group, dict):
                    per_phys[ptag] = {"error": feat_group["error"]}
                    continue
                ftags = _tag_list(feat_group)
                feats = []
                if isinstance(ftags, list):
                    for ftag in ftags:
                        feats.append(
                            {
                                "tag": ftag,
                                "type": _safe(lambda t=ftag: _txt(phys.feature(t).getType())),
                                "label": _safe(lambda t=ftag: _txt(phys.feature(t).label())),
                                "selection_entities": _safe(
                                    lambda t=ftag: [
                                        str(e) for e in phys.feature(t).selection().entities()
                                    ]
                                ),
                                "selection_dim": _safe(
                                    lambda t=ftag: phys.feature(t).selection().dimension()
                                ),
                            }
                        )
                per_phys[ptag] = {
                    "label": _safe(lambda: _txt(phys.label())),
                    "features": feats if isinstance(ftags, list) else ftags,
                }
            physics[comp] = per_phys
        out["physics"] = physics

        # --- materials ------------------------------------------------------
        # Try model-level then component-level discovery; both are wrapped.
        # NOTE: entries must be direct callables — a doubly-wrapped factory
        # lambda would be "called" by _safe and return the *inner* lambda
        # object instead of evaluating the component-level candidate.
        mat_group = _first_working(
            [lambda: java.material()]
            + [
                (lambda c=c: java.component(c).material())
                for c in comps
            ]
        )
        mats: dict[str, Any] = {}
        if isinstance(mat_group, dict):
            mats = {"error": mat_group.get("error")}
        else:
            mat_tags = _tag_list(mat_group)
            if isinstance(mat_tags, dict):
                mats = {"error": mat_tags.get("error")}
            else:
                for mtag in mat_tags:
                    mats[mtag] = {
                        "label": _safe(lambda t=mtag: _txt(java.material(t).label())),
                        "selection_entities": _safe(
                            lambda t=mtag: [
                                str(e) for e in java.material(t).selection().entities()
                            ]
                        ),
                    }
        out["materials"] = mats

        # --- mesh -----------------------------------------------------------
        mesh_group = _first_working(
            [lambda: java.mesh()]
            + [
                (lambda c=c: java.component(c).mesh())
                for c in comps
            ]
        )
        mesh_out: dict[str, Any] = {}
        if isinstance(mesh_group, dict):
            mesh_out = {"error": mesh_group.get("error")}
        else:
            mesh_tags = _tag_list(mesh_group)
            if isinstance(mesh_tags, dict):
                mesh_out = {"error": mesh_tags.get("error")}
            else:
                wanted = [mesh_tag] if mesh_tag else mesh_tags
                for mtag in wanted:
                    mesh_out[mtag] = {
                        "stat": _safe(lambda t=mtag: _txt(java.mesh(t).stat())),
                        "num_elements": _safe(lambda t=mtag: java.mesh(t).getNumElem()),
                    }
        out["mesh"] = mesh_out

        # --- datasets / geometry discovery for numeric probes ---------------
        dsets = _first_working([lambda: java.result().dataset()])
        dset_tags = _tag_list(dsets) if not isinstance(dsets, dict) else dsets
        chosen_dataset = dataset_tag or (
            dset_tags[0] if isinstance(dset_tags, list) and dset_tags else None
        )
        out["datasets"] = dset_tags
        out["dataset_used"] = chosen_dataset

        geoms = _first_working(
            [lambda: java.geom()]
            + [(lambda c=c: java.component(c).geom()) for c in comps]
        )
        geom_tags = _tag_list(geoms) if not isinstance(geoms, dict) else geoms
        chosen_geom = geom_tag or (
            geom_tags[0] if isinstance(geom_tags, list) and geom_tags else None
        )
        out["geometry"] = geom_tags

        # --- geometric entity level for selections (discovered) ------------
        use_geom_dim = geom_dim if geom_dim in (1, 2, 3) else _discover_geom_dim(java, comps)
        out["geometry_dim"] = use_geom_dim

        # --- numeric evaluations (volumes / variable integrals) --------------
        evals: list[dict[str, Any]] = []
        if variables and chosen_dataset:
            # Per-item failures are recorded as {"error": ...} (module
            # contract) instead of aborting the whole probe.
            num = _safe(lambda: java.result().numerical())
            if isinstance(num, dict):
                out["evaluations"] = {"error": num.get("error")}
            else:
                sel_domains = [int(d) for d in domains] if domains else None
                for var in variables:
                    for t in ([float(x) for x in times] if times else [None]):
                        for op in ("IntVolume", "MinVolume", "MaxVolume"):
                            # Sanitized tag for COMSOL; the original variable
                            # name is kept in the result entries below.
                            tag = _sanitize_tag(f"agentprobe_{op}_{var}_{t}")
                            setup = _safe(
                                lambda tg=tag, o=op, v=var, tt=t: _create_eval_feature(
                                    num, tg, o, v, chosen_dataset, chosen_geom,
                                    sel_domains, tt, use_geom_dim
                                )
                            )
                            if isinstance(setup, dict):
                                evals.append(
                                    {"error": setup["error"], "feature": tag, "variable": var}
                                )
                                continue
                            # COMSOL 6.x: IntVolume/Min/Max support getReal();
                            # getData() is only supported by Eval/Interp/Global
                            # features, so try getReal() first.
                            value = _safe(lambda f=setup: _java_to_py(f.getReal()))
                            if isinstance(value, dict):
                                value = _safe(lambda f=setup: _java_to_py(f.getData()))
                            if isinstance(value, dict):
                                evals.append(
                                    {"error": value["error"], "feature": tag, "variable": var}
                                )
                            else:
                                evals.append(
                                    {
                                        "feature": tag,
                                        "op": op,
                                        "variable": var,
                                        "t": t,
                                        "value": _scalar(value),
                                    }
                                )
                            _safe(lambda tg=tag: num.remove(tg))  # clean up temp feature
                out["evaluations"] = evals
        elif variables:
            out["evaluations"] = {"error": "no dataset discovered; cannot evaluate"}
        else:
            out["evaluations"] = "skipped (no --variables given)"

        # --- domain volumes (geometry check) ---------------------------------
        out["note"] = (
            "Live session state; may differ from the saved XML. Temporary "
            "numerical features created for probing are removed afterwards."
        )
        return out
    finally:
        _safe(lambda: client.disconnect())


def _create_eval_feature(
    num, tag: str, op: str, expr: str, dataset: str, geom: str | None,
    domains: list[int] | None, t: float | None, geom_dim: int = DEFAULT_GEOM_DIM,
):
    """Create a temporary IntVolume/MinVolume/MaxVolume numerical feature.

    ``geom_dim`` is the geometric entity level (space dimension) for the
    geometry selection — discovered from the model by the caller (see
    :func:`_discover_geom_dim`); it defaults to :data:`DEFAULT_GEOM_DIM`.
    """
    _safe(lambda: num.remove(tag))
    f = num.create(tag, op)
    f.set("expr", expr)
    f.set("data", dataset)
    if geom:
        f.selection().geom(geom, geom_dim)
    if domains:
        try:
            import jpype  # type: ignore

            f.selection().set(jpype.JArray(jpype.JInt)(domains))
        except ImportError:
            f.selection().set(list(domains))
    else:
        # No explicit domains: select ALL entities of the geometry,
        # otherwise the temporary feature integrates over an empty
        # selection (returns 0 / NaN).  Deliberately not wrapped in
        # _safe: a failure here must surface as a recorded eval error.
        f.selection().all()
    if t is not None:
        # Do NOT swallow a failed time-set: reporting a value "at t" that the
        # feature never actually evaluated at would be false evidence.  Raise
        # so the caller records it as a {"error": ..., "feature": tag} entry.
        res = _safe(lambda: f.set("t", str(t)))
        if isinstance(res, dict):
            raise RuntimeError(
                f"failed to set evaluation time t={t}: {res.get('error', 'unknown error')}"
            )
    return f