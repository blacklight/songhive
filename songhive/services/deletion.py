"""
Cascade deletion service for media entities.

This module provides reusable helpers for deleting tracks, file uploads,
albums, artists, playlists, and libraries while cleaning up dependent rows,
storage files, and share/report metadata.  It does not perform HTTP or
permission checks; callers are responsible for those at the route layer.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..federation import doc_cache
from ..models._enums import Visibility
from ..models.activity import Activity, ActivityTarget
from ..models.album import Album
from ..models.artist import Artist
from ..models.artist_credit import ArtistCredit
from ..models.collection_item import CollectionItem
from ..models.external_item import ExternalItem
from ..models.external_library import ExternalLibrary
from ..models.external_sync_run import ExternalSyncRun
from ..models.external_track import ExternalTrack
from ..models.favorite import Favorite
from ..models.history import ListeningHistory
from ..models.library import Library
from ..models.library_track import LibraryTrack
from ..models.playlist import Playlist, PlaylistTrack
from ..models.report import Report
from ..models.share_grant import ShareGrant
from ..models.share_token import ShareToken
from ..models.stored_file import StoredFile
from ..models.track import Track
from ..models.transcoded_file import TranscodedFile
from ..models.upload import Upload
from ..models.user import User
from ..services import notifications as notifications_service
from ..services.acl import can_manage, get_item_plural
from ..services.auth import get_user_by_id
from ..services.storage import StorageService

logger = logging.getLogger(__name__)


class DeletionError(ValueError):
    """Raised when a deletion cannot be completed."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class UnpublishInfo:
    """Information needed to enqueue a federation unpublish for a deleted track."""

    track_id: str
    title: str
    artist_id: Optional[str]
    owner_id: Optional[str]
    federation_object_id: Optional[str]
    track: Track
    artist: Optional[Artist]
    owner: Optional[User]


@dataclass
class ActivityUnpublishInfo:
    """Information needed to enqueue a federation ``Delete(Tombstone)`` for a
    retracted local activity."""

    activity_id: str
    source_id: str
    actor_url: str
    inboxes: List[str]


@dataclass
class DeletionResult:
    """Result of a cascade delete operation."""

    unpublish: List[UnpublishInfo] = field(default_factory=list)
    deleted_track_ids: List[str] = field(default_factory=list)
    deleted_file_ids: List[str] = field(default_factory=list)
    deleted_album_ids: List[str] = field(default_factory=list)
    deleted_artist_ids: List[str] = field(default_factory=list)
    deleted_playlist_ids: List[str] = field(default_factory=list)
    deleted_library_ids: List[str] = field(default_factory=list)


async def _count_stored_file_references(session: AsyncSession, stored_file_id: str) -> int:
    """Return the number of rows referencing ``stored_file_id``."""
    audio_refs = await session.scalar(select(func.count(Track.id)).where(Track.audio_file_id == stored_file_id))
    track_image_refs = await session.scalar(select(func.count(Track.id)).where(Track.image_file_id == stored_file_id))
    upload_refs = await session.scalar(select(func.count(Upload.id)).where(Upload.stored_file_id == stored_file_id))
    album_refs = await session.scalar(select(func.count(Album.id)).where(Album.cover_file_id == stored_file_id))
    artist_image_refs = await session.scalar(
        select(func.count(Artist.id)).where(Artist.image_file_id == stored_file_id)
    )
    artist_cover_refs = await session.scalar(
        select(func.count(Artist.id)).where(Artist.cover_file_id == stored_file_id)
    )
    library_image_refs = await session.scalar(
        select(func.count(Library.id)).where(Library.image_file_id == stored_file_id)
    )
    library_cover_refs = await session.scalar(
        select(func.count(Library.id)).where(Library.cover_file_id == stored_file_id)
    )
    playlist_image_refs = await session.scalar(
        select(func.count(Playlist.id)).where(Playlist.image_file_id == stored_file_id)
    )
    playlist_cover_refs = await session.scalar(
        select(func.count(Playlist.id)).where(Playlist.cover_file_id == stored_file_id)
    )
    transcoded_refs = await session.scalar(
        select(func.count(TranscodedFile.id)).where(TranscodedFile.stored_file_id == stored_file_id)
    )
    return sum(
        [
            audio_refs or 0,
            track_image_refs or 0,
            upload_refs or 0,
            album_refs or 0,
            artist_image_refs or 0,
            artist_cover_refs or 0,
            library_image_refs or 0,
            library_cover_refs or 0,
            playlist_image_refs or 0,
            playlist_cover_refs or 0,
            transcoded_refs or 0,
        ]
    )


async def _maybe_delete_stored_file(
    session: AsyncSession,
    storage: StorageService,
    stored_file: Optional[StoredFile],
) -> bool:
    """Delete a stored file's backing object and row if it is no longer referenced.

    The row is re-loaded with ``SELECT ... FOR UPDATE`` so concurrent writers
    (e.g. an audio import creating a new reference) block until the delete
    commits, preventing a race between the reference count and storage removal.

    This assumes duplicate uploads still create a new ``StoredFile`` row rather
    than sharing an existing one, which keeps reference counting tied to a
    single row's lifecycle.
    """
    if stored_file is None:
        return False

    result = await session.execute(select(StoredFile).where(StoredFile.id == stored_file.id).with_for_update())
    fresh = result.scalar_one_or_none()
    if fresh is None:
        return False

    refs = await _count_stored_file_references(session, str(fresh.id))
    if refs > 0:
        return False

    try:
        await storage.delete_file(fresh)
    except Exception:
        logger.exception(
            "Failed to delete stored file %s from %s backend (path: %s); keeping database row for retry",
            fresh.id,
            fresh.storage_backend,
            fresh.storage_path,
        )
        return False

    await session.execute(delete(StoredFile).where(StoredFile.id == fresh.id))
    return True


async def _track_unpublish_info(session: AsyncSession, track: Track) -> Optional[UnpublishInfo]:
    artist = track.artist
    if track.visibility != Visibility.PUBLIC.value or artist is None or not track.owner_id:
        return None
    owner = await get_user_by_id(session, track.owner_id)
    if owner is None:
        return None
    return UnpublishInfo(
        track_id=str(track.id),
        title=track.title,
        artist_id=track.artist_id,
        owner_id=track.owner_id,
        federation_object_id=track.federation_object_id,
        track=track,
        artist=artist,
        owner=owner,
    )


async def _delete_transcoded_files(session: AsyncSession, storage: StorageService, track_id) -> None:
    """Delete transcoded variants and their stored files."""
    transcoded_result = await session.execute(
        select(TranscodedFile)
        .options(selectinload(TranscodedFile.stored_file))
        .where(TranscodedFile.track_id == track_id)
    )
    for tf in transcoded_result.scalars().all():
        await session.execute(delete(TranscodedFile).where(TranscodedFile.id == tf.id))
        if tf.stored_file is not None:
            await _maybe_delete_stored_file(session, storage, tf.stored_file)


async def _delete_track_dependents(
    session: AsyncSession,
    storage: StorageService,
    track: Track,
    delete_audio_file: bool,
) -> Optional[UnpublishInfo]:
    """Delete all rows that depend on ``track`` and optionally its audio file."""
    unpublish = await _track_unpublish_info(session, track)

    # Transcoded variants reference both the track and their own stored files.
    await _delete_transcoded_files(session, storage, track.id)

    await session.execute(delete(Upload).where(Upload.track_id == track.id))
    await session.execute(delete(PlaylistTrack).where(PlaylistTrack.track_id == track.id))
    await session.execute(delete(LibraryTrack).where(LibraryTrack.track_id == track.id))
    await session.execute(delete(Favorite).where(Favorite.track_id == track.id))
    await session.execute(delete(ListeningHistory).where(ListeningHistory.track_id == track.id))
    await session.execute(
        delete(CollectionItem).where(CollectionItem.item_type == "track", CollectionItem.item_id == track.id)
    )
    await session.execute(delete(ShareGrant).where(ShareGrant.item_type == "track", ShareGrant.item_id == track.id))
    await session.execute(delete(ShareToken).where(ShareToken.item_type == "track", ShareToken.item_id == track.id))
    await session.execute(delete(Report).where(Report.target_type == "track", Report.target_id == track.id))
    await cascade_delete_entity(session, "track", str(track.id))

    await session.execute(delete(Track).where(Track.id == track.id))

    if delete_audio_file and track.audio_file is not None:
        await _maybe_delete_stored_file(session, storage, track.audio_file)

    await cleanup_empty_artist_and_album(
        session,
        storage,
        str(track.artist_id) if track.artist_id is not None else None,
        str(track.album_id) if track.album_id is not None else None,
    )

    return unpublish


async def delete_track(
    session: AsyncSession,
    storage: StorageService,
    track_id: str,
    *,
    delete_audio_file: bool = True,
) -> Optional[UnpublishInfo]:
    """Delete a single track and its associated uploads/entries."""
    result = await session.execute(
        select(Track).options(selectinload(Track.artist), selectinload(Track.audio_file)).where(Track.id == track_id)
    )
    track = result.scalar_one_or_none()
    if track is None:
        raise DeletionError("Track not found", 404)

    return await _delete_track_dependents(session, storage, track, delete_audio_file=delete_audio_file)


async def delete_tracks_bulk(
    session: AsyncSession,
    storage: StorageService,
    track_ids: List[str],
    *,
    user: Optional[User] = None,
    check_manage: bool = True,
) -> tuple[List[UnpublishInfo], List[str]]:
    """Delete several tracks after pre-checking existence and manageability.

    This prevents partial deletes: if any track does not exist or cannot be
    managed by the caller, no rows are changed and a ``DeletionError`` is
    raised before the first track is removed. Pass ``check_manage=False``
    for internal callers that already authorized the operation at a higher
    level (e.g. external-library deletion, where exclusively referenced
    tracks belong to the library being removed).
    """
    result = await session.execute(
        select(Track).options(selectinload(Track.artist), selectinload(Track.audio_file)).where(Track.id.in_(track_ids))
    )
    track_map = {str(track.id): track for track in result.scalars().all()}

    tracks: List[Track] = []
    for track_id in track_ids:
        track = track_map.get(track_id)
        if track is None:
            raise DeletionError("Track not found", 404)
        if check_manage and not await can_manage(session, user, "track", track_id):
            raise DeletionError("Cannot delete track", 403)
        tracks.append(track)

    unpublish: List[UnpublishInfo] = []
    deleted: List[str] = []
    for track in tracks:
        info = await _delete_track_dependents(session, storage, track, delete_audio_file=True)
        deleted.append(str(track.id))
        if info is not None:
            unpublish.append(info)

    return unpublish, deleted


async def delete_stored_file(
    session: AsyncSession,
    storage: StorageService,
    file_id: str,
) -> List[UnpublishInfo]:
    """Delete a stored file and any tracks/uploads that depend on it."""
    stored = await session.get(StoredFile, file_id)
    if stored is None:
        raise DeletionError("File not found", 404)

    unpublish: List[UnpublishInfo] = []

    # Tracks that use this file as their audio source must be removed first.
    track_result = await session.execute(select(Track.id).where(Track.audio_file_id == file_id))
    for row in track_result.scalars().all():
        info = await delete_track(session, storage, str(row), delete_audio_file=False)
        if info is not None:
            unpublish.append(info)

    # Orphan uploads that point directly at this file but have no track.
    await session.execute(delete(Upload).where(Upload.stored_file_id == file_id))

    # Remove non-audio uses of the file (cover art, images).
    await session.execute(update(Album).where(Album.cover_file_id == file_id).values(cover_file_id=None))
    await session.execute(update(Artist).where(Artist.image_file_id == file_id).values(image_file_id=None))
    await session.execute(update(Artist).where(Artist.cover_file_id == file_id).values(cover_file_id=None))
    await session.execute(update(Library).where(Library.image_file_id == file_id).values(image_file_id=None))
    await session.execute(update(Library).where(Library.cover_file_id == file_id).values(cover_file_id=None))
    await session.execute(update(Playlist).where(Playlist.image_file_id == file_id).values(image_file_id=None))
    await session.execute(update(Playlist).where(Playlist.cover_file_id == file_id).values(cover_file_id=None))
    await session.execute(update(Track).where(Track.image_file_id == file_id).values(image_file_id=None))

    await session.execute(delete(ShareGrant).where(ShareGrant.item_type == "file", ShareGrant.item_id == file_id))
    await session.execute(delete(ShareToken).where(ShareToken.item_type == "file", ShareToken.item_id == file_id))
    await session.execute(delete(Report).where(Report.target_type == "file", Report.target_id == file_id))
    await _retract_entity_notifications(session, "file", file_id)

    await _maybe_delete_stored_file(session, storage, stored)
    return unpublish


async def delete_album(
    session: AsyncSession,
    storage: StorageService,
    album_id: str,
    *,
    recursive: bool = True,
    user: Optional[User] = None,
    is_admin: bool = False,
) -> DeletionResult:
    """Delete an album, optionally removing the tracks that belong to it."""
    result = await session.execute(
        select(Album).options(selectinload(Album.artist), selectinload(Album.cover_file)).where(Album.id == album_id)
    )
    album = result.scalar_one_or_none()
    if album is None:
        raise DeletionError("Album not found", 404)

    deletion = DeletionResult()
    deletion.deleted_album_ids.append(str(album.id))

    track_rows = list((await session.execute(select(Track.id, Track.owner_id).where(Track.album_id == album_id))).all())
    track_ids = [str(row[0]) for row in track_rows]

    if recursive:
        to_delete = []
        to_nullify = []
        for track_id, owner_id in track_rows:
            if is_admin or (user is not None and user.id == owner_id):
                to_delete.append(str(track_id))
            else:
                to_nullify.append(str(track_id))

        if to_nullify:
            await session.execute(update(Track).where(Track.id.in_(to_nullify)).values(album_id=None))

        for track_id in to_delete:
            info = await delete_track(session, storage, track_id)
            deletion.deleted_track_ids.append(track_id)
            if info is not None:
                deletion.unpublish.append(info)
    else:
        # Keep the tracks but remove the album reference.
        if track_ids:
            await session.execute(update(Track).where(Track.id.in_(track_ids)).values(album_id=None))

    await session.execute(
        delete(CollectionItem).where(CollectionItem.item_type == "album", CollectionItem.item_id == album.id)
    )
    await session.execute(delete(ShareGrant).where(ShareGrant.item_type == "album", ShareGrant.item_id == album.id))
    await session.execute(delete(ShareToken).where(ShareToken.item_type == "album", ShareToken.item_id == album.id))
    await session.execute(delete(Report).where(Report.target_type == "album", Report.target_id == album.id))
    await cascade_delete_entity(session, "album", str(album.id))
    await session.execute(delete(Album).where(Album.id == album.id))

    if album.cover_file is not None:
        await _maybe_delete_stored_file(session, storage, album.cover_file)

    # Drop the cached dereference documents for the album itself and the
    # tracks whose membership changed, deferred to the caller's commit.
    # Deleted tracks are covered by ``delete_track``; this also catches the
    # tracks that merely lost their album reference.
    doc_cache.invalidate_keys(("album", str(album.id)), session=session)
    for track_id in track_ids:
        doc_cache.invalidate_track(track_id, session=session)

    return deletion


async def delete_artist(
    session: AsyncSession,
    storage: StorageService,
    artist_id: str,
    *,
    recursive: bool = False,
    user: Optional[User] = None,
    is_admin: bool = False,
) -> DeletionResult:
    """Delete an artist.  Non-recursive deletion only succeeds for empty artists."""
    result = await session.execute(
        select(Artist).options(selectinload(Artist.image_file)).where(Artist.id == artist_id)
    )
    artist = result.scalar_one_or_none()
    if artist is None:
        raise DeletionError("Artist not found", 404)

    track_count = await session.scalar(select(func.count(Track.id)).where(Track.artist_id == artist_id))
    album_count = await session.scalar(select(func.count(Album.id)).where(Album.artist_id == artist_id))
    # Extra (non-primary) credits also keep the artist "associated" — the
    # FK cascade would otherwise silently drop still-linked credits.
    credit_count = await session.scalar(select(func.count(ArtistCredit.id)).where(ArtistCredit.artist_id == artist_id))
    if not recursive and (track_count or album_count or credit_count):
        raise DeletionError("Artist has associated tracks or albums", 409)

    deletion = DeletionResult()
    deletion.deleted_artist_ids.append(str(artist.id))

    if recursive:
        await _cascade_delete_artist_content(session, storage, artist_id, deletion, user, is_admin)

    await session.execute(
        delete(CollectionItem).where(CollectionItem.item_type == "artist", CollectionItem.item_id == artist.id)
    )
    await session.execute(delete(ShareGrant).where(ShareGrant.item_type == "artist", ShareGrant.item_id == artist.id))
    await session.execute(delete(ShareToken).where(ShareToken.item_type == "artist", ShareToken.item_id == artist.id))
    await session.execute(delete(Report).where(Report.target_type == "artist", Report.target_id == artist.id))
    await cascade_delete_entity(session, "artist", str(artist.id))
    await session.execute(delete(Artist).where(Artist.id == artist.id))

    if artist.image_file is not None:
        await _maybe_delete_stored_file(session, storage, artist.image_file)

    doc_cache.invalidate_keys(("artist", str(artist.id)), session=session)

    return deletion


async def _assert_artist_tracks_manageable(
    session: AsyncSession,
    artist_id,
    user: Optional[User],
) -> None:
    """Pre-check all tracks are manageable before deleting anything.

    Prevents a partial cascade where some tracks are deleted before the
    loop raises on a track owned by another user.
    """
    if user is None:
        raise DeletionError("Cannot delete artist without a managing user", 403)
    all_track_rows = list(
        (await session.execute(select(Track.id, Track.owner_id).where(Track.artist_id == artist_id))).all()
    )
    for _, owner_id in all_track_rows:
        if str(owner_id) != str(user.id):
            raise DeletionError("Cannot delete artist with tracks owned by another user", 403)


async def _cascade_delete_artist_content(
    session: AsyncSession,
    storage: StorageService,
    artist_id,
    deletion: DeletionResult,
    user: Optional[User],
    is_admin: bool,
) -> None:
    if not is_admin:
        await _assert_artist_tracks_manageable(session, artist_id, user)

    # Albums must be deleted first because they hold a non-nullable artist FK.
    album_ids = list((await session.execute(select(Album.id).where(Album.artist_id == artist_id))).scalars().all())
    for album_id in album_ids:
        album_deletion = await delete_album(
            session,
            storage,
            str(album_id),
            recursive=True,
            user=user,
            is_admin=is_admin,
        )
        deletion.deleted_album_ids.extend(album_deletion.deleted_album_ids)
        deletion.deleted_track_ids.extend(album_deletion.deleted_track_ids)
        deletion.unpublish.extend(album_deletion.unpublish)

    # Any remaining tracks that were not part of an album.
    track_rows = list(
        (await session.execute(select(Track.id, Track.owner_id).where(Track.artist_id == artist_id))).all()
    )
    for track_id, owner_id in track_rows:
        if is_admin or (user is not None and str(user.id) == str(owner_id)):
            info = await delete_track(session, storage, str(track_id))
            deletion.deleted_track_ids.append(str(track_id))
            if info is not None:
                deletion.unpublish.append(info)
        else:
            # Defensive guard: the pre-check above should prevent this path.
            raise DeletionError("Cannot delete track owned by another user", 403)


async def delete_playlist(
    session: AsyncSession,
    storage: StorageService,
    playlist_id: str,
    *,
    recursive: bool = False,
    user: Optional[User] = None,
    is_admin: bool = False,
) -> DeletionResult:
    """Delete a playlist and, optionally, the tracks it contains."""
    playlist = await session.get(Playlist, playlist_id)
    if playlist is None:
        raise DeletionError("Playlist not found", 404)

    deletion = DeletionResult()
    deletion.deleted_playlist_ids.append(str(playlist.id))

    if recursive:
        track_ids = list(
            (
                await session.execute(
                    select(PlaylistTrack.track_id)
                    .distinct()
                    .where(
                        PlaylistTrack.playlist_id == playlist_id,
                        PlaylistTrack.track_id.isnot(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for track_id in track_ids:
            track = await session.get(Track, track_id)
            if track is None:
                continue
            if is_admin or (user is not None and user.id == track.owner_id):
                info = await delete_track(session, storage, str(track_id))
                deletion.deleted_track_ids.append(str(track_id))
                if info is not None:
                    deletion.unpublish.append(info)
            # Unmanageable tracks are simply removed from the playlist below.

    await session.execute(delete(PlaylistTrack).where(PlaylistTrack.playlist_id == playlist_id))
    await session.execute(
        delete(CollectionItem).where(CollectionItem.item_type == "playlist", CollectionItem.item_id == playlist.id)
    )
    await session.execute(
        delete(ShareGrant).where(ShareGrant.item_type == "playlist", ShareGrant.item_id == playlist.id)
    )
    await session.execute(
        delete(ShareToken).where(ShareToken.item_type == "playlist", ShareToken.item_id == playlist.id)
    )
    await session.execute(delete(Report).where(Report.target_type == "playlist", Report.target_id == playlist.id))
    await cascade_delete_entity(session, "playlist", str(playlist.id))
    await session.execute(delete(Playlist).where(Playlist.id == playlist.id))

    return deletion


async def delete_library(
    session: AsyncSession,
    storage: StorageService,
    library_id: str,
    *,
    recursive: bool = False,
    user: Optional[User] = None,
    is_admin: bool = False,
) -> DeletionResult:
    """Delete a library and, optionally, all tracks it contains."""
    library = await session.get(Library, library_id)
    if library is None:
        raise DeletionError("Library not found", 404)

    deletion = DeletionResult()
    deletion.deleted_library_ids.append(str(library.id))

    if recursive:
        track_ids = list(
            (
                await session.execute(
                    select(LibraryTrack.track_id).distinct().where(LibraryTrack.library_id == library_id)
                )
            )
            .scalars()
            .all()
        )
        for track_id in track_ids:
            track = await session.get(Track, track_id)
            if track is None:
                continue
            if is_admin or (user is not None and user.id == track.owner_id):
                info = await delete_track(session, storage, str(track_id))
                deletion.deleted_track_ids.append(str(track_id))
                if info is not None:
                    deletion.unpublish.append(info)

    await session.execute(delete(LibraryTrack).where(LibraryTrack.library_id == library_id))
    await session.execute(
        delete(CollectionItem).where(CollectionItem.item_type == "library", CollectionItem.item_id == library.id)
    )
    await session.execute(delete(ShareGrant).where(ShareGrant.item_type == "library", ShareGrant.item_id == library.id))
    await session.execute(delete(ShareToken).where(ShareToken.item_type == "library", ShareToken.item_id == library.id))
    await session.execute(delete(Report).where(Report.target_type == "library", Report.target_id == library.id))
    await cascade_delete_entity(session, "library", str(library.id))
    await session.execute(delete(Library).where(Library.id == library.id))

    # Drop the library's cached dereference documents (all pages plus its
    # followers collection), deferred to the caller's commit.
    doc_cache.invalidate_prefix(("lib", str(library.id)), ("libfol", str(library.id)), session=session)

    return deletion


async def _externally_shared_track_ids(
    session: AsyncSession,
    track_ids: List[str],
    exclude_library_ids: set,
) -> set:
    """Return the subset of ``track_ids`` actively referenced by other external libraries.

    Cross-library deduplication means one ``Track`` can carry references from
    several libraries (entity-backed ``ExternalItem`` rows or file-backed
    ``ExternalTrack`` rows). Such tracks must survive the deletion of one
    library (or of the user owning some libraries) while any other library's
    active reference remains. ``exclude_library_ids`` lists the external
    libraries whose references do not count (the ones going away).
    """
    if not track_ids:
        return set()
    shared: set = set()
    result = await session.execute(
        select(ExternalTrack.track_id).where(
            ExternalTrack.track_id.in_(track_ids),
            ExternalTrack.external_library_id.not_in(exclude_library_ids),
            ExternalTrack.state == "active",
        )
    )
    shared.update(str(row) for row in result.scalars().all() if row is not None)
    result = await session.execute(
        select(ExternalItem.track_id).where(
            ExternalItem.track_id.in_(track_ids),
            ExternalItem.kind == "track",
            ExternalItem.external_library_id.not_in(exclude_library_ids),
            ExternalItem.state == "active",
        )
    )
    shared.update(str(row) for row in result.scalars().all() if row is not None)
    return shared


async def delete_external_library(
    session: AsyncSession,
    storage: StorageService,
    external_library: ExternalLibrary,
    *,
    user: Optional[User] = None,
    is_admin: bool = False,
) -> DeletionResult:
    """Delete an external library and all tracks it contributed.

    The linked Songhive tracks are removed first so their dependent rows
    (playlist entries, library associations) and any empty albums/artists are
    cleaned up. Tracks that another library still actively references
    (cross-library deduplication) are kept — only this library's membership
    rows are dropped. ``ExternalSyncRun`` and ``ExternalTrack`` rows are then
    removed explicitly for databases that do not enforce ON DELETE CASCADE
    (e.g. test SQLite). The underlying ``Library`` is deleted only when it
    contains no remaining tracks, preserving existing libraries that were
    attached to the external library.
    """
    external_library_id = str(external_library.id)
    library_id = str(external_library.library_id)

    # Delete all Songhive tracks that were imported through this external
    # library (file-backed via ``ExternalTrack``, entity-backed via
    # ``ExternalItem``). This removes playlist entries, library associations,
    # and empty albums/artists through the existing track deletion helper.
    track_result = await session.execute(
        select(ExternalTrack.track_id)
        .where(ExternalTrack.external_library_id == external_library_id)
        .where(ExternalTrack.track_id.is_not(None))
        .union(
            select(ExternalItem.track_id)
            .where(ExternalItem.external_library_id == external_library_id)
            .where(ExternalItem.kind == "track")
            .where(ExternalItem.track_id.is_not(None))
        )
    )
    track_ids = [str(row[0]) for row in track_result.all()]

    unpublish: List[UnpublishInfo] = []
    if track_ids:
        shared_ids = await _externally_shared_track_ids(session, track_ids, {external_library_id})
        exclusive_ids = [track_id for track_id in track_ids if track_id not in shared_ids]
        if shared_ids:
            # Shared tracks survive: another library still actively
            # references them. Only this library's membership rows go away.
            await session.execute(
                delete(LibraryTrack).where(
                    LibraryTrack.library_id == library_id,
                    LibraryTrack.track_id.in_(shared_ids),
                )
            )
        if exclusive_ids:
            ups, _ = await delete_tracks_bulk(
                session,
                storage,
                exclusive_ids,
                user=user,
                check_manage=False,
            )
            unpublish.extend(ups)

    # Provider-owned playlists disappear with the library.
    playlist_result = await session.execute(
        select(ExternalItem.playlist_id)
        .where(ExternalItem.external_library_id == external_library_id)
        .where(ExternalItem.kind == "playlist")
        .where(ExternalItem.playlist_id.is_not(None))
    )
    for playlist_id in {str(row[0]) for row in playlist_result.all()}:
        playlist = await session.get(Playlist, playlist_id)
        if playlist is not None:
            await session.execute(delete(PlaylistTrack).where(PlaylistTrack.playlist_id == playlist_id))
            await session.delete(playlist)

    # Explicitly remove external-library rows for databases without FK cascade.
    await session.execute(delete(ExternalSyncRun).where(ExternalSyncRun.external_library_id == external_library_id))
    await session.execute(delete(ExternalTrack).where(ExternalTrack.external_library_id == external_library_id))
    await session.execute(delete(ExternalItem).where(ExternalItem.external_library_id == external_library_id))
    await session.execute(delete(ExternalLibrary).where(ExternalLibrary.id == external_library_id))

    # Only delete the underlying library if it is now empty, so an external
    # library attached to an existing library does not destroy unrelated tracks.
    remaining = await session.scalar(
        select(func.count(LibraryTrack.track_id)).where(LibraryTrack.library_id == library_id)
    )
    result = DeletionResult(unpublish=unpublish)
    if remaining == 0:
        lib_result = await delete_library(session, storage, library_id, recursive=False, user=user, is_admin=is_admin)
        result.deleted_library_ids.extend(lib_result.deleted_library_ids)
    return result


async def _delete_empty_album(session: AsyncSession, storage: StorageService, album_id: Optional[str]) -> None:
    """Delete an album if no tracks reference it."""
    if album_id is None:
        return

    track_count = await session.scalar(select(func.count(Track.id)).where(Track.album_id == album_id))
    if track_count:
        return

    album = await session.get(Album, album_id)
    if album is None:
        return

    await delete_album(session, storage, str(album.id), recursive=False, is_admin=True)


async def _delete_empty_artist(session: AsyncSession, storage: StorageService, artist_id: Optional[str]) -> None:
    """Delete an artist (and any empty albums it owns) if it has no tracks."""
    if artist_id is None:
        return

    track_count = await session.scalar(select(func.count(Track.id)).where(Track.artist_id == artist_id))
    if track_count:
        return

    # Extra (non-primary) credits reference artists without going through
    # ``Track.artist_id`` — an artist still credited somewhere is not
    # empty.
    credit_count = await session.scalar(select(func.count(ArtistCredit.id)).where(ArtistCredit.artist_id == artist_id))
    if credit_count:
        return

    album_ids = list((await session.execute(select(Album.id).where(Album.artist_id == artist_id))).scalars().all())
    for album_id in album_ids:
        await _delete_empty_album(session, storage, str(album_id))

    album_count = await session.scalar(select(func.count(Album.id)).where(Album.artist_id == artist_id))
    if album_count:
        return

    artist = await session.get(Artist, artist_id)
    if artist is None:
        return

    await delete_artist(session, storage, str(artist.id), recursive=False, is_admin=True)


async def cleanup_empty_artist_and_album(
    session: AsyncSession,
    storage: StorageService,
    artist_id: Optional[str],
    album_id: Optional[str] = None,
) -> None:
    """Remove an artist/album from the database once it no longer has tracks."""
    if album_id is not None:
        await _delete_empty_album(session, storage, album_id)
    if artist_id is not None:
        await _delete_empty_artist(session, storage, artist_id)


async def get_activity_unpublish_info(session: AsyncSession, activity: Activity) -> ActivityUnpublishInfo:
    """Collect the fan-out information for an activity.

    The inbox list is derived from the activity's delivery targets that were
    successfully sent; pending, failed, and skipped targets are excluded.
    """
    result = await session.execute(
        select(ActivityTarget.inbox_url).where(
            ActivityTarget.activity_id == activity.id,
            ActivityTarget.state == "sent",
        )
    )
    return ActivityUnpublishInfo(
        activity_id=str(activity.id),
        source_id=activity.source_id,
        actor_url=activity.source_actor,
        inboxes=list(result.scalars().all()),
    )


def enqueue_activity_delivery(info: ActivityUnpublishInfo, owner: Optional[User], payload: dict) -> None:
    """
    Enqueue a signed delivery of ``payload`` to every inbox an activity reached.

    Delivery is skipped when the activity never reached any inbox or the owner
    has no signing key.
    """
    if not info.inboxes or owner is None or not owner.private_key_pem:
        return

    from ..tasks.federation import deliver_activity

    actor_key_id = f"{info.actor_url}#main-key"
    for inbox in info.inboxes:
        try:
            deliver_activity.delay(payload, inbox, actor_key_id, owner.private_key_pem)  # type: ignore
        except Exception as e:
            logger.warning(
                "Cannot enqueue activity delivery for %s to inbox %s: %s: %s",
                info.activity_id,
                inbox,
                type(e),
                e,
            )


def _enqueue_activity_delete(info: ActivityUnpublishInfo, owner: Optional[User]) -> None:
    """Enqueue a ``Delete(Tombstone)`` delivery for each inbox an activity reached."""
    from ..federation.activities import create_tombstone_delete_activity

    payload = create_tombstone_delete_activity(info.actor_url, info.source_id)
    enqueue_activity_delivery(info, owner, payload)


async def cascade_delete_entity(
    session: AsyncSession,
    entity_type: str,
    entity_id: str,
) -> List[ActivityUnpublishInfo]:
    """Cascade-delete every activity attached to ``(entity_type, entity_id)``.

    Local activities are soft-deleted (``deleted_at`` is set) and a
    ``Delete(Tombstone)`` delivery is enqueued for every inbox the activity
    was previously sent to.  Remote activities are hard-deleted without
    fan-out.  Returns the unpublish info for each retracted local activity.

    Like the other helpers in this module the caller owns the transaction;
    this function does not commit.
    """
    result = await session.execute(
        select(Activity).where(
            Activity.entity_type == entity_type,
            Activity.entity_id == str(entity_id),
        )
    )
    activities = result.scalars().all()

    # Drop cached dereference documents so remote fetches see the
    # tombstone/404 promptly rather than a stale payload. Deferred to
    # after-commit so a concurrent render cannot re-cache the old rows.
    for activity in activities:
        doc_cache.invalidate_activity(
            str(activity.id),
            object_ids=(activity.local_object_id, activity.source_id),
            session=session,
        )
    if entity_type == "track":
        doc_cache.invalidate_track(entity_id, session=session)

    retracted: List[ActivityUnpublishInfo] = []
    now = datetime.now(timezone.utc)
    for activity in activities:
        if activity.source_type == "local":
            if activity.deleted_at is not None:
                continue
            info = await get_activity_unpublish_info(session, activity)
            owner = await session.get(User, activity.owner_user_id) if activity.owner_user_id else None
            _enqueue_activity_delete(info, owner)
            activity.deleted_at = now
            retracted.append(info)
        else:
            await session.delete(activity)

    await _retract_entity_notifications(
        session,
        entity_type,
        entity_id,
        extra_urls=[a.source_id for a in activities if a.source_id],
    )

    return retracted


async def _retract_entity_notifications(
    session: AsyncSession,
    entity_type: str,
    entity_id: str,
    *,
    extra_urls: Optional[List[str]] = None,
) -> None:
    """Remove notifications that reference a deleted entity.

    Covers share/like deep-links (``/{plural}/{entity_id}``) and any extra
    URLs callers pass, such as the ``source_id`` of retracted activities.
    """
    urls = list(extra_urls or [])
    plural = get_item_plural(entity_type)
    if plural:
        urls.append(f"/{plural}/{entity_id}")
    if urls:
        await notifications_service.retract_notifications_referencing(session, urls)
