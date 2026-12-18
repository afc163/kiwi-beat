"""design-bridge compatibility: the last rewrite of every pipeline's output.

design-bridge (``@galacean/dsl-ir``), the public converter for the DSL,
rejects a few things this package produces that mean the same in both:

- ``asset.source: "retrieved"``: design-bridge accepts only ``user`` and
  ``llm_svg``. Without an image-retrieval hook nothing here tells a retrieved
  image from a caller's, so one with an http(s) URL becomes ``user``. With a
  hook (``PipelineDeps.asset_resolver``) the source is kept for it.
- A Particle Layer burst that repeats (``cycles`` 0 or missing, or above 1)
  with ``interval`` 0 or missing: design-bridge requires an interval above 0.
  The GE runtime fires such a burst every 1 s (``Burst``: ``interval || 1``),
  as do the particle contract's schedule checks (``particle_contract._burst_timing``)
  and design-bridge's own GE importer, so ``interval`` becomes 1.
- Particle numbers written as strings (``"12"``, GE sources carry them and
  the particle contract keeps the source literal): burst ``time`` / ``count``
  / ``cycles`` / ``interval``, ``options.maxCount``, the ``startLifetime`` and
  ``rateOverTime`` expressions, the layer's ``width`` / ``height`` and
  ``position.value``. design-bridge requires numbers in all of them.

``particle.shape`` is never touched: design-bridge's form of it comes from its
own ``parseParticleShape`` (JavaScript), which is not ported here.

Runs after every check, the particle contract's unchanged-particles check
included, so the rewrites never meet a check that compares Particle Layers
with their source.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

from ..observability import log_event

logger = logging.getLogger(__name__)

# Rows of each kind logged at most.
MAX_LOGGED_CHANGES = 20

_INTEGER = re.compile(r"[+-]?\d+")
_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_BURST_FIELDS = (("time", False), ("count", True), ("cycles", True), ("interval", False))


def apply_bridge_compat(dsl: Dict[str, Any], deps: Any, logs: List[str], *, trace_id: str,
                        pipeline: str) -> List[Dict[str, Any]]:
    """The pipeline step: ``normalize_for_bridge`` in place, keeping
    ``retrieved`` sources when ``deps.asset_resolver`` is set. Logs one
    ``bridge_compat_normalized`` event when anything was changed or left
    (WARNING when something could not be normalised). Off with
    ``KIWIBEAT_BRIDGE_COMPAT=0`` (returns ``[]``)."""
    if not getattr(deps.config, "bridge_compat", True):
        return []
    rows = normalize_for_bridge(dsl, keep_retrieved=getattr(deps, "asset_resolver", None) is not None)
    if rows:
        changed = [row for row in rows if "skipped" not in row]
        skipped = [row for row in rows if "skipped" in row]
        log_event(logger, "bridge_compat_normalized", trace_id=trace_id,
                  level=logging.WARNING if skipped else logging.INFO, pipeline=pipeline,
                  count=len(changed), changes=changed[:MAX_LOGGED_CHANGES],
                  skipped_count=len(skipped) or None, skipped=skipped[:MAX_LOGGED_CHANGES] or None)
        logs.append(f"  design-bridge compatibility: {len(changed)} change(s)"
                    + (f", {len(skipped)} left unchanged" if skipped else ""))
    return rows


def normalize_for_bridge(dsl: Dict[str, Any], *, keep_retrieved: bool = False) -> List[Dict[str, Any]]:
    """Rewrite in place what design-bridge rejects but means the same here.

    Returns one row per rewrite, ``{"rule", "layer_id", "path", "from", "to"}``
    (``from`` is None for a field that was missing), and one row per value
    that needed one but could not get it, ``{"rule", "layer_id", "path",
    "value", "skipped": <reason>}``. Rules: ``retrieved_source``,
    ``numeric_string``, ``burst_interval``.
    """
    rows: List[Dict[str, Any]] = []
    for layer in _layers(dsl.get("layers") if isinstance(dsl, dict) else None):
        if not keep_retrieved:
            _retrieved_source(layer, rows)
        if layer.get("type") == "particle":
            _particle_numbers(layer, rows)
            _burst_intervals(layer, rows)
    return rows


# --- rules ---------------------------------------------------------------------------------

def _retrieved_source(layer: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    asset = layer.get("asset")
    if not isinstance(asset, dict) or asset.get("source") != "retrieved":
        return
    url = asset.get("url")
    if _http_url(url):
        asset["source"] = "user"
        rows.append(_row("retrieved_source", layer, "asset.source", "retrieved", "user"))
    else:
        rows.append(_skipped("retrieved_source", layer, "asset.url", url, "not_an_http_url"))


def _particle_numbers(layer: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    for key in ("width", "height"):
        _number_field(layer, key, key, layer, rows, integer=False)
    position = layer.get("position")
    if isinstance(position, dict) and isinstance(position.get("value"), list):
        for index in range(len(position["value"])):
            _number_field(position["value"], index, f"position.value[{index}]", layer, rows, integer=False)
    particle = layer.get("particle")
    if not isinstance(particle, dict):
        return
    options = particle.get("options")
    if isinstance(options, dict):
        _number_field(options, "maxCount", "particle.options.maxCount", layer, rows, integer=True)
        _expression(options.get("startLifetime"), "particle.options.startLifetime", layer, rows)
    emission = particle.get("emission")
    if not isinstance(emission, dict):
        return
    _expression(emission.get("rateOverTime"), "particle.emission.rateOverTime", layer, rows)
    for index, burst in _bursts(emission):
        for key, integer in _BURST_FIELDS:
            _number_field(burst, key, f"particle.emission.bursts[{index}].{key}", layer, rows, integer=integer)


def _burst_intervals(layer: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    particle = layer.get("particle")
    emission = particle.get("emission") if isinstance(particle, dict) else None
    if not isinstance(emission, dict):
        return
    for index, burst in _bursts(emission):
        cycles = burst.get("cycles", 0)
        if not _real(cycles) or not (cycles == 0 or cycles > 1):
            continue                      # a single burst, or cycles left for design-bridge to report
        path = f"particle.emission.bursts[{index}].interval"
        if "interval" not in burst or burst["interval"] is None or (_real(burst["interval"]) and burst["interval"] == 0):
            before = burst.get("interval")
            burst["interval"] = 1
            rows.append(_row("burst_interval", layer, path, before, 1))
        elif not (_real(burst["interval"]) and burst["interval"] > 0):
            rows.append(_skipped("burst_interval", layer, path, burst["interval"], "not_a_positive_number"))


# --- helpers -------------------------------------------------------------------------------

def _expression(value: Any, path: str, layer: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
    """``[tag, value]`` / ``[tag, [min, max]]`` (GE NumberExpression)."""
    if not isinstance(value, list) or len(value) != 2:
        return
    _number_field(value, 0, f"{path}[0]", layer, rows, integer=True)
    if isinstance(value[1], list):
        for index in range(len(value[1])):
            _number_field(value[1], index, f"{path}[1][{index}]", layer, rows, integer=False)
    else:
        _number_field(value, 1, f"{path}[1]", layer, rows, integer=False)


def _number_field(container: Any, key: Any, path: str, layer: Dict[str, Any], rows: List[Dict[str, Any]], *,
                  integer: bool) -> None:
    """A numeric string at ``container[key]`` becomes the number it spells."""
    if isinstance(container, dict):
        if key not in container:
            return
    elif not (isinstance(container, list) and 0 <= key < len(container)):
        return
    value = container[key]
    if not isinstance(value, str):
        return
    number = _parse_number(value, integer=integer)
    if number is None:
        rows.append(_skipped("numeric_string", layer, path, value, "not_a_number"))
        return
    container[key] = number
    rows.append(_row("numeric_string", layer, path, value, number))


def _parse_number(text: str, *, integer: bool) -> Optional[float]:
    """The number a decimal literal spells (surrounding blanks allowed);
    None for anything else, non-finite values included. An integral value
    of an integer field is an ``int``."""
    stripped = text.strip()
    if _INTEGER.fullmatch(stripped):
        return int(stripped)
    if not _DECIMAL.fullmatch(stripped):
        return None
    number = float(stripped)
    if not math.isfinite(number):
        return None
    if integer and number.is_integer():
        return int(number)
    return number


def _http_url(url: Any) -> bool:
    if not isinstance(url, str) or not url or any(ch.isspace() for ch in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


def _bursts(emission: Dict[str, Any]) -> Iterator[tuple]:
    bursts = emission.get("bursts")
    if not isinstance(bursts, list):
        return
    for index, burst in enumerate(bursts):
        if isinstance(burst, dict):
            yield index, burst


def _real(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _layers(layers: Any) -> Iterator[Dict[str, Any]]:
    if not isinstance(layers, list):
        return
    for layer in layers:
        if isinstance(layer, dict):
            yield layer
            yield from _layers(layer.get("children"))


def _row(rule: str, layer: Dict[str, Any], path: str, before: Any, after: Any) -> Dict[str, Any]:
    return {"rule": rule, "layer_id": layer.get("id"), "path": path, "from": before, "to": after}


def _skipped(rule: str, layer: Dict[str, Any], path: str, value: Any, reason: str) -> Dict[str, Any]:
    return {"rule": rule, "layer_id": layer.get("id"), "path": path, "value": value, "skipped": reason}
