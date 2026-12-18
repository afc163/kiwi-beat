"""Request and trusted-output contract for retrieved particle effects."""

from __future__ import annotations

import copy
import json
import math
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ..prompts.particle_text import (
    PARTICLE_INSTRUCTIONS_HEAD,
    PARTICLE_LIMITS_TEMPLATE,
    UNSUPPORTED_PARTICLE_TIMING_PATTERNS,
)
from .errors import ValidationError, model_feedback_text, particle_contract_error


MOTION_PROFILE_FIELDS = (
    "behavior_summary",
    "entry_side",
    "motion_direction",
    "motion_scope",
    "emission_pattern",
)
MODEL_LAYER_KEYS = {
    "id",
    "name",
    "type",
    "width",
    "height",
    "description",
    "position",
    "particle",
}
MODEL_PARTICLE_KEYS = {"shape", "options", "emission"}
MODEL_OPTIONS_KEYS = {"maxCount", "startLifetime"}
MODEL_BURST_KEYS = {"time", "count", "cycles", "interval"}
BURST_SCHEDULE_KEYS = ("time", "interval", "cycles")
SUPPORTED_EXPRESSION_TAGS = {0, 4}
# Legal GE NumberExpression curve types (ValueType LINE / CURVE / BEZIER_CURVE)
# that the V1 contract cannot rescale; a source using one is rejected with its
# own error code instead of a generic invalid request.
UNSUPPORTED_CURVE_EXPRESSION_TAGS = {5: "LINE", 6: "CURVE", 21: "BEZIER_CURVE"}
MAX_MODEL_VIEW_BYTES_PER_EFFECT = 32 * 1024
MAX_MODEL_VIEW_BYTES_TOTAL = 128 * 1024
MAX_PARTICLE_EFFECTS = 8
MAX_PARTICLE_LAYERS = 32
MAX_PARTICLE_COUNT = 5000
MAX_BURST_CYCLES = 20
# Memory guard on expanded burst events of one system (tiny intervals, cycles=0).
MAX_BURST_EVENTS = 100_000
# Capacity estimate returned when the true value is too large to compute
# safely (overflowing products, burst expansion over budget in a source burst).
CAPACITY_SATURATION = 10**9
# Hard runtime ceiling on maxCount. The bundled GE player builds particle
# index data with a Uint16Array of ``index * 4 + k``
# (its particle mesh index buffer), so a slot index
# >= 16384 wraps past 65535 and corrupts the geometry.
MAX_RUNTIME_PARTICLES = 16384
MIN_EDIT_FACTOR = 1 / 8
MAX_EDIT_FACTOR = 8
# Strict-mode diagnostics of a numeric model edit outside its allowed interval.
# Only these may be clamped by the lenient last-resort pass; zero locks,
# structure and identity errors never are.
CLAMPABLE_DIAGNOSTIC_CODES = frozenset({
    "particle_edit_factor",
    "particle_edit_budget",
    "particle_size_range",
    "particle_position_range",
    "particle_burst_duration",
})
# Relative aspect-ratio drift tolerated before width/height are rescaled uniformly.
ASPECT_RATIO_TOLERANCE = 0.01


# The prompt text lives in ``prompts/particle_text.py``; the limits the
# model reads are formatted from the validation constants above.
PARTICLE_SYSTEM_INSTRUCTIONS = PARTICLE_INSTRUCTIONS_HEAD + PARTICLE_LIMITS_TEMPLATE.format(
    MIN_EDIT_FACTOR=MIN_EDIT_FACTOR,
    MAX_EDIT_FACTOR=MAX_EDIT_FACTOR,
    MAX_PARTICLE_COUNT=MAX_PARTICLE_COUNT,
    MAX_BURST_CYCLES=MAX_BURST_CYCLES,
    MAX_BURST_EVENTS=MAX_BURST_EVENTS,
)


def unsupported_particle_intents(text: Any) -> List[Dict[str, str]]:
    """Return group-timing requests the particle contract cannot honour."""
    if not isinstance(text, str) or not text.strip():
        return []
    found: List[Dict[str, str]] = []
    seen = set()
    for code, pattern in UNSUPPORTED_PARTICLE_TIMING_PATTERNS:
        for match in re.finditer(pattern, text):
            snippet = match.group(0)
            if snippet in seen:
                continue
            seen.add(snippet)
            found.append({"code": code, "text": snippet})
    return found


class ParticleSourceUnsupportedError(ValueError):
    """A request particle source uses a legal GE value type V1 does not support."""


# Errors: English messages; the model's diagnostic (Chinese, sent back on a
# retry) is ``model_feedback``. Every ``ValidationError`` raised here declares
# ``particle_contract`` (error code PARTICLE_CONTRACT_VIOLATION when True).
# The shared field checks below raise ``ValueError`` (a request error before
# generation); on the model-output path ``_wrapped`` turns one into a
# ``ValidationError`` that keeps its ``model_feedback``.

def _value_error(message: str, feedback: str, cls: type = ValueError) -> ValueError:
    error = cls(message)
    error.model_feedback = feedback
    return error


def _invalid(message: str, feedback: str, *, contract: bool) -> ValidationError:
    error = ValidationError(message, model_feedback=feedback)
    error.particle_contract = contract
    return error


def _wrapped(exc: BaseException, *, contract: bool) -> ValidationError:
    return _invalid(str(exc), model_feedback_text(exc), contract=contract)


def _particle_validation_error(message: str, feedback: str, **diagnostic: Any) -> ValidationError:
    error = _invalid(message, feedback, contract=True)
    error.particle_diagnostic = diagnostic
    return error


_NOT_AT_ROOT = "Particle Layer must be a top-level DSL layer (V1 contract)"
_NOT_AT_ROOT_FEEDBACK = "Particle Layer 首版必须位于 DSL 顶层"


def is_clampable_particle_error(exc: BaseException | None) -> bool:
    """True when *exc* is a strict numeric edit error the lenient pass may clamp."""
    diagnostic = getattr(exc, "particle_diagnostic", None) or {}
    return isinstance(exc, ValidationError) and diagnostic.get("code") in CLAMPABLE_DIAGNOSTIC_CODES


def normalize_particle_effects(raw: Any) -> List[Dict[str, Any]]:
    """Validate and copy the public ``particle_effects`` request value.

    Raises ``ValueError`` (English message) that declares ``particle_contract``:
    True for a duplicated or excess Particle Layer, False otherwise, so a
    caller that wraps it in a ``ValidationError`` keeps its error code.
    """
    try:
        return _normalize_particle_effects(raw)
    except ValueError as exc:
        if getattr(exc, "particle_contract", None) is None:
            exc.particle_contract = False
        raise


def _contract_value_error(message: str) -> ValueError:
    error = ValueError(message)
    error.particle_contract = True
    return error


def _normalize_particle_effects(raw: Any) -> List[Dict[str, Any]]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError("particle_effects must be an array")
    if len(raw) > MAX_PARTICLE_EFFECTS:
        raise ValueError(f"particle_effects supports at most {MAX_PARTICLE_EFFECTS} effects")

    effects: List[Dict[str, Any]] = []
    seen_layer_ids: set[str] = set()
    for effect_index, value in enumerate(raw):
        field = f"particle_effects[{effect_index}]"
        if not isinstance(value, Mapping):
            raise ValueError(f"{field} must be an object")
        unknown = set(value) - {"motion_profile", "particle_layers"}
        missing = {"motion_profile", "particle_layers"} - set(value)
        if missing or unknown:
            raise ValueError(
                f"{field} does not match the contract; missing={sorted(missing)}, unknown={sorted(unknown)}"
            )

        profile = _normalize_motion_profile(value.get("motion_profile"), field=field)
        raw_layers = value.get("particle_layers")
        if not isinstance(raw_layers, list) or not raw_layers:
            raise ValueError(f"{field}.particle_layers must be a non-empty array")
        layers = [
            _normalize_model_layer(layer, field=f"{field}.particle_layers[{index}]")
            for index, layer in enumerate(raw_layers)
        ]
        for layer in layers:
            layer_id = layer["id"]
            if layer_id in seen_layer_ids:
                raise _contract_value_error(f"Particle Layer id used more than once: {layer_id}")
            seen_layer_ids.add(layer_id)

        normalized = {
            "motion_profile": profile,
            "particle_layers": layers,
        }
        size = len(
            json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if size > MAX_MODEL_VIEW_BYTES_PER_EFFECT:
            raise ValueError(
                f"{field} model-safe view is too large: {size} bytes, "
                f"limit {MAX_MODEL_VIEW_BYTES_PER_EFFECT} bytes"
            )
        effects.append(normalized)
    layer_count = sum(len(effect["particle_layers"]) for effect in effects)
    if layer_count > MAX_PARTICLE_LAYERS:
        raise _contract_value_error(f"Particle Layer count is limited to {MAX_PARTICLE_LAYERS}")
    total_size = len(
        json.dumps(effects, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    if total_size > MAX_MODEL_VIEW_BYTES_TOTAL:
        raise ValueError(
            f"particle_effects model-safe view totals {total_size} bytes, "
            f"over the limit of {MAX_MODEL_VIEW_BYTES_TOTAL} bytes"
        )
    return effects


def particle_prompt_payload(effects: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Return the resource-free payload that may be shown to the LLM."""
    return copy.deepcopy([dict(effect) for effect in effects])


def validate_and_restore_particle_dsl(
    model_dsl: Mapping[str, Any],
    *,
    particle_effects: Sequence[Mapping[str, Any]],
    canvas_size: Sequence[float],
    lenient: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Rebuild particle roots from the trusted request and writable model fields.

    Read-only values are restored from the request. Raw GE data is deliberately
    absent: the caller retains the Fragment and later joins it by stable layer id.

    ``lenient`` is the pipeline's last resort once retries are exhausted: a
    numeric edit outside its allowed interval is clamped to the nearest bound
    (a burst whose edited timing no longer fits is restored to the source
    burst) and recorded as a ``particle_edit_clamped`` audit warning. Zero
    locks, structure and identity errors still raise (a rejected burst
    schedule edit has its rounds clamped or the source schedule restored).
    """
    if not isinstance(model_dsl, Mapping):
        raise _invalid("the model's DSL must be an object", "模型输出 DSL 必须是对象", contract=False)
    meta = model_dsl.get("meta")
    roots = model_dsl.get("layers")
    if not isinstance(meta, Mapping) or not isinstance(roots, list):
        raise _invalid("the model's DSL must contain a meta object and a layers array",
                       "模型输出 DSL 必须包含 meta 对象和 layers 数组", contract=False)

    expected_width, expected_height = _canvas(canvas_size)
    if not _same_number(meta.get("width"), expected_width) or not _same_number(
        meta.get("height"), expected_height
    ):
        raise _invalid("meta.width/height of the particle DSL must equal the request canvas",
                       "粒子 DSL 的 meta.width/height 必须与请求画布一致", contract=False)
    try:
        duration = _positive_number(meta.get("duration"), field="meta.duration")
    except ValueError as exc:
        raise _wrapped(exc, contract=False) from exc

    expected_layers = [
        copy.deepcopy(layer)
        for effect in particle_effects
        for layer in effect["particle_layers"]
    ]
    expected_by_id = {layer["id"]: layer for layer in expected_layers}
    model_particles: Dict[str, Mapping[str, Any]] = {}
    all_ids: List[str] = []

    def visit(layer: Mapping[str, Any], *, at_root: bool) -> None:
        layer_id = str(layer.get("id") or "")
        if not layer_id:
            raise _invalid("every DSL layer needs a non-empty id", "每个 DSL Layer 都必须包含非空 id",
                           contract=False)
        all_ids.append(layer_id)
        if layer.get("type") == "particle":
            if not at_root:
                raise particle_contract_error(_NOT_AT_ROOT, model_feedback=_NOT_AT_ROOT_FEEDBACK)
            if layer_id in model_particles:
                raise particle_contract_error(f"Particle Layer id is duplicated: {layer_id}",
                                              model_feedback=f"Particle Layer id 重复: {layer_id}")
            model_particles[layer_id] = layer
            return
        children = layer.get("children") or []
        if not isinstance(children, list):
            raise _invalid(f"{layer_id}.children must be an array", f"{layer_id}.children 必须是数组",
                           contract=False)
        for child in children:
            if not isinstance(child, Mapping):
                raise _invalid(f"{layer_id}.children holds a non-object", f"{layer_id}.children 包含非对象",
                               contract=False)
            visit(child, at_root=False)

    for root in roots:
        if not isinstance(root, Mapping):
            raise _invalid("the top-level DSL layers may only hold objects", "DSL 顶层 layers 只能包含对象",
                           contract=False)
        visit(root, at_root=True)
    if len(all_ids) != len(set(all_ids)):
        raise _invalid("DSL layer ids must be unique", "DSL Layer id 必须全局唯一", contract=False)
    identity_restored = []
    if set(model_particles) != set(expected_by_id):
        repair = _single_particle_identity_repair(expected_layers, model_particles, roots, all_ids)
        if repair is not None:
            old_id, new_id = repair
            # Work on a copy: failed validation must not mutate the raw model output.
            roots = copy.deepcopy(roots)
            particle = next(root for root in roots if root.get("type") == "particle")
            particle["id"] = new_id
            model_particles = {new_id: particle}
            identity_restored.append({"layer_id": new_id, "path": "id", "from": old_id,
                                      "to": new_id, "reason": "single_particle_read_only_match"})
        elif len(expected_layers) != 1 or len(model_particles) != 1:
            renames = _multi_particle_identity_repair(expected_layers, model_particles, roots, all_ids)
            if renames is not None:
                # Same rule as the single path: never mutate the raw model output.
                roots = copy.deepcopy(roots)
                new_ids = dict(renames)
                model_particles = {}
                for root in roots:
                    if root.get("type") != "particle":
                        continue
                    layer_id = str(root.get("id") or "")
                    if layer_id in new_ids:
                        root["id"] = layer_id = new_ids[layer_id]
                    model_particles[layer_id] = root
                for old_id, new_id in renames:
                    identity_restored.append({"layer_id": new_id, "path": "id", "from": old_id,
                                              "to": new_id, "reason": "name_match"})
    if set(model_particles) != set(expected_by_id):
        missing = sorted(set(expected_by_id) - set(model_particles))
        extra = sorted(set(model_particles) - set(expected_by_id))
        raise _particle_validation_error(
            f"Particle Layer set must equal the request exactly; missing={missing}, extra={extra}",
            f"Particle Layer 集合必须与请求完全一致; missing={missing}, extra={extra}",
            code="particle_identity_mismatch", expected_ids=sorted(expected_by_id),
            actual_ids=sorted(model_particles), missing=missing, extra=extra,
        )

    trusted_by_id: Dict[str, Dict[str, Any]] = {}
    changes: List[Dict[str, Any]] = []
    restored: List[Dict[str, Any]] = identity_restored
    infinite_bursts: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    for layer_id, source in expected_by_id.items():
        candidate = model_particles[layer_id]
        try:
            trusted, layer_changes, layer_restored, layer_warnings = _trusted_layer(
                source,
                candidate,
                canvas=(expected_width, expected_height),
                duration=duration,
                lenient=lenient,
            )
        except ValidationError as exc:
            diagnostic = getattr(exc, "particle_diagnostic", {})
            exc.particle_diagnostic = {**diagnostic, "layer_id": layer_id}
            raise
        except ValueError as exc:
            # A field check on ``particle[<id>]...``: a contract violation.
            raise _wrapped(exc, contract=True) from exc
        trusted_by_id[layer_id] = trusted
        changes.extend(layer_changes)
        restored.extend(layer_restored)
        warnings.extend(layer_warnings)
        for index, burst in enumerate(trusted["particle"]["emission"].get("bursts") or []):
            path = f"particle[{layer_id}].particle.emission.bursts[{index}]"
            if _burst_cycles(burst, field=path) == 0:
                # Model-edited bursts already passed the strict event budget; only an
                # untouched source burst can be over it here.
                schedule = _burst_schedule(burst, duration=duration, field=path, strict=False)
                infinite_bursts.append({
                    "layer_id": layer_id,
                    "burst": index,
                    "events_in_duration": (
                        len(schedule) if schedule is not None else f">{MAX_BURST_EVENTS}"
                    ),
                })

    final_roots = [
        trusted_by_id[str(root.get("id"))]
        if root.get("type") == "particle"
        else copy.deepcopy(dict(root))
        for root in roots
    ]
    return (
        {"meta": copy.deepcopy(dict(meta)), "layers": final_roots},
        {
            "particle_effect_count": len(particle_effects),
            "particle_layer_count": len(expected_layers),
            "applied_changes": changes,
            "restored_read_only_fields": restored,
            "infinite_bursts": infinite_bursts,
            "warnings": warnings,
        },
    )


def _single_particle_identity_repair(expected, actual, roots, all_ids):
    """Recover an isolated rename of the only Particle Layer.

    Only the single-system case is handled, so there is no other layer the
    candidate could be confused with. ``name``/``description`` may differ:
    ``_trusted_layer`` restores them from the request anyway and records the
    restore. Extra top-level keys outside the protocol (e.g. ``time_range``)
    are tolerated because the trusted layer is rebuilt from the request and
    drops them. What must match is the protocol key set, ``type``, the
    read-only ``shape``, the GE value tags/dimensions, and the burst structure;
    any reference to either identity elsewhere in the DSL still rejects.
    """
    if len(expected) != 1 or len(actual) != 1:
        return None
    source = expected[0]
    old_id, candidate = next(iter(actual.items()))
    new_id = source["id"]
    if not old_id.strip() or new_id in all_ids:
        return None
    if not _identity_repair_structure_ok(source, candidate):
        return None

    # Reject references to either identity, including unknown extension fields.
    # The candidate's own id/name/description are not references: a real
    # failure mode is the model copying the source *name* into ``id``, and
    # name/description are restored from the request regardless.
    def references_identity(value):
        if isinstance(value, str):
            return value in {old_id, new_id}
        if isinstance(value, Mapping):
            return any(references_identity(v) for k, v in value.items()
                       if not (value is candidate and k in ("id", "name", "description")))
        if isinstance(value, list):
            return any(references_identity(v) for v in value)
        return False

    if references_identity(roots):
        return None
    return old_id, new_id


def _identity_repair_structure_ok(source, candidate) -> bool:
    """Structural checks shared by the single- and multi-particle id repairs.

    The candidate must carry the protocol keys, ``type == "particle"``, the
    read-only ``shape``, the same options/emission key sets, the same GE value
    tags/dimensions for startLifetime/rateOverTime, and the same burst
    structure. Numeric ranges are left to ``_trusted_layer``.
    """
    if not isinstance(candidate.get("id"), str) or not MODEL_LAYER_KEYS <= set(candidate):
        return False
    if candidate.get("type") != "particle":
        return False
    particle = candidate.get("particle")
    original = source["particle"]
    if not isinstance(particle, Mapping) or set(particle) != set(original):
        return False
    if particle.get("shape") != original["shape"]:
        return False
    options, emission = particle.get("options"), particle.get("emission")
    if (not isinstance(options, Mapping) or set(options) != set(original["options"])
            or not isinstance(emission, Mapping) or set(emission) != set(original["emission"])):
        return False
    try:
        for base, target, positive in (
            (original["options"]["startLifetime"], options["startLifetime"], True),
            (original["emission"]["rateOverTime"], emission["rateOverTime"], False),
        ):
            base_tag, base_values = _expression(base, field="source", positive=positive)
            tag, values = _expression(target, field="candidate", positive=positive)
            if base_tag != tag or len(base_values) != len(values):
                return False
    except ValueError:
        return False
    if "bursts" in emission:
        bursts = emission["bursts"]
        originals = original["emission"]["bursts"]
        if not isinstance(bursts, list) or len(bursts) != len(originals):
            return False
        if any(not isinstance(b, Mapping) or set(b) != set(a) for a, b in zip(originals, bursts)):
            return False
    return True


def _normalized_identity(value: Any) -> str:
    return re.sub(r"[^0-9a-z]", "", value.lower()) if isinstance(value, str) else ""


def _multi_particle_identity_repair(expected, actual, roots, all_ids):
    """Recover renamed Particle Layers when several systems are requested.

    Each unknown model id must equal exactly one missing request layer's
    ``name`` or ``id`` after lower-casing and dropping non-alphanumerics, and
    the pairing must be a bijection. Ids are opaque keys, so there is no
    prefix/substring matching: a loose match could wire one system's
    parameters to another. Ids present in both sets are left untouched. Every
    pair must pass the same structural checks as the single-system repair,
    and any reference to an old or new id elsewhere in the DSL rejects.
    Returns ``[(old_id, new_id), ...]`` in request order, or ``None``.
    """
    expected_by_id = {layer["id"]: layer for layer in expected}
    extra = set(actual) - set(expected_by_id)
    missing = set(expected_by_id) - set(actual)
    if not extra or not missing or len(extra) != len(missing):
        return None

    claims: Dict[str, str] = {}
    for old_id in extra:
        key = _normalized_identity(old_id)
        if not key:
            return None
        matches = [
            source_id for source_id in missing
            if key in {_normalized_identity(expected_by_id[source_id].get("name")),
                       _normalized_identity(source_id)}
        ]
        if len(matches) != 1:
            return None
        claims[old_id] = matches[0]
    # len(extra) == len(missing), so covering every missing id makes it a bijection.
    if set(claims.values()) != missing:
        return None

    for old_id, new_id in claims.items():
        if not old_id.strip() or new_id in all_ids:
            return None
        if not _identity_repair_structure_ok(expected_by_id[new_id], actual[old_id]):
            return None

    # Same strictness as the single path: any string equal to an old or new id
    # anywhere in the DSL (parent, children, unknown extension fields) rejects.
    # Particle Layers' own id/name/description are not references; they are
    # restored from the request by ``_trusted_layer``.
    identities = set(claims) | set(claims.values())
    particle_layers = {id(layer) for layer in actual.values()}

    def references_identity(value):
        if isinstance(value, str):
            return value in identities
        if isinstance(value, Mapping):
            own = id(value) in particle_layers
            return any(references_identity(v) for k, v in value.items()
                       if not (own and k in ("id", "name", "description")))
        if isinstance(value, list):
            return any(references_identity(v) for v in value)
        return False

    if references_identity(roots):
        return None
    order = {layer["id"]: index for index, layer in enumerate(expected)}
    return sorted(((old, new) for old, new in claims.items()), key=lambda pair: order[pair[1]])


def ordinary_projection(dsl: Mapping[str, Any]) -> Dict[str, Any]:
    """Remove root Particle Layers for existing IR/Lottie validation."""
    roots = dsl.get("layers") if isinstance(dsl, Mapping) else None
    if not isinstance(roots, list):
        raise _invalid("DSL layers must be an array", "DSL layers 必须是数组", contract=False)
    particle_ids = {
        str(layer.get("id"))
        for layer in roots
        if isinstance(layer, Mapping) and layer.get("type") == "particle"
    }

    def copy_layer(layer: Mapping[str, Any]) -> Dict[str, Any]:
        if layer.get("parent") in particle_ids:
            raise _invalid("an ordinary layer cannot have a Particle Layer as parent",
                           "普通图层不能以 Particle Layer 为 parent", contract=False)
        cloned = copy.deepcopy(dict(layer))
        children = cloned.get("children") or []
        cloned["children"] = [
            copy_layer(child)
            for child in children
            if isinstance(child, Mapping) and child.get("type") != "particle"
        ]
        return cloned

    return {
        "meta": copy.deepcopy(dict(dsl.get("meta") or {})),
        "layers": [
            copy_layer(layer)
            for layer in roots
            if isinstance(layer, Mapping) and layer.get("type") != "particle"
        ],
    }


def check_particle_structure(
    dsl: Mapping[str, Any],
    particle_layers: Sequence[Mapping[str, Any]] | None = None,
) -> None:
    """Re-assert the V1 structure after a rewrite that follows particle validation.

    Text id repairs and rotation wrappers run after
    ``validate_and_restore_particle_dsl``; this checks again that every layer id
    is globally unique, Particle Layers sit only at the top level, and no other
    layer names one as parent. With ``particle_layers`` (a snapshot taken
    before the rewrite) the top-level Particle Layers must also be unchanged:
    same order, every field equal.
    """
    roots = dsl.get("layers") if isinstance(dsl, Mapping) else None
    if not isinstance(roots, list):
        raise _invalid("DSL layers must be an array", "DSL layers 必须是数组", contract=False)
    particles = [layer for layer in roots if isinstance(layer, Mapping) and layer.get("type") == "particle"]
    particle_ids = {str(layer.get("id")) for layer in particles}
    seen: Dict[str, int] = {}

    def visit(layer: Mapping[str, Any], *, at_root: bool) -> None:
        layer_id = str(layer.get("id") or "")
        seen[layer_id] = seen.get(layer_id, 0) + 1
        if layer.get("type") == "particle":
            if not at_root:
                raise particle_contract_error(_NOT_AT_ROOT, model_feedback=_NOT_AT_ROOT_FEEDBACK)
        elif layer.get("parent") in particle_ids:
            raise _invalid(f"an ordinary layer cannot have a Particle Layer as parent: {layer_id}",
                           f"普通图层不能以 Particle Layer 为 parent: {layer_id}", contract=False)
        for child in layer.get("children") or []:
            if isinstance(child, Mapping):
                visit(child, at_root=False)

    for root in roots:
        if isinstance(root, Mapping):
            visit(root, at_root=True)
    duplicated = sorted(layer_id for layer_id, count in seen.items() if count > 1)
    if duplicated:
        raise _invalid(f"DSL layer ids must be unique; duplicated: {duplicated}",
                       f"DSL Layer id 必须全局唯一; 重复: {duplicated}", contract=False)
    if particle_layers is not None and particles != list(particle_layers):
        raise _invalid("post-processing must not change a Particle Layer", "后处理不能改动 Particle Layer",
                       contract=False)


def _normalize_motion_profile(value: Any, *, field: str) -> Dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field}.motion_profile must be an object")
    missing = set(MOTION_PROFILE_FIELDS) - set(value)
    unknown = set(value) - set(MOTION_PROFILE_FIELDS)
    if missing or unknown:
        raise ValueError(
            f"{field}.motion_profile does not match the contract; "
            f"missing={sorted(missing)}, unknown={sorted(unknown)}"
        )
    result: Dict[str, str] = {}
    for key in MOTION_PROFILE_FIELDS:
        text = str(value.get(key) or "").strip()
        if not text:
            raise ValueError(f"{field}.motion_profile.{key} must not be empty")
        result[key] = text
    return result


def _normalize_model_layer(value: Any, *, field: str) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object")
    if set(value) != MODEL_LAYER_KEYS:
        raise ValueError(f"{field} must contain exactly {sorted(MODEL_LAYER_KEYS)}")
    layer = copy.deepcopy(dict(value))
    layer_id = str(layer.get("id") or "").strip()
    if not layer_id:
        raise ValueError(f"{field}.id must not be empty")
    layer["id"] = layer_id
    if layer.get("type") != "particle":
        raise ValueError(f"{field}.type must be particle")
    if not isinstance(layer.get("name"), str):
        raise ValueError(f"{field}.name must be a string")
    description = layer.get("description")
    if not isinstance(description, Mapping) or set(description) != {"self", "composite"}:
        raise ValueError(f"{field}.description must contain self/composite")
    if not all(isinstance(description.get(key), str) for key in ("self", "composite")):
        raise ValueError(f"{field}.description.self/composite must be strings")
    _positive_number(layer.get("width"), field=f"{field}.width")
    _positive_number(layer.get("height"), field=f"{field}.height")
    _static_position(layer.get("position"), field=f"{field}.position")

    particle = layer.get("particle")
    if not isinstance(particle, Mapping) or set(particle) != MODEL_PARTICLE_KEYS:
        raise ValueError(f"{field}.particle must contain exactly shape/options/emission")
    if not isinstance(particle.get("shape"), Mapping):
        raise ValueError(f"{field}.particle.shape must be an object")
    options = particle.get("options")
    if not isinstance(options, Mapping) or set(options) != MODEL_OPTIONS_KEYS:
        raise ValueError(f"{field}.particle.options must contain maxCount/startLifetime")
    _integer(options.get("maxCount"), field=f"{field}.particle.options.maxCount", minimum=1)
    _expression(
        options.get("startLifetime"),
        field=f"{field}.particle.options.startLifetime",
        positive=True,
    )
    emission = particle.get("emission")
    if not isinstance(emission, Mapping):
        raise ValueError(f"{field}.particle.emission must be an object")
    allowed_emission = {"rateOverTime", "bursts"}
    if "rateOverTime" not in emission or set(emission) - allowed_emission:
        raise ValueError(f"{field}.particle.emission must contain rateOverTime and may only add bursts")
    _expression(
        emission.get("rateOverTime"),
        field=f"{field}.particle.emission.rateOverTime",
        positive=False,
    )
    if "bursts" in emission:
        _normalize_bursts(emission.get("bursts"), field=f"{field}.particle.emission.bursts")
    return layer


def _trusted_layer(
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    canvas: Tuple[float, float],
    duration: float,
    lenient: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Rebuild one Particle Layer from the request and the model's writable fields.

    Engineering budgets (size, position, counts, capacity) constrain only the
    model's edits: a source value already beyond a budget widens that bound to
    the source and passes through with an entry in the returned warnings.
    With ``lenient`` the helpers clamp out-of-interval edits into ``clamps``
    instead of raising (see ``validate_and_restore_particle_dsl``).
    """
    field = f"particle[{source['id']}]"
    missing = MODEL_LAYER_KEYS - set(candidate)
    if missing:
        raise _invalid(f"{field} is missing fields: {sorted(missing)}", f"{field} 缺少字段: {sorted(missing)}",
                       contract=True)
    if candidate.get("id") != source["id"] or candidate.get("type") != "particle":
        raise _invalid(f"{field} id/type must not change", f"{field} id/type 不可修改", contract=True)
    particle = candidate.get("particle")
    if not isinstance(particle, Mapping):
        raise _invalid(f"{field}.particle must be an object", f"{field}.particle 必须是对象", contract=True)
    options = particle.get("options")
    emission = particle.get("emission")
    if not isinstance(options, Mapping) or not isinstance(emission, Mapping):
        raise _invalid(f"{field}.particle.options/emission must be objects",
                       f"{field}.particle.options/emission 必须是对象", contract=True)

    trusted = copy.deepcopy(dict(source))
    changes: List[Dict[str, Any]] = []
    restored: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    clamps: List[Dict[str, Any]] | None = [] if lenient else None
    for key in ("name", "description"):
        if candidate.get(key) != source.get(key):
            restored.append({"layer_id": source["id"], "path": key})
    if particle.get("shape") != source["particle"]["shape"]:
        restored.append({"layer_id": source["id"], "path": "particle.shape"})

    # Source values were validated by normalize_particle_effects.
    source_width, source_height = float(source["width"]), float(source["height"])
    source_position = [float(value) for value in source["position"]["value"]]
    width_budget, height_budget = canvas[0] * 4, canvas[1] * 4
    width_max, height_max = max(width_budget, source_width), max(height_budget, source_height)
    if clamps is None:
        width = _bounded_positive(candidate.get("width"), field=f"{field}.width", maximum=width_max)
        height = _bounded_positive(candidate.get("height"), field=f"{field}.height", maximum=height_max)
    else:
        width, height = _clamped_size(
            candidate.get("width"), candidate.get("height"),
            field=field, source=(source_width, source_height),
            maximum=(width_max, height_max), clamps=clamps,
        )
    position = _static_position(candidate.get("position"), field=f"{field}.position")
    position_budget = [(-canvas[0] * 4, canvas[0] * 8), (-canvas[1] * 4, canvas[1] * 8)]
    for axis in range(2):
        lower = min(position_budget[axis][0], source_position[axis])
        upper = max(position_budget[axis][1], source_position[axis])
        if lower <= position[axis] <= upper:
            continue
        axis_field = f"{field}.position.value[{axis}]"
        if clamps is None:
            raise _particle_validation_error(
                f"{field}.position.x/y is outside the safe range; source={source_position[axis]:g}, "
                f"generated={position[axis]:g}, allowed=[{lower:g}, {upper:g}]",
                f"{field}.position.x/y 超出安全范围; 原值={source_position[axis]:g}, "
                f"生成值={position[axis]:g}, 允许范围=[{lower:g}, {upper:g}]",
                code="particle_position_range", field=axis_field,
                source=source_position[axis], target=position[axis],
                allowed_min=lower, allowed_max=upper,
            )
        applied = min(max(position[axis], lower), upper)
        clamps.append(_clamp_entry(axis_field, source_position[axis], position[axis], applied,
                                   (lower, upper), "position_range"))
        position[axis] = applied
    aspect_fix = _restored_aspect(source, width, height)
    if aspect_fix is not None:
        restored.append({
            "layer_id": source["id"],
            "path": "width/height",
            "from": [width, height],
            "to": list(aspect_fix),
            "reason": "particle_aspect_restored",
        })
        width, height = aspect_fix
    # From the final values: an edit the aspect fix brings back inside the
    # budget is no warning.
    if width > width_budget or height > height_budget:
        warnings.append({
            "layer_id": source["id"], "code": "size_over_budget",
            "width": width, "height": height,
            "source_width": source_width, "source_height": source_height,
            "budget_width": width_budget, "budget_height": height_budget,
        })
    if any(not lower <= value <= upper
           for value, (lower, upper) in zip(position, position_budget)):
        warnings.append({
            "layer_id": source["id"], "code": "position_over_budget",
            "position": position[:2], "source_position": source_position[:2],
            "budget_x": list(position_budget[0]), "budget_y": list(position_budget[1]),
        })
    trusted["width"] = width
    trusted["height"] = height
    trusted["position"] = {"a": False, "value": position}
    _record_change(changes, source["id"], "width", source.get("width"), width)
    _record_change(changes, source["id"], "height", source.get("height"), height)
    _record_change(
        changes,
        source["id"],
        "position.value",
        (source.get("position") or {}).get("value"),
        position,
    )

    source_options = source["particle"]["options"]
    max_count = _clamped_max_count(
        source_options["maxCount"],
        options.get("maxCount"),
        field=f"{field}.particle.options.maxCount",
    )
    lifetime = _validated_expression_change(
        source_options["startLifetime"],
        options.get("startLifetime"),
        field=f"{field}.particle.options.startLifetime",
        positive=True,
        clamps=clamps,
    )
    source_emission = source["particle"]["emission"]
    if set(emission) != set(source_emission):
        raise _invalid(f"{field}.particle.emission structure must not change",
                       f"{field}.particle.emission 结构不可修改", contract=True)
    rate = _validated_expression_change(
        source_emission["rateOverTime"],
        emission.get("rateOverTime"),
        field=f"{field}.particle.emission.rateOverTime",
        positive=False,
        clamps=clamps,
    )
    bursts = None
    schedule_changed: List[bool] = []
    if "bursts" in source_emission:
        bursts, schedule_changed = _validated_burst_change(
            source_emission["bursts"],
            emission.get("bursts"),
            field=f"{field}.particle.emission.bursts",
            duration=duration,
            clamps=clamps,
        )

    capacity_floor = _estimated_capacity_floor(
        lifetime, rate, bursts or [], duration=duration, schedule_changed=schedule_changed
    )
    source_max_count = int(_number(source_options["maxCount"], field="maxCount", allow_string=True))
    cap = max(MAX_PARTICLE_COUNT, source_max_count)
    if capacity_floor >= CAPACITY_SATURATION or capacity_floor > cap:
        # Over the budget: keep the request alive at the largest allowed capacity.
        saturated = capacity_floor >= CAPACITY_SATURATION
        warnings.append({
            "layer_id": source["id"], "code": "capacity_over_budget",
            "estimated": "saturated" if saturated else capacity_floor, "cap": cap,
        })
        max_count = cap
    else:
        max_count = max(max_count, capacity_floor)
    if max_count > MAX_RUNTIME_PARTICLES:
        warnings.append({
            "layer_id": source["id"], "code": "maxcount_runtime_capped",
            "source": source_max_count, "requested": max_count, "cap": MAX_RUNTIME_PARTICLES,
        })
        max_count = MAX_RUNTIME_PARTICLES

    trusted["particle"]["options"] = {
        "maxCount": max_count,
        "startLifetime": lifetime,
    }
    trusted["particle"]["emission"] = {"rateOverTime": rate}
    if bursts is not None:
        trusted["particle"]["emission"]["bursts"] = bursts
    _record_change(
        changes,
        source["id"],
        "particle.options.maxCount",
        source_options["maxCount"],
        max_count,
    )
    _record_change(
        changes,
        source["id"],
        "particle.options.startLifetime",
        source_options["startLifetime"],
        lifetime,
    )
    _record_change(
        changes,
        source["id"],
        "particle.emission.rateOverTime",
        source_emission["rateOverTime"],
        rate,
    )
    if bursts is not None:
        _record_change(
            changes,
            source["id"],
            "particle.emission.bursts",
            source_emission["bursts"],
            bursts,
        )
    for entry in clamps or []:
        # Paths relative to the layer, like the restored_read_only_fields entries.
        warnings.append({"layer_id": source["id"], **entry,
                         "path": entry["path"].removeprefix(f"{field}.")})
    return trusted, changes, restored, warnings


def _clamp_entry(
    path: str, source: Any, requested: Any, applied: Any, bounds: Sequence[Any], reason: str,
    **extra: Any,
) -> Dict[str, Any]:
    """One lenient-mode clamp, recorded as an audit warning by ``_trusted_layer``."""
    return {
        "code": "particle_edit_clamped",
        "path": path,
        "source": copy.deepcopy(source),
        "requested": copy.deepcopy(requested),
        "applied": copy.deepcopy(applied),
        "bounds": list(bounds),
        "reason": reason,
        **extra,
    }


def _clamped_size(
    width_value: Any,
    height_value: Any,
    *,
    field: str,
    source: Tuple[float, float],
    maximum: Tuple[float, float],
    clamps: List[Dict[str, Any]],
) -> Tuple[float, float]:
    """Lenient width/height: one common factor brings both under their maximum."""
    width = _positive_number(width_value, field=f"{field}.width")
    height = _positive_number(height_value, field=f"{field}.height")
    scale = min(1.0, maximum[0] / width, maximum[1] / height)
    if scale >= 1.0:
        return width, height
    applied = (min(round(width * scale, 3), maximum[0]), min(round(height * scale, 3), maximum[1]))
    for name, src, requested, value, upper in zip(
        ("width", "height"), source, (width, height), applied, maximum
    ):
        if value != requested:
            clamps.append(_clamp_entry(f"{field}.{name}", src, requested, value, (0, upper),
                                       "size_budget"))
    return applied


def _restored_aspect(
    source: Mapping[str, Any], width: float, height: float
) -> Tuple[float, float] | None:
    """Uniform-scale the model's box back to the input aspect ratio.

    The downstream merge scales the GE system per axis, so a one-sided
    stretch squashes the sprites. Uses the smaller per-axis factor so the
    result fits inside the model's box; position (the centre) is unchanged.
    Returns None when the ratio already matches or the input size is unusable.
    """
    try:
        w0 = _positive_number(source.get("width"), field="width")
        h0 = _positive_number(source.get("height"), field="height")
    except ValueError:
        return None
    if abs((width / height) / (w0 / h0) - 1) <= ASPECT_RATIO_TOLERANCE:
        return None
    scale = min(width / w0, height / h0)
    return round(w0 * scale, 3), round(h0 * scale, 3)


def _validated_burst_change(
    base: Any,
    target: Any,
    *,
    field: str,
    duration: float,
    clamps: List[Dict[str, Any]] | None = None,
) -> Tuple[List[Dict[str, Any]], List[bool]]:
    """Validate the model's burst edits.

    Returns the output bursts and, per burst, whether its schedule
    (time/interval/cycles as GE plays them) differs from the source. Only a
    changed schedule is checked, by one effective-rounds rule
    (``_assert_schedule_edit``); a count-only edit keeps the source schedule
    exemption, so a truncated or never-firing source burst stays legal.

    Lenient mode (``clamps`` given): count outside its edit interval is
    clamped, and a rejected schedule edit is repaired by ``_lenient_schedule``
    (rounds clamped, or the source schedule restored with the count kept).
    """
    if not isinstance(base, list) or not isinstance(target, list) or len(base) != len(target):
        raise _invalid(f"{field} count must not change", f"{field} 数量不可修改", contract=True)
    result: List[Dict[str, Any]] = []
    schedule_changed: List[bool] = []
    for index, (source, candidate) in enumerate(zip(base, target)):
        path = f"{field}[{index}]"
        if not isinstance(source, Mapping) or not isinstance(candidate, Mapping):
            raise _invalid(f"{path} must be an object", f"{path} 必须是对象", contract=True)
        if set(source) != set(candidate) or not set(source) <= MODEL_BURST_KEYS:
            raise _invalid(f"{path} field structure must not change", f"{path} 字段结构不可修改", contract=True)
        # Raw numbers of the model's burst: the schedule rule must see them
        # before any literal formatting (which would snap e.g. interval 1e-13 to 0).
        raw: Dict[str, Any] = {}
        for key in source:
            _number(source[key], field=f"{path}.{key}.source", allow_string=True)
            target_number = _number(candidate[key], field=f"{path}.{key}.target", allow_string=True)
            if key == "count":
                raw[key] = _integer_burst_edit(
                    source[key], candidate[key], field=f"{path}.{key}",
                    budget=MAX_PARTICLE_COUNT, clamps=clamps,
                )
            elif key == "cycles":
                raw[key] = _integer(candidate[key], field=f"{path}.{key}", minimum=0)
            elif target_number < 0:
                raise _invalid(f"{path}.{key} must not be negative", f"{path}.{key} 不能为负数", contract=True)
            else:
                raw[key] = target_number
        changed = not _same_schedule(source, raw, field=path)
        entry = None
        if changed:
            try:
                _assert_schedule_edit(source, raw, field=path, duration=duration)
            except ValidationError:
                if clamps is None:
                    raise
                raw, entry = _lenient_schedule(source, candidate, raw, field=path,
                                               duration=duration)
                changed = not _same_schedule(source, raw, field=path)
        # Unchanged (within tolerance): the source literals, so the exemption
        # covers exactly the schedule GE will play. Changed: the validated
        # numbers themselves, never snapped toward the source.
        output = {
            key: (_like_source_number(source[key], float(raw[key]), integer=True) if key == "count"
                  else _schedule_literal(source[key], raw[key]) if changed
                  else copy.deepcopy(source[key]))
            for key in source
        }
        if entry is not None:
            # Report what is returned, in the output's literal format.
            entry["applied"] = copy.deepcopy(output if entry["path"] == path else output["cycles"])
            clamps.append(entry)
        result.append(output)
        schedule_changed.append(changed)
    return result, schedule_changed


def _integer_burst_edit(
    source: Any,
    candidate: Any,
    *,
    field: str,
    budget: int,
    clamps: List[Dict[str, Any]] | None,
) -> int:
    """A burst count edit: factor + budget-or-source bounds, 0 locked.

    Lenient mode (``clamps`` given) clamps a positive source's edit into its
    interval instead of raising.
    """
    source_number = _number(source, field=f"{field}.source", allow_string=True)
    value = _integer(candidate, field=field, minimum=0)
    if clamps is not None and source_number > 0:
        lower, upper = _integer_edit_bounds(int(source_number), budget)
        if not lower <= value <= upper:
            applied = min(max(value, lower), upper)
            within_factor = MIN_EDIT_FACTOR <= value / source_number <= MAX_EDIT_FACTOR
            clamps.append(_clamp_entry(
                field, source, candidate, applied, (lower, upper),
                "edit_budget" if within_factor else "edit_factor",
            ))
            value = applied
    _assert_integer_edit(source_number, value, field=field, budget=budget)
    return value


def _assert_schedule_edit(
    source: Mapping[str, Any], output: Mapping[str, Any], *, field: str, duration: float
) -> None:
    """One rule for every burst schedule edit (time/interval/cycles).

    Compared in effective rounds inside one play ``[0, duration)``
    (``_effective_rounds``): the source must fire at all; the output's rounds
    must stay within the edit factor of the source's; finite output cycles
    stay within ``max(MAX_BURST_CYCLES, source cycles)``; and every declared
    round must fit the duration (plus the event budget). Covers 0 -> N,
    N -> 0, 0 -> 0 interval edits and N -> M on a source truncated by the
    duration (declared 25, 4 fit: the base is 4).
    """
    source_cycles = _burst_cycles(source, field=field)
    target = _burst_cycles(output, field=field)
    effective_source = _effective_rounds(source, duration=duration, field=field)
    effective_target = _effective_rounds(output, duration=duration, field=field)
    described = (
        f"源{_describe_schedule(source, field=field)}在 meta.duration={duration:g} 内等效 "
        f"{effective_source} 轮，生成{_describe_schedule(output, field=field)}等效 {effective_target} 轮"
    )
    described_en = (
        f"the source {_describe_schedule(source, field=field, english=True)} fires {effective_source} "
        f"effective rounds within meta.duration={duration:g}, the generated "
        f"{_describe_schedule(output, field=field, english=True)} fires {effective_target}"
    )
    diagnostic = {
        "field": field, "source": source_cycles, "effective_source": effective_source,
        "target": target, "effective_target": effective_target, "duration": duration,
    }
    if effective_source == 0:
        raise _particle_validation_error(
            f"{field} source burst never fires within meta.duration={duration:g}, so its timing cannot be "
            f"edited to activate it; {described_en}",
            f"{field} 源 burst 在 meta.duration={duration:g} 内不触发，不能通过修改时序激活; {described}",
            code="particle_zero_locked", **diagnostic, allowed_min=0, allowed_max=0,
        )
    lower, upper = _rounds_edit_bounds(effective_source, source_cycles)
    if target == 0:
        # "Until the end" declares no rounds: only the factor bounds it.
        upper = math.floor(effective_source * MAX_EDIT_FACTOR)
    cycles_budget = max(MAX_BURST_CYCLES, source_cycles)
    allowed = (
        f"允许等效轮数=[{lower}, {upper}]" if lower <= upper else
        # Source "until the end" with > 8 x budget rounds: no finite value fits.
        f"有限 cycles 无可行值（等效轮数须 >= {lower}，cycles 上限 {cycles_budget}），请保持 cycles=0"
    )
    allowed_en = (
        f"allowed effective rounds=[{lower}, {upper}]" if lower <= upper else
        f"no finite cycles value fits (effective rounds must be >= {lower}, cycles limit {cycles_budget}); "
        "keep cycles=0"
    )
    factor = effective_target / effective_source
    if not MIN_EDIT_FACTOR <= factor <= MAX_EDIT_FACTOR:
        raise _particle_validation_error(
            f"{field} burst timing edit is outside the allowed factor; {described_en}, factor {factor:.6g} "
            f"outside [{MIN_EDIT_FACTOR}, {MAX_EDIT_FACTOR}]; {allowed_en}",
            f"{field} 爆发时序改动超出允许倍数; {described}，倍数 {factor:.6g} 超出 "
            f"[{MIN_EDIT_FACTOR}, {MAX_EDIT_FACTOR}]; {allowed}",
            code="particle_edit_factor", **diagnostic, factor=factor,
            allowed_min=lower, allowed_max=upper,
        )
    if target > cycles_budget:
        raise _particle_validation_error(
            f"{field}.cycles is over the engineering budget; {described_en}, generated cycles={target} over "
            f"the limit {cycles_budget}; {allowed_en}",
            f"{field}.cycles 超过工程预算; {described}，生成 cycles={target} 超过上限 "
            f"{cycles_budget}; {allowed}",
            code="particle_edit_budget", **{**diagnostic, "field": f"{field}.cycles"},
            factor=factor, allowed_min=lower, allowed_max=upper,
        )
    _assert_schedule_fits(output, duration=duration, field=field)


def _lenient_schedule(
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    output: Mapping[str, Any],
    *,
    field: str,
    duration: float,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Repair a rejected raw schedule edit; returns ``(raw burst, clamp entry)``.

    Finite output rounds are clamped into ``[L, min(U, F)]`` (``F`` the rounds
    that fit the model's time/interval; reason edit_factor/edit_budget/
    burst_duration). When that is empty the source time/interval come back
    and the rounds are clamped against them (``schedule_retimed``). Output
    cycles 0, a never-firing source or no feasible rounds restore the source
    time/interval/cycles (``schedule_restored``). The validated count is
    always kept. ``output`` and the returned burst are raw numeric views.
    """
    restored = _raw_source_schedule(output, source, field=field)
    source_cycles = _burst_cycles(source, field=field)
    target = _burst_cycles(output, field=field)
    effective_source = _effective_rounds(source, duration=duration, field=field)
    if effective_source > 0 and target > 0:
        lower, upper = _rounds_edit_bounds(effective_source, source_cycles)
        for base in (output, restored):
            start, interval = _burst_timing(base, field=field)
            fitting = _fitting_rounds(start, interval, duration)
            high = min(upper, fitting)
            if lower > high:
                continue
            applied = min(max(target, lower), high)
            repaired = {**base, "cycles": applied}
            try:
                _assert_schedule_edit(source, repaired, field=field, duration=duration)
            except ValidationError:
                break
            if base is restored:
                return repaired, _clamp_entry(field, dict(source), dict(candidate), dict(repaired),
                                              (lower, high), "schedule_retimed",
                                              effective_source=effective_source)
            factor = min(target, fitting) / effective_source
            reason = (
                "edit_factor" if not MIN_EDIT_FACTOR <= factor <= MAX_EDIT_FACTOR
                else "edit_budget" if target > max(MAX_BURST_CYCLES, source_cycles)
                else "burst_duration"
            )
            return repaired, _clamp_entry(f"{field}.cycles", source["cycles"], candidate["cycles"],
                                          applied, (lower, high), reason,
                                          effective_source=effective_source)
    return restored, _clamp_entry(field, dict(source), dict(candidate), dict(restored),
                                  (0, duration), "schedule_restored")


def _rounds_edit_bounds(effective_source: int, source_cycles: int) -> Tuple[int, int]:
    """Allowed effective rounds ``[L, U]`` of a schedule edit, finite cycles budget included."""
    lower = max(1, math.ceil(effective_source * MIN_EDIT_FACTOR))
    upper = min(math.floor(effective_source * MAX_EDIT_FACTOR),
                max(MAX_BURST_CYCLES, source_cycles))
    return lower, upper


def _raw_source_schedule(
    raw: Mapping[str, Any], source: Mapping[str, Any], *, field: str
) -> Dict[str, Any]:
    """Raw view ``raw`` with the source's time/interval/cycles numbers; count and key order kept."""
    restored = dict(raw)
    for key in BURST_SCHEDULE_KEYS:
        if key in source:
            restored[key] = (
                _integer(source[key], field=f"{field}.{key}", minimum=0) if key == "cycles"
                else _number(source[key], field=f"{field}.{key}", allow_string=True)
            )
    return restored


def _schedule_literal(source: Any, value: float) -> Any:
    """A validated schedule number written exactly, typed like the source literal.

    Unlike ``_like_source_number`` it never snaps a near value to the source
    or to an integer: the output must be the schedule that was validated.
    """
    if value == _number(source, field="source", allow_string=True):
        return source
    normalized: int | float = int(value) if float(value).is_integer() else float(value)
    return str(normalized) if isinstance(source, str) else normalized


def _describe_schedule(burst: Mapping[str, Any], *, field: str, english: bool = False) -> str:
    start, interval = _burst_timing(burst, field=field)
    cycles = _burst_cycles(burst, field=field)
    if english:
        return (f"(time={start:g}, interval {interval:g}s, cycles={cycles}"
                f"{' until the end' if cycles == 0 else ''})")
    return (f"（time={start:g}，interval 按 {interval:g}s，cycles={cycles}"
            f"{' 直到结束' if cycles == 0 else ''}）")


def _assert_schedule_fits(burst: Mapping[str, Any], *, duration: float, field: str) -> None:
    """Every declared round of an edited burst must fire inside the duration."""
    schedule = _burst_schedule(burst, duration=duration, field=field)
    cycles = _burst_cycles(burst, field=field)
    if cycles == 0 and not schedule:
        raise _particle_validation_error(
            f"{field} first burst round falls after meta.duration={duration:g}",
            f"{field} 的首轮爆发超出 meta.duration={duration:g}",
            code="particle_burst_duration", field=field, duration=duration,
        )
    if cycles > 0 and len(schedule) < cycles:
        raise _particle_validation_error(
            f"{field} last burst round falls after meta.duration={duration:g}",
            f"{field} 的最后一轮爆发超出 meta.duration={duration:g}",
            code="particle_burst_duration", field=field, duration=duration,
            cycles=cycles, fitting_cycles=len(schedule),
        )


def _burst_cycles(burst: Mapping[str, Any], *, field: str) -> int:
    """Declared cycles; 0 (also when missing) is GE's "repeat until the end"."""
    return _integer(burst.get("cycles", 0), field=f"{field}.cycles", minimum=0)


def _burst_timing(burst: Mapping[str, Any], *, field: str) -> Tuple[float, float]:
    """``(time, interval)`` as GE uses them: interval 0/missing fires every 1 s."""
    start = _number(burst.get("time", 0), field=f"{field}.time", allow_string=True)
    interval = _number(burst.get("interval", 0), field=f"{field}.interval", allow_string=True)
    return start, interval if interval > 0 else 1.0


def _fitting_rounds(start: float, interval: float, duration: float) -> int:
    """Number of ``k >= 0`` with ``start + k * interval < duration`` (half-open, like GE).

    ``interval`` 0 means 1 s. No event list: a binary search (~32 steps) on
    the same float predicate ``_burst_schedule`` filters with, which is
    monotone in ``k``, capped at its ``ceil(span + 1)`` candidates, so both
    agree exactly below the event budget. Saturates at ``CAPACITY_SATURATION``
    for huge counts or tiny intervals.
    """
    step = interval if interval > 0 else 1.0
    if not start < duration:
        return 0
    span = (duration - start) / step
    if not span < CAPACITY_SATURATION:   # also catches inf
        return CAPACITY_SATURATION
    # Largest k with the predicate true; k = 0 holds since start < duration.
    low, high = 0, min(math.ceil(span) + 2, CAPACITY_SATURATION)
    if start + high * step < duration:
        low = high
    while high - low > 1:
        middle = (low + high) // 2
        if start + middle * step < duration:
            low = middle
        else:
            high = middle
    return min(low + 1, math.ceil(span + 1), CAPACITY_SATURATION)


def _effective_rounds(burst: Mapping[str, Any], *, duration: float, field: str) -> int:
    """Rounds a burst fires inside one play ``[0, duration)``.

    ``min(declared cycles, fitting rounds)`` for finite cycles, the fitting
    rounds for cycles 0 ("until the end").
    """
    start, interval = _burst_timing(burst, field=field)
    fitting = _fitting_rounds(start, interval, duration)
    cycles = _burst_cycles(burst, field=field)
    return min(cycles, fitting) if cycles > 0 else fitting


def _same_schedule(source: Mapping[str, Any], output: Mapping[str, Any], *, field: str) -> bool:
    """True when the burst timing as GE plays it (time, interval, cycles) is unchanged.

    The interval is compared as GE uses it (0/missing -> 1 s) with a relative
    tolerance: 0 -> 1 is no change, 0 -> 1e-10 is one.
    """
    if set(source) != set(output):
        return False
    source_start, source_interval = _burst_timing(source, field=field)
    start, interval = _burst_timing(output, field=field)
    return (
        math.isclose(source_start, start, rel_tol=0, abs_tol=1e-9)
        and math.isclose(source_interval, interval, rel_tol=1e-9, abs_tol=0)
        and _burst_cycles(source, field=field) == _burst_cycles(output, field=field)
    )


def _burst_schedule(
    burst: Mapping[str, Any], *, duration: float, field: str, strict: bool = True
) -> List[float] | None:
    """Event times of one burst inside ``[0, duration)``, as the GE runtime fires them.

    GE fires ``count`` particles at ``time`` and again every ``interval``
    seconds while ``timePassed < duration``; ``interval`` 0/missing behaves
    as 1 s and ``cycles`` 0/missing repeats until the end. Finite cycles list
    at most ``cycles`` events, so a shorter list means rounds were cut off.
    Over ``MAX_BURST_EVENTS`` events, ``strict`` raises (model edits) and
    non-strict returns ``None`` (untouched source bursts: cannot estimate).
    """
    start, interval = _burst_timing(burst, field=field)
    cycles = _burst_cycles(burst, field=field)
    if start >= duration:
        return []
    # Upper bound on events before duration; checked as a float so a tiny
    # interval cannot overflow or allocate before the guard.
    fitting = (duration - start) / interval + 1
    limit = fitting if cycles == 0 else min(cycles, fitting)
    if limit > MAX_BURST_EVENTS + 1:
        if not strict:
            return None
        raise _invalid(
            f"{field} repeats too often within meta.duration={duration:g} at interval={interval:g}: "
            f"over the limit of {MAX_BURST_EVENTS} rounds",
            f"{field} 在 meta.duration={duration:g} 内按 interval={interval:g} 重复爆发次数过多，"
            f"超过上限 {MAX_BURST_EVENTS}",
            contract=field.startswith("particle["),
        )
    cycles = int(math.ceil(limit))
    events = (start + cycle * interval for cycle in range(cycles))
    return [event_time for event_time in events if event_time < duration]


def _estimated_capacity_floor(
    lifetime: Any,
    rate: Any,
    bursts: Sequence[Mapping[str, Any]],
    *,
    duration: float,
    schedule_changed: Sequence[bool] = (),
) -> int:
    """Estimated peak of alive particles, or ``CAPACITY_SATURATION`` when too large.

    ``schedule_changed[i]`` marks bursts whose timing the model edited; only
    those may raise on the event budget, untouched source bursts saturate.
    """
    lifetime_max = max(_expression(lifetime, field="startLifetime", positive=True)[1])
    rate_max = max(_expression(rate, field="rateOverTime", positive=False)[1])
    # Continuous emission cannot accumulate for longer than the composition.
    lifetime_eff = min(lifetime_max, duration)
    if rate_max > 0 and lifetime_eff > CAPACITY_SATURATION / rate_max:
        return CAPACITY_SATURATION
    changed = list(schedule_changed) + [True] * (len(bursts) - len(schedule_changed))
    events: List[Tuple[float, float]] = []
    for burst, strict in zip(bursts, changed):
        count = _number(burst.get("count", 0), field="burst.count", allow_string=True)
        schedule = _burst_schedule(burst, duration=duration, field="burst", strict=strict)
        if schedule is None:
            return CAPACITY_SATURATION
        events.extend((event_time, count) for event_time in schedule)
        if len(events) > MAX_BURST_EVENTS:
            if not any(changed):
                return CAPACITY_SATURATION
            raise _invalid(
                f"the bursts fire over the limit of {MAX_BURST_EVENTS} rounds within "
                f"meta.duration={duration:g}; increase interval",
                f"burst 在 meta.duration={duration:g} 内展开的爆发次数超过上限 {MAX_BURST_EVENTS}，"
                "请增大 interval",
                contract=False,
            )
    # Two-pointer sweep over sorted events: at each event time ``now`` the
    # alive bursts are those with event_time <= now < event_time + lifetime_max.
    events.sort(key=lambda event: event[0])
    burst_peak = alive = 0.0
    left = right = 0
    for now, _count in events:
        while right < len(events) and events[right][0] <= now:
            alive += events[right][1]
            right += 1
        while not now < events[left][0] + lifetime_max:
            alive -= events[left][1]
            left += 1
        burst_peak = max(burst_peak, alive)
    total = rate_max * lifetime_eff + burst_peak
    if not total <= CAPACITY_SATURATION:  # also catches inf/nan from huge counts
        return CAPACITY_SATURATION
    return max(1, int(math.ceil(total)))


def _validated_expression_change(
    base: Any,
    target: Any,
    *,
    field: str,
    positive: bool,
    clamps: List[Dict[str, Any]] | None = None,
) -> Any:
    base_tag, base_values = _expression(base, field=f"{field}.source", positive=positive)
    try:
        target_tag, target_values = _expression(target, field=f"{field}.target", positive=positive)
    except ParticleSourceUnsupportedError as exc:
        # The source is constant/random; a curve tag here is the model's edit.
        raise _invalid(f"{field} GE value tag/structure must not change", f"{field} GE 数值 tag/结构不可修改",
                       contract=True) from exc
    if base_tag != target_tag or len(base_values) != len(target_values):
        raise _invalid(f"{field} GE value tag/structure must not change", f"{field} GE 数值 tag/结构不可修改",
                       contract=True)
    normalized: List[Any] = []
    for index, (old, new) in enumerate(zip(base_values, target_values)):
        value_path = f"{field}[1]" if base_tag == 0 else f"{field}[1][{index}]"
        if clamps is not None and old > 0:
            lower, upper = old * MIN_EDIT_FACTOR, old * MAX_EDIT_FACTOR
            if not lower <= new <= upper:
                applied = min(max(new, lower), upper)
                clamps.append(_clamp_entry(value_path, old, new, applied, (lower, upper),
                                           "edit_factor"))
                new = applied
        _assert_factor(old, new, field=value_path)
        source_value = base[1] if base_tag == 0 else base[1][index]
        normalized.append(_like_source_number(source_value, new, integer=False))
    if base_tag == 4 and target_values[0] > target_values[1]:
        raise _invalid(f"{field} random range must have min <= max", f"{field} 随机范围必须满足 min <= max",
                       contract=True)
    return [base_tag, normalized[0] if base_tag == 0 else normalized]


def _clamped_max_count(base: Any, target: Any, *, field: str) -> int:
    source = _integer(base, field=f"{field}.source", minimum=1)
    requested = _integer(target, field=f"{field}.target", minimum=1)
    minimum, maximum = _integer_edit_bounds(source, MAX_PARTICLE_COUNT)
    return min(max(requested, minimum), maximum)


def _integer_edit_bounds(source: int, budget: int) -> Tuple[int, int]:
    """Allowed model edit range ``[lo, hi]`` for a positive integer source.

    The budget only constrains edits: a source above it widens the bound to
    the source itself, so ``lo <= source <= hi`` always holds.
    """
    lower = max(1, math.ceil(source * MIN_EDIT_FACTOR))
    upper = min(math.floor(source * MAX_EDIT_FACTOR), max(budget, source))
    return lower, upper


def _assert_integer_edit(source: float, target: int, *, field: str, budget: int) -> None:
    """Edit factor check (0 stays locked) plus the budget-or-source upper bound."""
    _assert_factor(source, float(target), field=field)
    if source <= 0:
        return
    lower, upper = _integer_edit_bounds(int(source), budget)
    if target > upper:
        raise _particle_validation_error(
            f"{field} is over the engineering budget; source={source:g}, generated={target}, "
            f"allowed=[{lower}, {upper}]",
            f"{field} 超过工程预算; 原值={source:g}, 生成值={target}, 允许范围=[{lower}, {upper}]",
            code="particle_edit_budget", field=field, source=source, target=target,
            allowed_min=lower, allowed_max=upper,
        )


def _normalize_bursts(value: Any, *, field: str) -> None:
    if not isinstance(value, list):
        raise ValueError(f"{field} must be an array")
    for index, burst in enumerate(value):
        path = f"{field}[{index}]"
        if not isinstance(burst, Mapping) or not set(burst) <= MODEL_BURST_KEYS:
            raise ValueError(f"{path} may only contain time/count/cycles/interval")
        for key, item in burst.items():
            if key in {"count", "cycles"}:
                # cycles 0 is GE's default: repeat every interval until the end.
                _integer(item, field=f"{path}.{key}", minimum=0)
            else:
                if _number(item, field=f"{path}.{key}", allow_string=True) < 0:
                    raise ValueError(f"{path}.{key} must not be negative")


def _expression(value: Any, *, field: str, positive: bool) -> Tuple[int, List[float]]:
    if not isinstance(value, list) or len(value) != 2:
        raise _value_error(f"{field} must be a [tag, value] GE number", f"{field} 必须是 [tag,value] GE 数值")
    tag = _integer(value[0], field=f"{field}.tag", minimum=0)
    if tag in UNSUPPORTED_CURVE_EXPRESSION_TAGS:
        raise _value_error(
            f"{field} uses GE value type tag={tag} (a curve), which is not supported yet; "
            "use a source with constant or random-range values",
            f"{field} 使用了 GE 数值类型 tag={tag}（曲线），KiwiBeat 暂不支持；请换用常量或随机范围的源",
            ParticleSourceUnsupportedError,
        )
    if tag not in SUPPORTED_EXPRESSION_TAGS:
        raise _value_error(f"{field} GE tag={tag} is not supported; only 0/4 are",
                           f"{field} 暂不支持 GE tag={tag},仅支持 0/4")
    raw_values = [value[1]] if tag == 0 else value[1]
    if not isinstance(raw_values, list) or (tag == 4 and len(raw_values) != 2):
        raise _value_error(f"{field} with tag=4 must hold [min, max]", f"{field} tag=4 时数值必须为 [min,max]")
    numbers = [_number(item, field=field) for item in raw_values]
    if any(number <= 0 if positive else number < 0 for number in numbers):
        relation = "正数" if positive else "非负数"
        raise _value_error(f"{field} values must be {'positive' if positive else 'non-negative'}",
                           f"{field} 数值必须为{relation}")
    if tag == 4 and numbers[0] > numbers[1]:
        raise _value_error(f"{field} random range must have min <= max", f"{field} 随机范围必须满足 min <= max")
    return tag, numbers


def _static_position(value: Any, *, field: str) -> List[float]:
    if not isinstance(value, Mapping) or value.get("a") is not False:
        raise _value_error(f"{field} must be a static property {{a:false,value:[x,y,z]}}",
                           f"{field} 必须是静态属性 {{a:false,value:[x,y,z]}}")
    raw = value.get("value")
    if not isinstance(raw, list) or len(raw) != 3:
        raise _value_error(f"{field}.value must hold 3 numbers", f"{field}.value 必须包含 3 个数值")
    return [_number(item, field=f"{field}.value") for item in raw]


def _canvas(value: Sequence[float]) -> Tuple[float, float]:
    if len(value) != 2:
        raise _invalid("canvas_size must hold width/height", "canvas_size 必须包含 width/height", contract=False)
    try:
        return (
            _positive_number(value[0], field="canvas.width"),
            _positive_number(value[1], field="canvas.height"),
        )
    except ValueError as exc:
        raise _wrapped(exc, contract=False) from exc


def _bounded_positive(value: Any, *, field: str, maximum: float) -> float:
    number = _positive_number(value, field=field)
    if number > maximum:
        raise _particle_validation_error(
            f"{field} is over the safe limit {maximum:g}; generated={number:g}, allowed=(0, {maximum:g}]",
            f"{field} 超过安全上限 {maximum:g}; 生成值={number:g}, 允许范围=(0, {maximum:g}]",
            code="particle_size_range", field=field, target=number,
            allowed_min=0, allowed_max=maximum,
        )
    return number


def _positive_number(value: Any, *, field: str) -> float:
    number = _number(value, field=field)
    if number <= 0:
        raise _value_error(f"{field} must be positive", f"{field} 必须为正数")
    return number


def _number(value: Any, *, field: str, allow_string: bool = False) -> float:
    if allow_string and isinstance(value, str):
        try:
            value = float(value)
        except ValueError as exc:
            raise _value_error(f"{field} must be a number", f"{field} 必须是数值") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _value_error(f"{field} must be a number", f"{field} 必须是数值")
    number = float(value)
    if not math.isfinite(number):
        raise _value_error(f"{field} must be a finite number", f"{field} 必须是有限数值")
    return number


def _integer(
    value: Any,
    *,
    field: str,
    minimum: int = 0,
    maximum: int | None = None,
) -> int:
    number = _number(value, field=field, allow_string=True)
    if not number.is_integer():
        raise _value_error(f"{field} must be an integer (got {value})", f"{field} 必须是整数（收到 {value}）")
    if number < minimum:
        raise _value_error(f"{field} must be >= {minimum} (got {value})", f"{field} 必须 >= {minimum}（收到 {value}）")
    integer = int(number)
    if maximum is not None and integer > maximum:
        raise _value_error(f"{field} must be <= {maximum}", f"{field} 必须 <= {maximum}")
    return integer


def _assert_factor(base: float, target: float, *, field: str) -> None:
    if math.isclose(base, target, abs_tol=1e-12):
        return
    if base <= 0:
        raise _particle_validation_error(
            f"{field} cannot change from 0 to non-zero (V1 contract); source={base:g}, generated={target:g}, "
            "allowed=[0, 0]",
            f"{field} 首版不能从 0 修改为非 0; 原值={base:g}, 生成值={target:g}, 允许范围=[0, 0]",
            code="particle_zero_locked", field=field, source=base, target=target,
            allowed_min=0, allowed_max=0,
        )
    factor = target / base
    if not MIN_EDIT_FACTOR <= factor <= MAX_EDIT_FACTOR:
        lower, upper = base * MIN_EDIT_FACTOR, base * MAX_EDIT_FACTOR
        raise _particle_validation_error(
            f"{field} edit factor {factor:.6g} is outside [{MIN_EDIT_FACTOR}, {MAX_EDIT_FACTOR}]; "
            f"source={base:g}, generated={target:g}, allowed=[{lower:g}, {upper:g}]",
            f"{field} 单次变化倍数 {factor:.6g} 超出 [{MIN_EDIT_FACTOR}, {MAX_EDIT_FACTOR}]; "
            f"原值={base:g}, 生成值={target:g}, 允许范围=[{lower:g}, {upper:g}]",
            code="particle_edit_factor", field=field, source=base, target=target,
            factor=factor, allowed_min=lower, allowed_max=upper,
        )


def _like_source_number(source: Any, value: float, *, integer: bool) -> Any:
    """Format ``value`` like the source literal without making a legal value illegal.

    A numerically unchanged value returns the source literal itself (type and
    spelling kept); a positive non-integer field is never rounded to 0.
    """
    source_number = _number(source, field="source", allow_string=True)
    if abs(value - source_number) <= 1e-12 * max(1.0, abs(source_number)):
        return source
    normalized: int | float
    if integer or (
        math.isclose(value, round(value), abs_tol=1e-12) and not (value > 0 and round(value) == 0)
    ):
        normalized = int(round(value))
    else:
        normalized = float(value)
    return str(normalized) if isinstance(source, str) else normalized


def _record_change(
    changes: List[Dict[str, Any]],
    layer_id: str,
    path: str,
    source: Any,
    target: Any,
) -> None:
    if source != target:
        changes.append(
            {
                "layer_id": layer_id,
                "path": path,
                "from": copy.deepcopy(source),
                "to": copy.deepcopy(target),
            }
        )


def _same_number(value: Any, expected: float) -> bool:
    try:
        return math.isclose(_number(value, field="number"), expected, abs_tol=1e-6)
    except ValueError:
        return False
