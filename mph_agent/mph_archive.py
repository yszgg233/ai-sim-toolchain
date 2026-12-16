"""Read-only inspection of COMSOL Multiphysics ``.mph`` archives.

A ``.mph`` file is a ZIP container.  The two most informative text members
are:

* ``modelinfo.xml`` — COMSOL product version, model title, licensed
  products, physics/geometry hints.
* ``dmodel.xml`` — the full model tree serialized as XML: components,
  geometry, materials, mesh, physics interfaces & features, studies and
  solver sequences.

This module parses those members with :mod:`xml.etree.ElementTree` in a
streaming (``iterparse``) fashion so that very large ``dmodel.xml`` files
do not need to be held in memory as a full tree.  Nothing is ever written
back: the archive is opened strictly read-only.

Caveats that shape the design (see ``docs/ai_workflow.md``):

* ``savepoint*.xml`` members hold *built-in variable metadata* for physics
  interfaces; they can mention variables (e.g. surface-concentration or
  adsorption-rate variables) whose corresponding features are **not**
  configured in the model tree.  They are therefore ignored by default.
* An ``<explicit .../>`` selection **without** an ``entities`` attribute /
  entity children usually means "all entities of that dimension"
  (the COMSOL default selection), *not* an empty selection.
* XML state is the state saved to disk; it can differ from a live COMSOL
  session's runtime state.  Use :mod:`mph_agent.probe_mph` for live checks.
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Any

__all__ = [
    "MphArchive",
    "MphArchiveError",
    "inspect_model",
    "render_markdown",
    "search_model",
]

SAVEPOINT_RE = re.compile(r"savepoint", re.IGNORECASE)

#: Elements whose ``<entityFlags>`` child may contain ``DISABLED``.
_FLAGGED_TAGS = {"PhysicsFeature", "StudyFeature", "GeomFeature", "MeshFeature"}

#: Containers that hold *global* model parameters.
_GLOBAL_PARAM_CONTAINERS = {
    "ModelParam",
    "ModelParamGroup",
    "ModelParamGroupCaseList",
    "Parameters",
    "ParameterList",
}

#: Max number of params kept per feature (avoids unbounded output).
_MAX_PARAMS_PER_FEATURE = 60

_VALUE_SEGMENT_RE = re.compile(r"'([^']*)'")


class MphArchiveError(Exception):
    """Raised when a file cannot be read as a COMSOL ``.mph`` archive."""


def is_savepoint_member(name: str) -> bool:
    """True if a ZIP member path looks like a COMSOL savepoint file."""
    return any(SAVEPOINT_RE.search(part) for part in name.split("/"))


def _decode_param_value(raw: str | None) -> str | None:
    """Best-effort decode of COMSOL's ``n|type,'value'`` param encoding.

    COMSOL serializes many parameter values as encoded lists such as
    ``9|1,'1e-10[m^2/s]'|1,'0'``.  When the pattern is recognized the
    quoted segments are joined with ``,``; otherwise the raw string is
    returned unchanged.  The raw value is never lost — callers that need
    it can re-read the XML.
    """
    if raw is None:
        return None
    if re.match(r"^\d+\|", raw):
        quoted = _VALUE_SEGMENT_RE.findall(raw)
        if quoted:
            return ", ".join(quoted)
    return raw


def _flagged(elem: ET.Element) -> bool:
    """True if ``<entityFlags>`` marks this element DISABLED."""
    for child in elem:
        if child.tag == "entityFlags" and child.text and "DISABLED" in child.text:
            return True
    return False


def _collect_params(elem: ET.Element, limit: int = _MAX_PARAMS_PER_FEATURE) -> tuple[list[dict], bool]:
    """Collect direct ``<param>`` / ``<propertyValue>`` children.

    Returns ``(params, truncated)`` where each param is
    ``{"name": ..., "value": decoded, "raw": original}``.
    """
    params: list[dict[str, Any]] = []
    truncated = False
    for child in elem:
        if child.tag == "param":
            name = child.get("param")
            raw = child.get("value")
            if raw is None:
                raw = (child.text or "").strip()
            if name is None:
                continue
        elif child.tag == "propertyValue":
            name = child.get("name")
            raw = child.get("value")
            if raw is None:
                raw = (child.text or "").strip()
        else:
            continue
        if len(params) >= limit:
            truncated = True
            break
        params.append({"name": name, "value": _decode_param_value(raw), "raw": raw})
    return params, truncated


def _selection_info(sel: ET.Element) -> dict[str, Any]:
    """Summarize one ``<selection>`` element.

    ``has_entity_list`` is False when no explicit entity list is present —
    in COMSOL that typically encodes the *default* selection (all entities
    of the given dimension), not "nothing selected".
    """
    info: dict[str, Any] = {
        "name": sel.get("selection"),
        "sel_type": sel.get("selType"),
    }
    explicit = sel.find("explicit")
    if explicit is None:
        info["has_entity_list"] = False
        return info
    info["dim"] = explicit.get("dim")
    info["geom"] = explicit.get("geom")
    count = 0
    ents_attr = explicit.get("entities")
    if ents_attr:
        count += len([x for x in ents_attr.split(",") if x.strip()])
    children = list(explicit)
    count += len(children)
    info["has_entity_list"] = bool(ents_attr) or bool(children)
    if info["has_entity_list"]:
        # Only report a count when an explicit list exists; "no list" means
        # the COMSOL default (all entities of that dimension), not zero.
        info["n_entities"] = count
    if children:
        info["entity_preview"] = [
            f"{c.tag}:{c.get('tag') or (c.text or '').strip()}" for c in children[:10]
        ]
    return info


def _stored_parent_component(elem: ET.Element) -> str | None:
    """Extract the component tag from a ``<storedParent>/modelNode/comp1</...>`` child."""
    sp = elem.find("storedParent")
    if sp is not None and sp.text:
        parts = [p for p in sp.text.strip().split("/") if p]
        if parts:
            return parts[-1]
    return None


def _geom_refs(elem: ET.Element) -> list[str]:
    """Geometry tags referenced by this element's selections (e.g. ``/geom/geom1``)."""
    refs: list[str] = []
    for s in elem.iter("selection"):
        ex = s.find("explicit")
        if ex is not None and ex.get("geom"):
            tag = ex.get("geom").strip("/").split("/")[-1]
            if tag and tag not in refs:
                refs.append(tag)
    return refs


def _feature_info(
    elem: ET.Element,
    *,
    component: str | None,
    parent_context: str | None = None,
) -> dict[str, Any]:
    params, truncated = _collect_params(elem)
    selections = [_selection_info(s) for s in elem.iter("selection")]
    info: dict[str, Any] = {
        "tag": elem.get("tag"),
        "op": elem.get("op"),
        "name": elem.get("name"),
        # stack-based component (if any); refined later via storedParent /
        # geom mapping / single-component fallback in MphArchive.summary
        "component": component or _stored_parent_component(elem),
        "disabled": _flagged(elem),
        "params": params,
        "params_truncated": truncated,
        "selections": selections,
        "geom_refs": _geom_refs(elem),
    }
    if parent_context is not None:
        info["parent"] = parent_context
    return info


class MphArchive:
    """Read-only view of a ``.mph`` ZIP archive.

    Parameters
    ----------
    path:
        Path to the ``.mph`` file.
    include_savepoints:
        Also parse ``savepoint*.xml`` members (they contain built-in
        variable metadata; see module docstring).  Default False.
    """

    def __init__(self, path: str, include_savepoints: bool = False) -> None:
        try:
            self._zf = zipfile.ZipFile(path, "r")
        except FileNotFoundError as exc:
            raise MphArchiveError(f"file not found: {path}") from exc
        except zipfile.BadZipFile as exc:
            raise MphArchiveError(f"not a ZIP archive (cannot read as .mph): {path}") from exc
        self.path = path
        self.include_savepoints = include_savepoints
        self._entries = self._zf.namelist()

    # -- basic listing -------------------------------------------------

    def close(self) -> None:
        self._zf.close()

    def __enter__(self) -> "MphArchive":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def entries(self) -> list[str]:
        """All ZIP member names (including savepoints)."""
        return list(self._entries)

    def member_entries(self) -> list[str]:
        """ZIP members used for parsing (savepoints filtered by default)."""
        if self.include_savepoints:
            return list(self._entries)
        return [e for e in self._entries if not is_savepoint_member(e)]

    def savepoint_members(self) -> list[str]:
        return [e for e in self._entries if is_savepoint_member(e)]

    def _member(self, name: str) -> str | None:
        if name in self._entries:
            return name
        # case-insensitive fallback (archives are usually consistent, be safe)
        low = {e.lower(): e for e in self._entries}
        return low.get(name.lower())

    def read_member(self, name: str) -> bytes:
        actual = self._member(name)
        if actual is None:
            raise MphArchiveError(f"member not present in archive: {name}")
        with self._zf.open(actual) as fh:
            return fh.read()

    # -- modelinfo.xml ---------------------------------------------------

    def modelinfo(self) -> dict[str, Any]:
        """Parse ``modelinfo.xml`` (product version, title, products, ...).

        Personal/author fields and license blobs are deliberately not
        extracted.
        """
        name = self._member("modelinfo.xml")
        out: dict[str, Any] = {"present": name is not None}
        if name is None:
            return out
        try:
            root = ET.fromstring(self.read_member(name))
        except ET.ParseError as exc:
            out["parse_error"] = str(exc)
            return out
        if root.tag != "modelInfo":
            out["parse_error"] = f"unexpected root element <{root.tag}>"
            return out
        out.update(
            {
                "comsol_version": root.get("comsolVersion"),
                "model_type": root.get("modelType"),
                "node_type": root.get("nodeType"),
                "title": root.get("title") or None,
                "window_title": root.get("windowTitle") or None,
                "locale": root.get("locale"),
                "last_computation_time": root.get("lastComputationTime") or None,
            }
        )
        for child in root:
            if child.tag == "historyInfo":
                out["created_in"] = child.get("createdIn")
                out["created_date"] = child.get("createdDate")
                out["last_modified_date"] = child.get("lastModifiedDate")
            elif child.tag == "licenseInfo":
                products = child.get("products") or ""
                out["licensed_products"] = [p for p in products.split("|") if p]
            elif child.tag == "physicsInfo":
                physics = child.get("physics") or ""
                out["physics_hint"] = [p for p in physics.split() if p]
            elif child.tag == "geometryInfo":
                out["geometry"] = [
                    {"tag": g.get("tag"), "dimension": g.get("dimension")}
                    for g in child.iter("geom")
                ]
        return out

    # -- dmodel.xml (streaming) ------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Full model summary as a JSON-serializable dict."""
        result: dict[str, Any] = {
            "source": {
                "path": self.path,
                "n_entries": len(self._entries),
                "savepoints_ignored": [] if self.include_savepoints else self.savepoint_members(),
                "modelinfo_present": self._member("modelinfo.xml") is not None,
                "dmodel_present": self._member("dmodel.xml") is not None,
            },
            "modelinfo": self.modelinfo(),
            "model": {
                "name": None,
                "comsol_version": None,
                "base_system": None,
                "saved_in_version": None,
            },
            "global_parameters": [],
            "physics_interfaces": [],
            "physics_features": [],
            "materials": [],
            "geometry_sequences": [],
            "geometry_features": [],
            "mesh_sequences": [],
            "mesh_features": [],
            "studies": [],
            "study_features": [],
            "solver_sequences": [],
            "solver_features": [],
        }
        if not result["source"]["dmodel_present"]:
            return result

        # Streaming pass over dmodel.xml.  We track a stack of
        # (tag, tag-attribute) pairs to resolve component / physics context,
        # plus a state dict for geom->component mapping and discovered
        # components (used for post-pass component resolution).
        name = self._member("dmodel.xml")
        stack: list[tuple[str, str | None]] = []
        state: dict[str, Any] = {"components": [], "geom_map": {}}
        with self._zf.open(str(name)) as fh:
            events = ET.iterparse(fh, events=("start", "end"))
            try:
                _, root = next(events)
            except StopIteration:
                return result
            root_attrib = dict(root.attrib)
            root.clear()
            for event, elem in events:
                tag = elem.tag
                attrib = elem.attrib
                if event == "start":
                    stack.append((tag, attrib.get("tag")))
                    continue
                # end event
                if stack:
                    stack.pop()
                self._dispatch_dmodel(result, tag, attrib, stack, elem, state)
                # Free memory: elements that are direct children of the root
                # are fully processed at this point, so their whole subtree
                # can be dropped.  Deeper elements must keep their attributes
                # until their own parent reads them, so they are not cleared.
                if not stack:
                    elem.clear()
        result["model"]["name"] = root_attrib.get("name")
        self._resolve_components(result, state)
        result["counts"] = {
            "physics_interfaces": len(result["physics_interfaces"]),
            "physics_features": len(result["physics_features"]),
            "materials": len(result["materials"]),
            "geometry_features": len(result["geometry_features"]),
            "mesh_features": len(result["mesh_features"]),
            "studies": len(result["studies"]),
            "solver_features": len(result["solver_features"]),
        }
        return result

    def _dispatch_dmodel(
        self,
        result: dict[str, Any],
        tag: str,
        attrib: dict[str, str],
        stack: list[tuple[str, str | None]],
        elem: ET.Element,
        state: dict[str, Any],
    ) -> None:
        def component() -> str | None:
            for t, a in reversed(stack):
                if t == "ModelNode" and a:
                    return a
            return None

        def physics_tag() -> str | None:
            for t, a in reversed(stack):
                if t == "Physics" and a:
                    return a
            return None

        if tag == "ModelNode" and attrib.get("tag"):
            if attrib["tag"] not in state["components"]:
                state["components"].append(attrib["tag"])
        elif tag == "Physics":
            iface = {
                "tag": attrib.get("tag"),
                "op": attrib.get("op"),
                "name": attrib.get("name"),
                "component": component() or _stored_parent_component(elem),
                "geom_refs": _geom_refs(elem),
            }
            result["physics_interfaces"].append(iface)
        elif tag == "PhysicsFeature":
            info = _feature_info(elem, component=component(), parent_context=physics_tag())
            result["physics_features"].append(info)
        elif tag == "Material":
            info = _feature_info(elem, component=component())
            result["materials"].append(info)
        elif tag == "GeomSequence":
            comp = component() or _stored_parent_component(elem)
            result["geometry_sequences"].append(
                {"tag": attrib.get("tag"), "name": attrib.get("name"), "component": comp}
            )
            if attrib.get("tag") and comp:
                state["geom_map"][attrib["tag"]] = comp
        elif tag == "GeomFeature":
            result["geometry_features"].append(
                _feature_info(elem, component=component())
            )
        elif tag == "MeshSequence":
            result["mesh_sequences"].append(
                {"tag": attrib.get("tag"), "name": attrib.get("name")}
            )
        elif tag == "MeshFeature":
            result["mesh_features"].append(
                _feature_info(elem, component=component())
            )
        elif tag == "Study":
            result["studies"].append(
                {"tag": attrib.get("tag"), "name": attrib.get("name")}
            )
        elif tag == "StudyFeature":
            params, _ = _collect_params(elem, limit=12)
            result.setdefault("study_features", []).append(
                {
                    "study": next((a for t, a in reversed(stack) if t == "Study"), None),
                    "tag": attrib.get("tag"),
                    "op": attrib.get("op"),
                    "name": attrib.get("name"),
                    "disabled": _flagged(elem),
                    "params": params,
                }
            )
        elif tag == "SolverSequence":
            result["solver_sequences"].append(
                {"tag": attrib.get("tag"), "name": attrib.get("name")}
            )
        elif tag == "SolverFeature":
            result["solver_features"].append(
                {
                    "tag": attrib.get("tag"),
                    "op": attrib.get("op"),
                    "name": attrib.get("name"),
                }
            )
        elif tag == "param" and attrib.get("param"):
            # Global parameters live inside ModelParam*/Parameters containers.
            if any(t in _GLOBAL_PARAM_CONTAINERS for t, _ in stack):
                raw = attrib.get("value")
                result["global_parameters"].append(
                    {
                        "name": attrib.get("param"),
                        "value": _decode_param_value(raw),
                        "raw": raw,
                        "unit": attrib.get("unit"),
                    }
                )

    @staticmethod
    def _resolve_components(result: dict[str, Any], state: dict[str, Any]) -> None:
        """Fill in missing component attribution.

        Resolution order for entries without a component yet:
        1. geometry referenced by their selections -> GeomSequence storedParent
           map (real COMSOL files often place ``PhysicsList`` etc. outside the
           ``ModelNode`` elements and link via ``/geom/<tag>``);
        2. single-component fallback: if the archive declares exactly one
           component, attribute everything to it.
        Otherwise the component stays ``None`` (reported, never guessed).
        """
        comps = sorted(set(state["components"]))
        geom_map = state["geom_map"]
        sections = (
            "physics_interfaces",
            "physics_features",
            "materials",
            "geometry_features",
            "mesh_features",
        )
        for key in sections:
            for entry in result.get(key) or []:
                if entry.get("component"):
                    continue
                resolved = None
                for g in entry.get("geom_refs") or []:
                    if g in geom_map:
                        resolved = geom_map[g]
                        break
                if resolved is None and len(comps) == 1:
                    resolved = comps[0]
                entry["component"] = resolved

    # text-bearing simple elements (comsolVersion / baseSystem / savedInVersion)
    # are harvested in a tiny second pass that only reads those members'
    # top-level scalar children, avoiding a full parse: the three scalars sit
    # in the document preamble (before ModelParam/ModelNode), so parsing stops
    # as soon as all three are found and completed elements are dropped from
    # the root as they are processed, keeping memory flat.
    def _simple_scalars(self) -> dict[str, str]:
        out: dict[str, str] = {}
        targets = ("comsolVersion", "baseSystem", "savedInVersion")
        name = self._member("dmodel.xml")
        if name is None:
            return out
        with self._zf.open(name) as fh:
            root = None
            for event, elem in ET.iterparse(fh, events=("start", "end")):
                if event == "start":
                    if root is None:
                        root = elem
                    continue
                if elem.tag in targets and elem.tag not in out:
                    out[elem.tag] = (elem.text or "").strip()
                    if len(out) == len(targets):
                        break  # preamble fully harvested; nothing else needed
                # free completed elements as we go (direct children of the
                # root only; deeper ones are dropped with their parent)
                if root is not None and elem is not root:
                    try:
                        root.remove(elem)
                    except ValueError:
                        pass
        return out


def search_model(
    path: str,
    pattern: str,
    *,
    ignorecase: bool = False,
    include_savepoints: bool = False,
    max_hits: int = 200,
    context_chars: int = 200,
) -> dict[str, Any]:
    """Regex-search the text members of a ``.mph`` archive.

    Savepoints are skipped unless ``include_savepoints`` is set (they can
    mention built-in variables for features that are not configured —
    see module docstring).  Binary members are sniffed and skipped.
    """
    try:
        rx = re.compile(pattern, re.IGNORECASE if ignorecase else 0)
    except re.error as exc:
        raise MphArchiveError(f"invalid regex: {exc}") from exc
    hits: list[dict[str, Any]] = []
    truncated = False
    scanned: list[str] = []
    with MphArchive(path, include_savepoints=include_savepoints) as archive:
        for entry in archive.member_entries():
            if entry.endswith("/"):
                continue
            try:
                with archive._zf.open(entry) as fh:
                    head = fh.read(4096)
                    if b"\x00" in head:
                        continue  # binary member
                    fh.seek(0)
                    text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace")
                    scanned.append(entry)
                    for lineno, line in enumerate(text, 1):
                        for m in rx.finditer(line):
                            hits.append(
                                {
                                    "entry": entry,
                                    "line": lineno,
                                    "match": m.group(0),
                                    "text": line.strip()[:context_chars],
                                }
                            )
                            # only truncate when there is genuinely one more
                            # match than --max-hits allows (collect max_hits+1)
                            if len(hits) > max_hits:
                                truncated = True
                                del hits[max_hits:]
                                return {
                                    "pattern": pattern,
                                    "hits": hits,
                                    "n_hits": len(hits),
                                    "truncated": truncated,
                                    "scanned_entries": scanned,
                                    "savepoints_ignored": []
                                    if include_savepoints
                                    else archive.savepoint_members(),
                                }
            except zipfile.BadZipFile:
                continue
    return {
        "pattern": pattern,
        "hits": hits,
        "n_hits": len(hits),
        "truncated": truncated,
        "scanned_entries": scanned,
        "savepoints_ignored": [] if include_savepoints else archive.savepoint_members(),
    }


def inspect_model(path: str, *, include_savepoints: bool = False) -> dict[str, Any]:
    """Convenience: open the archive and return :meth:`MphArchive.summary`."""
    with MphArchive(path, include_savepoints=include_savepoints) as archive:
        summary = archive.summary()
        scalars = archive._simple_scalars()
    if scalars.get("comsolVersion"):
        summary["model"]["comsol_version"] = scalars["comsolVersion"]
    if scalars.get("baseSystem"):
        summary["model"]["base_system"] = scalars["baseSystem"]
    if scalars.get("savedInVersion"):
        summary["model"]["saved_in_version"] = scalars["savedInVersion"]
    return summary


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _md_escape(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ")


def _params_cell(params: list[dict[str, Any]], limit: int = 6) -> str:
    if not params:
        return ""
    parts = [f"{_md_escape(p.get('name'))}={_md_escape(p.get('value'))}" for p in params[:limit]]
    if len(params) > limit:
        parts.append(f"…(+{len(params) - limit})")
    return "; ".join(parts)


def _selections_cell(selections: list[dict[str, Any]]) -> str:
    if not selections:
        return ""
    parts = []
    for s in selections[:3]:
        if s.get("has_entity_list"):
            parts.append(f"{_md_escape(s.get('name'))}: n={s.get('n_entities')}")
        else:
            parts.append(f"{_md_escape(s.get('name'))}: default/all (no explicit list)")
    return "; ".join(parts)


def render_markdown(summary: dict[str, Any]) -> str:
    """Render an :func:`inspect_model` summary as a Markdown report."""
    lines: list[str] = []
    src = summary.get("source", {})
    lines.append("# COMSOL .mph inspection report")
    lines.append("")
    lines.append(f"- File: `{_md_escape(src.get('path'))}`")
    lines.append(f"- ZIP entries: {src.get('n_entries')}")
    ignored = src.get("savepoints_ignored") or []
    if ignored:
        lines.append(f"- Savepoints ignored: {', '.join('`' + _md_escape(e) + '`' for e in ignored)}")
    lines.append("")

    mi = summary.get("modelinfo", {})
    lines.append("## modelinfo.xml")
    lines.append("")
    if not mi.get("present"):
        lines.append("_modelinfo.xml not present in archive._")
    else:
        lines.append(f"- COMSOL version: {mi.get('comsol_version')}")
        lines.append(f"- Created in: {mi.get('created_in')}")
        if mi.get("physics_hint"):
            lines.append(f"- Physics hint: {', '.join(mi['physics_hint'])}")
        if mi.get("licensed_products"):
            lines.append(f"- Licensed products: {', '.join(mi['licensed_products'])}")
        geom = mi.get("geometry") or []
        for g in geom:
            lines.append(f"- Geometry: {g.get('tag')} (dim {g.get('dimension')})")
    lines.append("")

    model = summary.get("model", {})
    lines.append("## Model")
    lines.append("")
    lines.append(f"- Name: {_md_escape(model.get('name'))}")
    if model.get("comsol_version"):
        lines.append(f"- comsolVersion (dmodel): {model['comsol_version']}")
    if model.get("base_system"):
        lines.append(f"- Base unit system: {model['base_system']}")
    lines.append("")

    gparams = summary.get("global_parameters") or []
    lines.append("## Global parameters")
    lines.append("")
    if not gparams:
        lines.append("_No global parameter table found._")
    else:
        lines.append("| Name | Value |")
        lines.append("| --- | --- |")
        for p in gparams[:100]:
            lines.append(f"| {_md_escape(p.get('name'))} | {_md_escape(p.get('value'))} |")
        if len(gparams) > 100:
            lines.append(f"| … | (+{len(gparams) - 100} more) |")
    lines.append("")

    interfaces = summary.get("physics_interfaces") or []
    lines.append("## Physics interfaces")
    lines.append("")
    if not interfaces:
        lines.append("_None found._")
    else:
        lines.append("| Component | Tag | Op | Name |")
        lines.append("| --- | --- | --- | --- |")
        for it in interfaces:
            lines.append(
                f"| {_md_escape(it.get('component'))} | {_md_escape(it.get('tag'))} "
                f"| {_md_escape(it.get('op'))} | {_md_escape(it.get('name'))} |"
            )
    lines.append("")

    feats = summary.get("physics_features") or []
    lines.append("## Physics features")
    lines.append("")
    if not feats:
        lines.append("_None found._")
    else:
        lines.append("| Physics | Tag | Op | Name | State | Selections | Params |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for f in feats:
            state = "DISABLED" if f.get("disabled") else "enabled"
            lines.append(
                f"| {_md_escape(f.get('parent'))} | {_md_escape(f.get('tag'))} "
                f"| {_md_escape(f.get('op'))} | {_md_escape(f.get('name'))} | {state} "
                f"| {_selections_cell(f.get('selections') or [])} | {_params_cell(f.get('params') or [])} |"
            )
    lines.append("")

    mats = summary.get("materials") or []
    lines.append("## Materials")
    lines.append("")
    if not mats:
        lines.append("_None found._")
    else:
        lines.append("| Tag | Op | Name | Selections |")
        lines.append("| --- | --- | --- | --- |")
        for m in mats:
            lines.append(
                f"| {_md_escape(m.get('tag'))} | {_md_escape(m.get('op'))} "
                f"| {_md_escape(m.get('name'))} | {_selections_cell(m.get('selections') or [])} |"
            )
    lines.append("")

    for title, seq_key, feat_key in (
        ("Geometry", "geometry_sequences", "geometry_features"),
        ("Mesh", "mesh_sequences", "mesh_features"),
        ("Studies", None, None),
        ("Solvers", "solver_sequences", "solver_features"),
    ):
        if title == "Studies":
            studies = summary.get("studies") or []
            study_feats = summary.get("study_features") or []
            lines.append("## Studies & study steps")
            lines.append("")
            if not studies and not study_feats:
                lines.append("_None found._")
            else:
                if studies:
                    lines.append("| Study | Name |")
                    lines.append("| --- | --- |")
                    for s in studies:
                        lines.append(f"| {_md_escape(s.get('tag'))} | {_md_escape(s.get('name'))} |")
                    lines.append("")
                if study_feats:
                    lines.append("| Study | Tag | Op | Name | State | Params |")
                    lines.append("| --- | --- | --- | --- | --- | --- |")
                    for sf in study_feats:
                        state = "DISABLED" if sf.get("disabled") else "enabled"
                        lines.append(
                            f"| {_md_escape(sf.get('study'))} | {_md_escape(sf.get('tag'))} "
                            f"| {_md_escape(sf.get('op'))} | {_md_escape(sf.get('name'))} "
                            f"| {state} | {_params_cell(sf.get('params') or [], 4)} |"
                        )
            lines.append("")
            continue
        seqs = summary.get(seq_key) or []
        items = summary.get(feat_key) or []
        lines.append(f"## {title}")
        lines.append("")
        if seqs:
            lines.append(
                "Sequences: "
                + ", ".join(f"`{_md_escape(s.get('tag'))}`" for s in seqs)
            )
            lines.append("")
        if not items:
            lines.append("_No features found._")
        else:
            lines.append("| Tag | Op | Name | State | Params |")
            lines.append("| --- | --- | --- | --- | --- |")
            for f in items:
                state = "DISABLED" if f.get("disabled") else ""
                lines.append(
                    f"| {_md_escape(f.get('tag'))} | {_md_escape(f.get('op'))} "
                    f"| {_md_escape(f.get('name'))} | {state} | {_params_cell(f.get('params') or [], 4)} |"
                )
        lines.append("")

    counts = summary.get("counts") or {}
    if counts:
        lines.append("## Counts")
        lines.append("")
        for k, v in counts.items():
            lines.append(f"- {k}: {v}")
        lines.append("")
    return "\n".join(lines)