"""Keep every dashboard test isolated from any deployed search worker."""

import pytest

from jobpilot import cloud


@pytest.fixture(autouse=True)
def isolate_aws(monkeypatch, tmp_path):
    monkeypatch.setattr(cloud, "MARKER", tmp_path / "offline.aws")
