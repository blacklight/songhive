"""Cross-library track deduplication for external libraries.

Two accounts connecting the same provider (or different accounts of the
same provider, or different file storages holding identical content) must
share one ``Track`` row instead of materializing duplicates: entity-backed
providers dedup on ``(provider_type, provider_key)`` — the same identity the
provider catalog cache is keyed by — and file-backed providers on the
content ``sha256``.
"""

from __future__ import annotations

from typing import AsyncIterator

import pytest
from sqlalchemy import delete, func, select

from songhive.external.base import ExternalLibraryAdapter
from songhive.external.registry import register_external_adapter, unregister_external_adapter
from songhive.external.sync import sync_external_library
from songhive.external.types import (
    ExternalItemRef,
    ExternalLibraryCapabilities,
    ExternalPlaylistMetadata,
    ExternalTrackMetadata,
)
from songhive.models.album import Album
from songhive.models.external_item import ExternalItem
from songhive.models.external_library import ExternalLibrary
from songhive.models.external_track import ExternalTrack
from songhive.models.library import Library
from songhive.models.library_track import LibraryTrack
from songhive.models.track import Track
from songhive.models.user import User
from songhive.services import acl, deletion, secrets


class FakeLazyAdapter(ExternalLibraryAdapter):
    """Entity adapter advertising TIDAL-style lazy/immutable capabilities."""

    provider_type = "fake-lazy"
    user_configurable = True

    async def validate_config(self, config: dict) -> ExternalLibraryCapabilities:
        self._capabilities = ExternalLibraryCapabilities(
            list_items=True,
            stream_url=True,
            download=True,
            detect_changes=True,
            validate_config=True,
            list_albums=True,
            list_artists=True,
            list_playlists=True,
            limits={
                "checksum_algorithm": None,
                "entity_import": True,
                "immutable_tracks": True,
                "lazy_contents": ["playlist", "album"],
                "editable_fields": ["genres", "tags"],
            },
        )
        return self._capabilities

    async def iter_items(self, config: dict, since=None, scope=None) -> AsyncIterator[ExternalItemRef]:
        for entry in config.get("entities", {}).get("tracks", []):
            yield ExternalItemRef(
                provider_key=entry["provider_key"],
                display_path=entry.get("display_path", entry["provider_key"]),
                etag=entry.get("etag"),
                mime_type="audio/flac",
                metadata=ExternalTrackMetadata(**entry["metadata"]),
            )

    async def iter_albums(self, config: dict, since=None, scope=None):
        from songhive.external.types import ExternalAlbumMetadata

        for entry in config.get("entities", {}).get("albums", []):
            yield ExternalAlbumMetadata(**entry)
        if False:
            yield  # pragma: no cover

    async def iter_artists(self, config: dict, since=None, scope=None):
        from songhive.external.types import ExternalArtistMetadata

        for entry in config.get("entities", {}).get("artists", []):
            yield ExternalArtistMetadata(**entry)
        if False:
            yield  # pragma: no cover

    async def iter_playlists(self, config: dict, since=None, scope=None) -> AsyncIterator[ExternalPlaylistMetadata]:
        for entry in config.get("entities", {}).get("playlists", []):
            entry = dict(entry)
            entry.pop("entries", None)
            yield ExternalPlaylistMetadata(**entry)


class OtherFakeLazyAdapter(FakeLazyAdapter):
    """A second entity provider whose ids live in a different namespace."""

    provider_type = "fake-lazy-other"


@pytest.fixture(autouse=True)
def _register_fake_adapters():
    register_external_adapter("fake-lazy", FakeLazyAdapter)
    register_external_adapter("fake-lazy-other", OtherFakeLazyAdapter)
    register_external_adapter("fake", _fake_file_adapter())
    yield
    unregister_external_adapter("fake-lazy")
    unregister_external_adapter("fake-lazy-other")
    unregister_external_adapter("fake")


def _fake_file_adapter():
    from songhive.external._fake import FakeExternalAdapter

    return FakeExternalAdapter


@pytest.fixture
def _make_user(db_session):
    async def _inner(username: str) -> User:
        user = User(
            username=username,
            email=f"{username}@example.com",
            password_hash="x" * 60,
            role="user",
            is_active=True,
        )
        db_session.add(user)
        await db_session.flush()
        return user

    return _inner


@pytest.fixture
def make_entity_library(db_session, _make_user):
    """Create a user-owned entity-backed external library for ``provider_type``."""

    async def _inner(provider_type: str, username: str, tracks: list) -> tuple[ExternalLibrary, Library, User]:
        owner = await _make_user(username)
        library = Library(name=f"{provider_type} {username}", owner_id=str(owner.id), visibility="private")
        db_session.add(library)
        await db_session.flush()
        config = {"entities": {"tracks": tracks}}
        external_library = ExternalLibrary(
            library_id=str(library.id),
            provider_type=provider_type,
            config=secrets.encrypt_json(config),
            enabled=True,
            created_by_id=str(owner.id),
        )
        db_session.add(external_library)
        await db_session.flush()
        return external_library, library, owner

    return _inner


@pytest.fixture
def make_file_library(db_session, _make_user):
    """Create a user-owned file-backed external library (fake adapter)."""

    async def _inner(username: str, items: dict) -> tuple[ExternalLibrary, Library, User]:
        owner = await _make_user(username)
        library = Library(name=f"files {username}", owner_id=str(owner.id), visibility="private")
        db_session.add(library)
        await db_session.flush()
        external_library = ExternalLibrary(
            library_id=str(library.id),
            provider_type="fake",
            config=secrets.encrypt_json({"items": items}),
            enabled=True,
            created_by_id=str(owner.id),
        )
        db_session.add(external_library)
        await db_session.flush()
        return external_library, library, owner

    return _inner


def _entity_track(provider_key: str) -> dict:
    return {
        "provider_key": provider_key,
        "etag": f"etag-{provider_key}",
        "metadata": {
            "title": f"Title {provider_key}",
            "artist": "Shared Artist",
            "album": "Shared Album",
            "album_artist": "Shared Artist",
            "duration": 180.0,
            "raw_metadata": {"id": provider_key, "title": f"Title {provider_key}"},
        },
    }


async def _sync(db_session, external_library, fake_redis):
    return await sync_external_library(db_session, str(external_library.id), triggered_by="manual", redis=fake_redis)


# ---------------------------------------------------------------------------
# Entity-backed providers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_entity_second_library_reuses_track(db_session, fake_redis, make_entity_library):
    """A second account's library listing the same provider entity shares the Track."""
    lib_a, _, owner_a = await make_entity_library("fake-lazy", "alice", [_entity_track("t-1")])
    await _sync(db_session, lib_a, fake_redis)

    lib_b, _, owner_b = await make_entity_library("fake-lazy", "bob", [_entity_track("t-1")])
    run_b = await _sync(db_session, lib_b, fake_redis)

    assert run_b.status == "success"
    assert run_b.tracks_created == 0
    assert run_b.details["entities"].get("tracks_shared") == 1

    assert (await db_session.scalar(select(func.count()).select_from(Track))) == 1
    track = (await db_session.execute(select(Track))).scalar_one()
    assert track.owner_id == str(owner_a.id)

    refs = (await db_session.execute(select(ExternalItem).where(ExternalItem.kind == "track"))).scalars().all()
    assert len(refs) == 2
    assert {str(r.track_id) for r in refs} == {str(track.id)}
    assert all(r.state == "active" for r in refs)

    links = (await db_session.execute(select(LibraryTrack))).scalars().all()
    assert len(links) == 2
    assert {str(link.library_id) for link in links} == {str(lib_a.library_id), str(lib_b.library_id)}


@pytest.mark.asyncio
async def test_entity_dedup_is_provider_scoped(db_session, fake_redis, make_entity_library):
    """The same provider_key under different providers is not deduplicated."""
    lib_a, _, _ = await make_entity_library("fake-lazy", "alice", [_entity_track("t-1")])
    await _sync(db_session, lib_a, fake_redis)

    lib_b, _, _ = await make_entity_library("fake-lazy-other", "bob", [_entity_track("t-1")])
    run_b = await _sync(db_session, lib_b, fake_redis)

    assert run_b.details["entities"].get("tracks_created") == 1
    assert run_b.details["entities"].get("tracks_shared") is None
    assert (await db_session.scalar(select(func.count()).select_from(Track))) == 2


@pytest.mark.asyncio
async def test_entity_shared_track_survives_collection_removal(db_session, fake_redis, make_entity_library):
    """Removing the entity from one account's collection keeps it for the other."""
    lib_a, library_a, _ = await make_entity_library("fake-lazy", "alice", [_entity_track("t-1")])
    lib_b, _, _ = await make_entity_library("fake-lazy", "bob", [_entity_track("t-1")])
    await _sync(db_session, lib_a, fake_redis)
    await _sync(db_session, lib_b, fake_redis)
    track = (await db_session.execute(select(Track))).scalar_one()

    # Alice drops the track from her collection.
    config = secrets.decrypt_json(lib_a.config)
    config["entities"]["tracks"] = []
    lib_a.config = secrets.encrypt_json(config)
    await db_session.flush()
    run = await _sync(db_session, lib_a, fake_redis)
    assert run.tracks_missing == 1

    await db_session.refresh(track)
    ref_a = (
        await db_session.execute(select(ExternalItem).where(ExternalItem.external_library_id == str(lib_a.id)))
    ).scalar_one()
    ref_b = (
        await db_session.execute(select(ExternalItem).where(ExternalItem.external_library_id == str(lib_b.id)))
    ).scalar_one()
    # Alice's reference is demoted/missing, Bob's stays active and keeps the track alive.
    assert ref_a.state in ("missing",) or ref_a.membership == "referenced"
    assert ref_b.state == "active"
    assert ref_b.track_id == str(track.id)
    assert (
        await db_session.scalar(
            select(func.count()).select_from(LibraryTrack).where(LibraryTrack.library_id == str(library_a.id))
        )
    ) == 0
    assert (
        await db_session.scalar(
            select(func.count()).select_from(LibraryTrack).where(LibraryTrack.track_id == str(track.id))
        )
    ) == 1


@pytest.mark.asyncio
async def test_entity_shared_track_visible_to_both_owners(db_session, fake_redis, make_entity_library):
    """Both connected accounts can list and access the shared (privately owned) track."""
    from songhive.services import music

    lib_a, _, owner_a = await make_entity_library("fake-lazy", "alice", [_entity_track("t-1")])
    lib_b, _, owner_b = await make_entity_library("fake-lazy", "bob", [_entity_track("t-1")])
    await _sync(db_session, lib_a, fake_redis)
    await _sync(db_session, lib_b, fake_redis)
    track = (await db_session.execute(select(Track))).scalar_one()
    assert track.visibility == "private"
    assert track.owner_id == str(owner_a.id)

    for owner in (owner_a, owner_b):
        tracks, _ = await music.list_tracks(db_session, user=owner)
        assert [str(t.id) for t in tracks] == [str(track.id)]
        assert await acl.can_access(db_session, owner, "track", str(track.id))

    other = await db_session.scalar(select(User).where(User.username == "lazy-owner"))
    if other is None:
        other = User(
            username="lazy-owner",
            email="lazy-owner@example.com",
            password_hash="x" * 60,
            role="user",
            is_active=True,
        )
        db_session.add(other)
        await db_session.flush()
    tracks, _ = await music.list_tracks(db_session, user=other)
    assert tracks == []
    assert not await acl.can_access(db_session, other, "track", str(track.id))


# ---------------------------------------------------------------------------
# File-backed providers
# ---------------------------------------------------------------------------


def _file_item(data: bytes, title: str) -> dict:
    return {
        "data": list(data),
        "metadata": {"title": title, "artist": "Shared Artist", "album": "Shared Album", "duration": 180.0},
    }


@pytest.mark.asyncio
async def test_file_second_library_reuses_track_by_sha256(db_session, fake_redis, make_file_library):
    """Identical content on two accounts' storages shares one Track row."""
    lib_a, _, _ = await make_file_library("alice", {"a/song.flac": _file_item(b"same-bytes", "Song")})
    await _sync(db_session, lib_a, fake_redis)

    lib_b, _, _ = await make_file_library("bob", {"b/song.flac": _file_item(b"same-bytes", "Song")})
    run_b = await _sync(db_session, lib_b, fake_redis)

    assert run_b.status == "success"
    assert run_b.tracks_created == 0
    assert run_b.details["tracks_shared"] == 1

    assert (await db_session.scalar(select(func.count()).select_from(Track))) == 1
    track = (await db_session.execute(select(Track))).scalar_one()
    refs = (await db_session.execute(select(ExternalTrack))).scalars().all()
    assert len(refs) == 2
    assert {str(r.track_id) for r in refs} == {str(track.id)}
    assert all(r.state == "active" for r in refs)
    assert len({str(r.sha256) for r in refs}) == 1
    links = (await db_session.execute(select(LibraryTrack))).scalars().all()
    assert len(links) == 2


@pytest.mark.asyncio
async def test_file_same_path_different_content_not_deduped(db_session, fake_redis, make_file_library):
    """Same path with different bytes on two accounts' storages stays separate."""
    lib_a, _, _ = await make_file_library("alice", {"song.flac": _file_item(b"alice-bytes", "Song")})
    await _sync(db_session, lib_a, fake_redis)

    lib_b, _, _ = await make_file_library("bob", {"song.flac": _file_item(b"bob-bytes", "Song")})
    run_b = await _sync(db_session, lib_b, fake_redis)

    assert run_b.tracks_created == 1
    assert (await db_session.scalar(select(func.count()).select_from(Track))) == 2


@pytest.mark.asyncio
async def test_delete_library_keeps_shared_track(db_session, fake_redis, make_file_library, tmp_path):
    """Deleting one account's external library preserves the shared track."""
    from songhive.config.schema import StorageConfig
    from songhive.services.storage import StorageService
    from songhive.storage import get_storage

    lib_a, library_a, owner_a = await make_file_library("alice", {"a/song.flac": _file_item(b"same-bytes", "Song")})
    await _sync(db_session, lib_a, fake_redis)
    lib_b, library_b, owner_b = await make_file_library("bob", {"b/song.flac": _file_item(b"same-bytes", "Song")})
    await _sync(db_session, lib_b, fake_redis)
    track = (await db_session.execute(select(Track))).scalar_one()

    storage_config = StorageConfig(backend="local", local_path=tmp_path / "media")
    storage = StorageService(get_storage(storage_config), storage_config)

    await deletion.delete_external_library(db_session, storage, lib_b, user=owner_b)
    await db_session.flush()

    # The shared track survives with Alice's reference and membership.
    assert await db_session.get(Track, track.id) is not None
    assert (
        await db_session.scalar(
            select(func.count()).select_from(ExternalTrack).where(ExternalTrack.external_library_id == str(lib_b.id))
        )
    ) == 0
    ref_a = (
        await db_session.execute(select(ExternalTrack).where(ExternalTrack.external_library_id == str(lib_a.id)))
    ).scalar_one()
    assert ref_a.track_id == str(track.id)
    assert (
        await db_session.scalar(
            select(func.count()).select_from(LibraryTrack).where(LibraryTrack.library_id == str(library_b.id))
        )
    ) == 0
    assert (
        await db_session.scalar(
            select(func.count()).select_from(LibraryTrack).where(LibraryTrack.library_id == str(library_a.id))
        )
    ) == 1

    # Removing the last referencing library deletes the track.
    await deletion.delete_external_library(db_session, storage, lib_a, user=owner_a)
    await db_session.flush()
    assert await db_session.get(Track, track.id) is None


@pytest.mark.asyncio
async def test_delete_library_still_deletes_exclusive_tracks(db_session, fake_redis, make_file_library, tmp_path):
    """Tracks only the deleted library references are removed as before."""
    from songhive.config.schema import StorageConfig
    from songhive.services.storage import StorageService
    from songhive.storage import get_storage

    lib_a, _, _ = await make_file_library("alice", {"a/song.flac": _file_item(b"same-bytes", "Song")})
    await _sync(db_session, lib_a, fake_redis)
    lib_b, library_b, owner_b = await make_file_library(
        "bob",
        {
            "b/song.flac": _file_item(b"same-bytes", "Song"),
            "b/only-bob.flac": _file_item(b"bob-only-bytes", "Bob Exclusive"),
        },
    )
    await _sync(db_session, lib_b, fake_redis)

    assert (await db_session.scalar(select(func.count()).select_from(Track))) == 2

    storage_config = StorageConfig(backend="local", local_path=tmp_path / "media")
    storage = StorageService(get_storage(storage_config), storage_config)
    await deletion.delete_external_library(db_session, storage, lib_b, user=owner_b)
    await db_session.flush()

    tracks = (await db_session.execute(select(Track))).scalars().all()
    assert [t.title for t in tracks] == ["Song"]


@pytest.mark.asyncio
async def test_user_deletion_preserves_shared_track(db_session, fake_redis, make_file_library, tmp_path):
    """Recursively deleting a user keeps shared tracks other accounts still reference."""
    from songhive.config.schema import StorageConfig
    from songhive.services.storage import StorageService
    from songhive.storage import get_storage
    from songhive.users import manager

    lib_a, _, owner_a = await make_file_library(
        "alice",
        {
            "a/song.flac": _file_item(b"same-bytes", "Song"),
            "a/alice-only.flac": _file_item(b"alice-only-bytes", "Alice Exclusive"),
        },
    )
    await _sync(db_session, lib_a, fake_redis)
    lib_b, library_b, owner_b = await make_file_library("bob", {"b/song.flac": _file_item(b"same-bytes", "Song")})
    await _sync(db_session, lib_b, fake_redis)

    shared = (await db_session.execute(select(Track).where(Track.title == "Song"))).scalar_one()
    exclusive = (await db_session.execute(select(Track).where(Track.title == "Alice Exclusive"))).scalar_one()

    storage_config = StorageConfig(backend="local", local_path=tmp_path / "media")
    storage = StorageService(get_storage(storage_config), storage_config)

    await manager.delete_user(db_session, str(owner_a.id), recursive=True, storage=storage)
    await db_session.flush()

    # The exclusively-owned track is gone; the shared one survives ownerless
    # with Bob's reference and membership intact.
    assert await db_session.get(Track, exclusive.id) is None
    survivor = await db_session.get(Track, shared.id)
    assert survivor is not None
    assert survivor.owner_id is None
    ref_b = (
        await db_session.execute(select(ExternalTrack).where(ExternalTrack.external_library_id == str(lib_b.id)))
    ).scalar_one()
    assert ref_b.track_id == str(shared.id)
    assert ref_b.state == "active"
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(LibraryTrack)
            .where(
                LibraryTrack.library_id == str(library_b.id),
                LibraryTrack.track_id == str(shared.id),
            )
        )
    ) == 1
    # Bob can still access and list the shared track.
    assert await acl.can_access(db_session, owner_b, "track", str(shared.id))
    from songhive.services import music

    tracks, _ = await music.list_tracks(db_session, user=owner_b)
    assert [str(t.id) for t in tracks] == [str(shared.id)]


@pytest.mark.asyncio
async def test_sync_relinks_album_of_shared_track(db_session, fake_redis, make_entity_library):
    """A shared track whose album row went away gets it re-linked on the next sync."""
    lib_a, _, _ = await make_entity_library("fake-lazy", "alice", [_entity_track("t-1")])
    await _sync(db_session, lib_a, fake_redis)
    lib_b, _, _ = await make_entity_library("fake-lazy", "bob", [_entity_track("t-1")])
    await _sync(db_session, lib_b, fake_redis)
    track = (await db_session.execute(select(Track))).scalar_one()
    assert track.album_id is not None

    # The album row goes away (e.g. its owner was recursively deleted) while
    # the shared track survives via the other account's reference.
    await db_session.execute(delete(Album).where(Album.id == track.album_id))
    track.album_id = None
    await db_session.flush()

    run = await _sync(db_session, lib_b, fake_redis)
    await db_session.refresh(track)
    assert track.album_id is not None
    album = await db_session.get(Album, track.album_id)
    assert album is not None
    assert album.title == "Shared Album"
    assert album.artist.name == "Shared Artist"
    assert run.details["entities"].get("track_albums_healed") == 1

    # Healing is a no-op once the album is back.
    run = await _sync(db_session, lib_b, fake_redis)
    assert run.details["entities"].get("track_albums_healed", 0) == 0
