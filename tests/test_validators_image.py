from __future__ import annotations

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.validators.image_assets import validate_image_assets


def _dsl(asset):
    return {
        "layers": [{
            "id": "L1",
            "name": "L1",
            "type": "layer",
            "asset": asset,
        }]
    }


def test_retrieved_asset_with_url_passes():
    validate_image_assets(_dsl({
        "source": "retrieved",
        "url": "http://x/a.png",
        "format": "",
    }))


def test_retrieved_asset_requires_url():
    with pytest.raises(ValidationError, match="retrieved"):
        validate_image_assets(_dsl({
            "source": "retrieved",
            "url": "",
            "format": "",
        }))


def test_retrieved_asset_rejects_svg_payload():
    with pytest.raises(ValidationError, match="svg"):
        validate_image_assets(_dsl({
            "source": "retrieved",
            "url": "http://x/a.png",
            "format": "",
            "svg": "<svg></svg>",
        }))
