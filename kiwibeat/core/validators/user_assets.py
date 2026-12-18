"""Validate that source=user assets reference exactly the URLs we provided.

Used by with_layer_urls and from_ref_image to make sure the LLM:
  - preserved each input asset occurrence (including repeated URLs)
  - did not invent extra source=user URLs not in our input set
  - did not mangle the URL string (query string preserved exactly)
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from ..errors import UserAssetError

# Retry feedback lists at most this many prompt indices before summarising.
MAX_FEEDBACK_INDICES = 60


def _iter_layers(layers: Iterable[Dict[str, Any]]):
    for layer in layers or []:
        yield layer
        yield from _iter_layers(layer.get("children") or [])


def validate_user_assets(
    dsl: Dict[str, Any],
    *,
    expected_urls: Iterable[str],
    require_all: bool = True,
) -> Dict[str, Any]:
    """Cross-check source=user URL counts against the input layer instances.

    Args:
        dsl: parsed DSL JSON dict.
        expected_urls: URLs that the user supplied in ``AgentInput.layer_urls``.
        require_all: if True, every input occurrence must appear in the output.
            Otherwise subsets are allowed, but extra copies are still rejected.

    Raises:
        UserAssetError on any mismatch; URL is reported by exact original string.
        The message is English; ``model_feedback`` is the model's diagnostic.
    """
    expected_urls = list(expected_urls)
    expected = Counter(expected_urls)
    if not expected:
        raise UserAssetError("expected_urls is empty, but this mode needs at least 1 user layer",
                             model_feedback="expected_urls 为空,但本模式要求至少 1 个用户图层")

    layers = list(_iter_layers(dsl.get("layers") or []))
    if any(count > 1 for count in expected.values()):
        # Distinct instances must not collapse onto the same transform/parent ID.
        ids = set()
        for layer in layers:
            ident = layer.get("id")
            if not isinstance(ident, str) or not ident.strip():
                raise UserAssetError("with repeated input URLs every layer needs a non-empty string id",
                                     model_feedback="重复素材请求中的每个图层必须有非空字符串 id")
            if ident in ids:
                raise UserAssetError(f"with repeated input URLs layer ids must be unique: {ident!r}",
                                     model_feedback=f"重复素材请求中的图层 id 不唯一: {ident!r}")
            ids.add(ident)

    seen: Counter[str] = Counter()
    for layer in layers:
        if layer.get("type") != "layer":
            continue
        layer_id = layer.get("id") or layer.get("name") or "<unknown>"
        asset = layer.get("asset")
        if not isinstance(asset, dict):
            # Other validators will catch this; not our concern here.
            continue
        if asset.get("source") != "user":
            continue
        # Required for source=user
        url = asset.get("url")
        if not isinstance(url, str) or not url:
            raise UserAssetError(f"Layer {layer_id} has source=user but no url",
                                 model_feedback=f"Layer {layer_id} source=user 但缺少 url")
        if url not in expected:
            raise UserAssetError(
                f"Layer {layer_id} uses a URL that is not among the inputs: {url!r}",
                model_feedback=f"Layer {layer_id} 引用了未在输入集合中的 URL: {url!r}",
            )
        seen[url] += 1

    excess = seen - expected
    if excess:
        sample = ", ".join(
            f"{url} (输入 {expected[url]} 次，输出 {seen[url]} 次)"
            for url in sorted(excess)
        )
        sample_en = ", ".join(f"{url} (input {expected[url]}, output {seen[url]})" for url in sorted(excess))
        raise UserAssetError(f"these URLs are used more often than they were given: {sample_en}",
                             model_feedback=f"以下 URL 被超出输入次数地重复引用: {sample}")

    if require_all:
        missing = expected - seen
        if missing:
            missing_indices = missing_layer_indices(expected_urls, seen)
            absent = [url for url in sorted(missing) if not seen[url]]
            if absent:
                error = UserAssetError(f"these input URLs are used by no layer: {', '.join(absent)}",
                                       model_feedback=f"以下输入 URL 未被任何 layer 使用: {', '.join(absent)}")
                error.missing_count = len(absent)
                error.expected_count = len(expected)
                error.missing_indices = missing_indices
                raise error
            sample = ", ".join(
                f"{url} (输入 {expected[url]} 次，输出 {seen[url]} 次)"
                for url in sorted(missing)
            )
            sample_en = ", ".join(f"{url} (input {expected[url]}, output {seen[url]})" for url in sorted(missing))
            error = UserAssetError(f"these input assets have too few layer instances: {sample_en}",
                                   model_feedback=f"以下输入素材的图层实例数量不足: {sample}")
            error.missing_indices = missing_indices
            raise error

    return dsl


def missing_layer_indices(expected_urls: Iterable[str], seen: Mapping[str, int]) -> List[int]:
    """Prompt indices (into ``expected_urls``) of input occurrences the output lacks.

    Per URL, the first ``seen[url]`` occurrences count as used, so a URL given
    k times and used j < k times contributes its last k - j indices. Which
    copies were "really" dropped is unknowable; only the count matters.
    """
    used: Counter[str] = Counter()
    result: List[int] = []
    for idx, url in enumerate(expected_urls):
        if used[url] < seen.get(url, 0):
            used[url] += 1
        else:
            result.append(idx)
    return result


def input_layer_coverage(dsl: Any, expected_urls: Iterable[str]) -> Dict[str, Any]:
    """Non-raising diagnostic: how many input layer instances ``dsl`` lacks.

    Counts ``type=layer`` / ``asset.source=user`` layers per URL like
    ``validate_user_assets``, independent of which validator failed first: a
    URL given k times and used j < k times adds k - j to ``missing_count``
    (insufficient instances count as missing). ``source=user`` layers with a
    URL outside the input set are counted in ``unknown_url_count`` only; they
    never make up for a missing input. Tolerates malformed DSL.
    """
    expected_urls = list(expected_urls)
    expected = Counter(expected_urls)
    seen: Counter[str] = Counter()
    unknown = 0
    stack = list(dsl.get("layers") or []) if isinstance(dsl, dict) else []
    while stack:
        layer = stack.pop()
        if not isinstance(layer, dict):
            continue
        children = layer.get("children")
        if isinstance(children, list):
            stack.extend(children)
        asset = layer.get("asset")
        if layer.get("type") != "layer" or not isinstance(asset, dict) or asset.get("source") != "user":
            continue
        url = asset.get("url")
        if isinstance(url, str) and url in expected:
            seen[url] += 1
        else:
            unknown += 1
    missing = missing_layer_indices(expected_urls, seen)
    return {
        "expected_count": len(expected_urls),
        "missing_count": len(missing),
        "missing_indices": missing[:MAX_FEEDBACK_INDICES],
        "unknown_url_count": unknown,
    }


def dropped_layer_indices(exc: Optional[BaseException]) -> List[int]:
    """Missing-layer indices attached by ``validate_user_assets``, else []."""
    if not isinstance(exc, UserAssetError):
        return []
    return list(getattr(exc, "missing_indices", None) or [])


def dropped_layer_feedback(indices: Sequence[int]) -> str:
    """Body of the retry feedback naming omitted input layers by prompt idx.

    Callers prepend their own header ("the previous answer failed validation")
    and closing line. Model-facing text (Chinese), kept byte for byte.
    """
    shown = " ".join(f"[{idx}]" for idx in indices[:MAX_FEEDBACK_INDICES])
    if len(indices) > MAX_FEEDBACK_INDICES:
        shown += f" 等（仅列出前 {MAX_FEEDBACK_INDICES} 个）"
    return (
        f"输出漏掉了 {len(indices)} 个输入图层：{shown}。"
        "每个 idx 都必须各自对应一个 type=layer、asset.source=user 的图层，URL 原样保留；"
        "小装饰/光点/星星也不能省略、合并或改为自绘，不需要动画的保持静止即可。"
    )
