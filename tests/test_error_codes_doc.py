"""``docs/error-codes.md`` lists every error code and warning with the values the code uses."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from kiwibeat.core import response_warnings
from kiwibeat.core.error_codes import _STAGE_NAMES, CODES

DOC = (Path(__file__).resolve().parents[1] / "docs" / "error-codes.md").read_text(encoding="utf-8")
CJK = re.compile("[一-鿿]")


def test_every_code_row_matches_stage_retry_flag_and_hint():
    rows = {code: (stage, retryable, hint) for code, stage, retryable, hint in re.findall(
        r"^\| `([A-Z_]+)` \| `([a-z_]+)` \| (yes|no) \| .* \| ([^|]+) \|$", DOC, re.M)}
    assert set(rows) == set(CODES)
    for code, (stage, retryable, hint) in CODES.items():
        assert rows[code] == (stage, "yes" if retryable else "no", hint), code
    assert f'"user_hint": "{CODES["MODEL_DROPPED_LAYERS"][2]}"' in DOC   # the JSON example too


def test_every_stage_is_listed_with_its_name():
    rows = dict(re.findall(r"^\| `([a-z_]+)` \| ([^|`]+) \| ", DOC, re.M))
    for key, name in _STAGE_NAMES.items():
        assert rows.get(key, "").strip() == name, key


def test_every_warning_code_is_documented():
    source = inspect.getsource(response_warnings)
    codes = set(re.findall(r'_entry\(\s*"([a-z_]+)"', source))
    codes |= {"particle_edit_clamped", "particle_warning", "particle_id_restored"}
    codes |= set(response_warnings._PARTICLE_AUDIT_MESSAGES)
    assert len(codes) >= 15
    for code in codes:
        assert re.search(rf"^\| `{code}` \|", DOC, re.M), code
    for needle in ("KIWIBEAT_ALLOW_LLM_SVG=1", "KIWIBEAT_MOTION_CHECK=0", "`grouped`", "`reinserted`",
                   "`postprocess_conflict`", "`schedule_retimed`"):
        assert needle in DOC, needle


def test_hints_and_messages_are_english():
    assert not CJK.search(DOC)
    for code, (_stage, _retryable, hint) in CODES.items():
        assert not CJK.search(hint), code
    for name in _STAGE_NAMES.values():
        assert not CJK.search(name), name
