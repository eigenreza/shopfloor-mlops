"""Publish safety: manifest checksums, refusal on lost state or shrinking data."""

import pytest

from sfm.publish.snapshot import PublishRefused, Snapshot, publish, read_manifest


def snap(n=10, payload=b"x"):
    return Snapshot(files={"a.json": payload * n}, counts={"points": n},
                    generated_replay_time="2026-12-01T00:00:00Z")


def test_first_publish_writes_manifest_with_checksums(tmp_path):
    man = publish(snap(), tmp_path)
    assert read_manifest(tmp_path) == man
    assert man["files"]["a.json"]["bytes"] == 10


def test_refuses_when_previous_file_missing(tmp_path):
    publish(snap(), tmp_path)
    (tmp_path / "a.json").unlink()
    with pytest.raises(PublishRefused, match="missing"):
        publish(snap(), tmp_path)


def test_refuses_when_previous_file_changed(tmp_path):
    publish(snap(), tmp_path)
    (tmp_path / "a.json").write_bytes(b"tampered")
    with pytest.raises(PublishRefused, match="changed"):
        publish(snap(), tmp_path)


def test_refuses_large_shrink_but_allows_growth_and_named_exceptions(tmp_path):
    publish(snap(100), tmp_path)
    publish(snap(120), tmp_path)
    with pytest.raises(PublishRefused, match="shrink"):
        publish(snap(40), tmp_path)
    publish(snap(40), tmp_path, allow_shrink={"points"})
    assert read_manifest(tmp_path)["counts"]["points"] == 40
