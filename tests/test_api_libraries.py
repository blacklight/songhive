"""
Tests for adding tracks, albums and artists to a library.
"""

import pytest
from sqlalchemy import select

from songhive.models._enums import Visibility
from songhive.models.album import Album
from songhive.models.artist import Artist
from songhive.models.audit_log import AuditLog
from songhive.models.external_library import ExternalLibrary
from songhive.models.library import Library
from songhive.models.library_track import LibraryTrack
from songhive.models.track import Track
from songhive.models.user import User


async def _make_artist(session, name: str = "Test Artist") -> Artist:
    """Create and persist a test artist."""
    artist = Artist(name=name)
    session.add(artist)
    await session.flush()
    return artist


async def _make_album(
    session,
    artist: Artist,
    title: str = "Test Album",
    owner: User | None = None,
    visibility: str = Visibility.PUBLIC.value,
) -> Album:
    """Create and persist a test album."""
    album = Album(
        title=title,
        artist_id=artist.id,
        owner_id=owner.id if owner is not None else None,
        visibility=visibility,
    )
    session.add(album)
    await session.flush()
    return album


async def _make_track(
    session,
    artist: Artist,
    album: Album | None = None,
    title: str = "Test Track",
    track_number: int | None = None,
    owner: User | None = None,
    visibility: str = Visibility.PUBLIC.value,
) -> Track:
    """Create and persist a test track."""
    track = Track(
        title=title,
        artist_id=artist.id,
        album_id=album.id if album is not None else None,
        track_number=track_number,
        owner_id=owner.id if owner is not None else None,
        visibility=visibility,
    )
    session.add(track)
    await session.flush()
    return track


async def _make_library(
    session,
    owner: User,
    visibility: str = Visibility.PUBLIC.value,
) -> Library:
    """Create and persist a test library."""
    library = Library(name="Test Library", owner_id=owner.id, visibility=visibility)
    session.add(library)
    await session.flush()
    return library


@pytest.mark.asyncio
async def test_add_track_to_library(client, regular_user, db_session, auth_headers):
    """A track can be added to a library by its owner."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(regular_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["added"] == 1
    assert data["track_ids"] == [str(track.id)]

    link = await db_session.scalar(
        select(LibraryTrack).where(
            LibraryTrack.library_id == library.id,
            LibraryTrack.track_id == str(track.id),
        )
    )
    assert link is not None
    assert link.added_by_id == regular_user.id


@pytest.mark.asyncio
async def test_add_album_to_library(client, regular_user, db_session, auth_headers):
    """Adding an album resolves to all of its accessible tracks."""
    artist = await _make_artist(db_session)
    album = await _make_album(db_session, artist, owner=regular_user)
    track_one = await _make_track(db_session, artist, album, title="Track One", track_number=1, owner=regular_user)
    track_two = await _make_track(db_session, artist, album, title="Track Two", track_number=2, owner=regular_user)
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(regular_user),
        json={"album_id": str(album.id)},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["added"] == 2
    assert set(data["track_ids"]) == {str(track_one.id), str(track_two.id)}


@pytest.mark.asyncio
async def test_add_artist_to_library(client, regular_user, db_session, auth_headers):
    """Adding an artist resolves to all of their accessible tracks."""
    artist = await _make_artist(db_session)
    track_one = await _make_track(db_session, artist, title="Track One", owner=regular_user)
    track_two = await _make_track(db_session, artist, title="Track Two", owner=regular_user)
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(regular_user),
        json={"artist_id": str(artist.id)},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["added"] == 2
    assert set(data["track_ids"]) == {str(track_one.id), str(track_two.id)}


@pytest.mark.asyncio
async def test_add_tracks_to_library_forbidden_for_non_owner(
    client, regular_user, other_user, db_session, auth_headers
):
    """A user that does not manage the library receives a 403."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(other_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_add_inaccessible_tracks_to_library_are_skipped(
    client, regular_user, other_user, db_session, auth_headers
):
    """Tracks the user cannot access are not added to the library."""
    artist = await _make_artist(db_session)
    album = await _make_album(db_session, artist, owner=regular_user)
    accessible = await _make_track(db_session, artist, album, title="Accessible", track_number=1, owner=regular_user)
    _ = await _make_track(
        db_session,
        artist,
        album,
        title="Inaccessible",
        track_number=2,
        owner=other_user,
        visibility=Visibility.PRIVATE.value,
    )
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(regular_user),
        json={"album_id": str(album.id)},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["added"] == 1
    assert data["track_ids"] == [str(accessible.id)]

    result = await db_session.execute(select(LibraryTrack.track_id).where(LibraryTrack.library_id == library.id))
    stored = set(result.scalars().all())
    assert stored == {accessible.id}


@pytest.mark.asyncio
async def test_add_tracks_to_library_creates_audit_log(client, regular_user, db_session, auth_headers):
    """Adding tracks writes a library_track.add AuditLog row."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/add",
        headers=auth_headers(regular_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 201

    log = await db_session.scalar(
        select(AuditLog)
        .where(
            AuditLog.action == "library_track.add",
            AuditLog.actor_id == regular_user.id,
            AuditLog.target_id == library.id,
        )
        .order_by(AuditLog.created_at.desc())
    )
    assert log is not None
    assert log.target_type == "library"
    assert log.details["count"] == 1
    assert log.details["track_ids"] == [str(track.id)]


@pytest.mark.asyncio
async def test_remove_track_from_library(client, regular_user, db_session, auth_headers):
    """A track can be removed from a library by its owner."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    db_session.add(LibraryTrack(library_id=library.id, track_id=track.id, added_by_id=regular_user.id))
    await db_session.flush()

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/remove",
        headers=auth_headers(regular_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["removed"] == 1
    assert data["track_ids"] == [str(track.id)]

    link = await db_session.scalar(
        select(LibraryTrack).where(
            LibraryTrack.library_id == library.id,
            LibraryTrack.track_id == str(track.id),
        )
    )
    assert link is None


@pytest.mark.asyncio
async def test_remove_tracks_from_library_preserves_input_order(client, regular_user, db_session, auth_headers):
    """Removing tracks from a library returns the IDs in the caller's input order."""
    artist = await _make_artist(db_session)
    track_one = await _make_track(db_session, artist, title="Track One", owner=regular_user)
    track_two = await _make_track(db_session, artist, title="Track Two", owner=regular_user)
    track_three = await _make_track(db_session, artist, title="Track Three", owner=regular_user)
    library = await _make_library(db_session, regular_user)

    db_session.add_all(
        [
            LibraryTrack(library_id=library.id, track_id=track_one.id, added_by_id=regular_user.id),
            LibraryTrack(library_id=library.id, track_id=track_two.id, added_by_id=regular_user.id),
            LibraryTrack(library_id=library.id, track_id=track_three.id, added_by_id=regular_user.id),
        ]
    )
    await db_session.flush()

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/remove",
        headers=auth_headers(regular_user),
        json={"track_ids": [str(track_three.id), str(track_one.id)]},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["track_ids"] == [str(track_three.id), str(track_one.id)]


@pytest.mark.asyncio
async def test_remove_tracks_from_library_forbidden_for_non_owner(
    client, regular_user, other_user, db_session, auth_headers
):
    """A user that does not manage the library cannot remove tracks."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    db_session.add(LibraryTrack(library_id=library.id, track_id=track.id, added_by_id=regular_user.id))
    await db_session.flush()

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/remove",
        headers=auth_headers(other_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_remove_tracks_from_library_creates_audit_log(client, regular_user, db_session, auth_headers):
    """Removing tracks writes a library_track.remove AuditLog row."""
    artist = await _make_artist(db_session)
    track = await _make_track(db_session, artist, owner=regular_user, visibility=Visibility.PUBLIC.value)
    library = await _make_library(db_session, regular_user)

    db_session.add(LibraryTrack(library_id=library.id, track_id=track.id, added_by_id=regular_user.id))
    await db_session.flush()

    response = client.post(
        f"/api/v1/libraries/{library.id}/tracks/remove",
        headers=auth_headers(regular_user),
        json={"track_ids": [str(track.id)]},
    )

    assert response.status_code == 200

    log = await db_session.scalar(
        select(AuditLog)
        .where(
            AuditLog.action == "library_track.remove",
            AuditLog.actor_id == regular_user.id,
            AuditLog.target_id == library.id,
        )
        .order_by(AuditLog.created_at.desc())
    )
    assert log is not None
    assert log.target_type == "library"
    assert log.details["count"] == 1
    assert log.details["track_ids"] == [str(track.id)]


async def _make_external_library(
    session,
    owner: User,
    scope: str = "user",
    include_in_index: bool = False,
    visibility: str = Visibility.PUBLIC.value,
) -> tuple[Library, ExternalLibrary]:
    """Create a library with an attached ExternalLibrary row."""
    library = Library(name="External Library", owner_id=owner.id, visibility=visibility)
    session.add(library)
    await session.flush()
    external = ExternalLibrary(
        library_id=str(library.id),
        provider_type="fake",
        scope=scope,
        include_in_library_index=include_in_index,
        capabilities={"write_tags": True},
        created_by_id=owner.id,
    )
    session.add(external)
    await session.flush()
    return library, external


@pytest.mark.asyncio
async def test_libraries_exclude_private_user_external_libraries(client, regular_user, db_session, auth_headers):
    """GET /libraries omits private user-scoped external libraries."""
    library, _ = await _make_external_library(
        db_session, regular_user, scope="user", visibility=Visibility.PRIVATE.value
    )

    response = client.get("/api/v1/libraries", headers=auth_headers(regular_user))
    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(library.id) not in ids


@pytest.mark.asyncio
async def test_libraries_include_local_user_external_libraries(client, regular_user, db_session, auth_headers):
    """A local user-scoped external library is listed for other authenticated users."""
    library, _ = await _make_external_library(db_session, regular_user, scope="user", visibility=Visibility.LOCAL.value)

    # The owner sees it.
    response = client.get("/api/v1/libraries", headers=auth_headers(regular_user))
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert str(library.id) in ids

    # Another authenticated user sees it too (family-instance sharing).
    other = User(
        username="other-lib-user",
        email="other-lib-user@example.com",
        password_hash="x" * 60,
        role="user",
        is_active=True,
    )
    db_session.add(other)
    await db_session.commit()
    other_headers = auth_headers(other)
    response = client.get("/api/v1/libraries", headers=other_headers)
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert str(library.id) in ids

    # Anonymous requesters do not see local libraries.
    response = client.get("/api/v1/libraries")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert str(library.id) not in ids


@pytest.mark.asyncio
async def test_libraries_include_public_user_external_libraries(client, regular_user, db_session, auth_headers):
    """A public user-scoped external library is listed for everyone."""
    library, _ = await _make_external_library(
        db_session, regular_user, scope="user", visibility=Visibility.PUBLIC.value
    )

    response = client.get("/api/v1/libraries")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert str(library.id) in ids


@pytest.mark.asyncio
async def test_libraries_exclude_admin_external_libraries_not_indexed(
    client, admin_user, regular_user, db_session, auth_headers
):
    """GET /libraries omits admin-scoped external libraries not included in the index."""
    library, _ = await _make_external_library(db_session, admin_user, scope="admin", include_in_index=False)

    response = client.get("/api/v1/libraries", headers=auth_headers(regular_user))
    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(library.id) not in ids

    # Admin also sees it excluded from the default view.
    response = client.get("/api/v1/libraries", headers=auth_headers(admin_user))
    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(library.id) not in ids


@pytest.mark.asyncio
async def test_libraries_include_admin_external_libraries_in_index(client, admin_user, db_session, auth_headers):
    """GET /libraries includes admin-scoped external libraries opted into the index."""
    library, _ = await _make_external_library(db_session, admin_user, scope="admin", include_in_index=True)

    response = client.get("/api/v1/libraries", headers=auth_headers(admin_user))
    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(library.id) in ids


@pytest.mark.asyncio
async def test_libraries_include_external_requires_admin(client, regular_user, auth_headers):
    """Non-admins cannot request the moderation view with include_external=true."""
    response = client.get("/api/v1/libraries", params={"include_external": "true"}, headers=auth_headers(regular_user))
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_libraries_include_external_admin_returns_all(client, admin_user, regular_user, db_session, auth_headers):
    """Admins can request include_external=true to see all external libraries."""
    user_lib, _ = await _make_external_library(db_session, regular_user, scope="user")
    admin_lib, _ = await _make_external_library(db_session, admin_user, scope="admin", include_in_index=False)

    response = client.get("/api/v1/libraries", params={"include_external": "true"}, headers=auth_headers(admin_user))
    assert response.status_code == 200
    data = response.json()
    ids = {item["id"] for item in data}
    assert str(user_lib.id) in ids
    assert str(admin_lib.id) in ids


@pytest.mark.asyncio
async def test_list_libraries_filters_by_query(client, regular_user, db_session, auth_headers):
    """Library list supports filtering by name and description."""
    library = Library(
        name="Sunny Files",
        description="Sunny vibes files",
        owner_id=regular_user.id,
        visibility=Visibility.PUBLIC.value,
    )
    other = Library(
        name="Rainy Files",
        description="Rainy day files",
        owner_id=regular_user.id,
        visibility=Visibility.PUBLIC.value,
    )
    db_session.add(library)
    db_session.add(other)
    await db_session.commit()

    response = client.get(
        "/api/v1/libraries",
        params={"q": "sunny"},
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["name"] == "Sunny Files"
    assert response.headers["X-Total-Count"] == "1"
