"""SoundManager SQLite + uploads CRUD tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from sound_manager import SoundManagerError


def test_add_list_and_stable_id(sound_manager, wav_file_storage):
    track = sound_manager.add_track(wav_file_storage("clip.wav"), nickname="Clip")
    assert track["index"] == 1
    assert track["originalName"] == "clip.wav"
    assert track["nickname"] == "Clip"
    assert track["tags"] == []
    assert track["filename"].endswith(".wav")
    assert Path(track["path"]).exists()

    listed = sound_manager.list_tracks()
    assert len(listed) == 1
    assert listed[0]["id"] == track["id"]


def test_add_defaults_nickname_from_stem(sound_manager, wav_file_storage):
    track = sound_manager.add_track(wav_file_storage("my-sound.wav"))
    assert track["nickname"] == "my-sound"
    assert track["originalName"] == "my-sound.wav"


def test_add_with_tags(sound_manager, wav_file_storage):
    track = sound_manager.add_track(
        wav_file_storage("tagged.wav"),
        nickname="Tagged",
        tags=["sfx", "meme"],
    )
    assert track["tags"] == ["sfx", "meme"]
    fetched = sound_manager.get_track(track["id"])
    assert fetched is not None
    assert fetched["tags"] == ["sfx", "meme"]


def test_rename_nickname_keeps_file_id(sound_manager, sample_track):
    old_id = sample_track["id"]
    old_filename = sample_track["filename"]
    old_path = Path(sample_track["path"])

    renamed = sound_manager.rename_track(old_id, "New Nick")
    assert renamed["id"] == old_id
    assert renamed["filename"] == old_filename
    assert renamed["nickname"] == "New Nick"
    assert renamed["title"] == "New Nick"
    assert renamed["originalName"] == sample_track["originalName"]
    assert old_path.exists()


def test_rename_empty_nickname_rejected(sound_manager, sample_track):
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.rename_track(sample_track["id"], "   ")
    assert exc.value.status_code == 400


def test_rename_missing_track(sound_manager):
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.rename_track("missing", "Nope")
    assert exc.value.status_code == 404


def test_update_tags(sound_manager, sample_track):
    updated = sound_manager.update_tags(sample_track["id"], ["a", "b"])
    assert updated["tags"] == ["a", "b"]


def test_delete_removes_db_and_file(sound_manager, sample_track):
    path = Path(sample_track["path"])
    assert path.exists()
    sound_manager.delete_track(sample_track["id"])
    assert sound_manager.get_track(sample_track["id"]) is None
    assert sound_manager.list_tracks() == []
    assert not path.exists()


def test_delete_missing(sound_manager):
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.delete_track("nope")
    assert exc.value.status_code == 404


def test_reject_unsupported_extension(sound_manager, wav_file_storage):
    with pytest.raises(SoundManagerError) as exc:
        sound_manager.add_track(wav_file_storage("notes.txt"))
    assert exc.value.status_code == 400


def test_index_increments(sound_manager, wav_file_storage):
    a = sound_manager.add_track(wav_file_storage("a.wav"), nickname="A")
    b = sound_manager.add_track(wav_file_storage("b.wav"), nickname="B")
    assert a["index"] == 1
    assert b["index"] == 2
    assert [t["nickname"] for t in sound_manager.list_tracks()] == ["A", "B"]
