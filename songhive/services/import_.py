"""
Import service: handle file uploads, extract metadata, create library entries.
"""

import asyncio
import io
import json
import logging
import mimetypes
import os
import stat
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Dict, List, Literal, Optional, Tuple, cast

import aiofiles
import aiofiles.os
from redis.asyncio import Redis
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload, selectinload

from ..config.schema import SonghiveConfig
from ..models._enums import Visibility
from ..models.album import Album
from ..models.artist import Artist
from ..models.external_track import ExternalTrack
from ..models.library_track import LibraryTrack
from ..models.stored_file import StoredFile
from ..models.track import Track
from ..models.upload import Upload
from .genres import (
    extract_genres_from_metadata,
    genres_to_tags,
    set_genres_for_entity,
    sync_album_genres,
)
from .metadata import AudioMetadata, extract_metadata
from .storage import StorageService, audio_hash
from .tags import add_tags_to_entity, extract_tags_from_metadata

logger = logging.getLogger(__name__)


class DuplicateTrackError(Exception):
    """Raised when an upload matches an existing track."""

    def __init__(
        self,
        existing_track_id: str,
        stored_file_id: Optional[str] = None,
        was_duplicate: bool = False,
    ):
        super().__init__(f"Duplicate of track {existing_track_id}")
        self.existing_track_id = existing_track_id
        self.stored_file_id = stored_file_id
        self.was_duplicate = was_duplicate


class ExternalDuplicateError(DuplicateTrackError):
    """Raised when an upload matches an external track by audio hash."""

    def __init__(
        self,
        sha256: str,
        external_track_ids: List[str],
        display_infos: List[Dict[str, str]],
        stored_file_id: Optional[str] = None,
        token: Optional[str] = None,
        user_id: Optional[str] = None,
        existing_track_id: Optional[str] = None,
    ):
        super().__init__(existing_track_id or "", stored_file_id, was_duplicate=True)
        self.sha256 = sha256
        self.external_track_ids = external_track_ids
        self.display_infos = display_infos
        self.token = token
        self.user_id = user_id


@dataclass
class ImportResult:
    """Result of a successful audio import."""

    track: Track
    upload: Optional[Upload]
    library_track: Optional[LibraryTrack]
    stored_file: Optional[StoredFile]
    was_duplicate: bool
    # Whether the caller asked to publish the track to the fediverse. Only
    # populated on the external-duplicate token resolution path — direct
    # imports receive the flag as a parameter and already know it.
    publish: bool = False


async def _find_or_create_artist(
    session: AsyncSession,
    name: str,
) -> Artist:
    """Find an artist by case-insensitive name, or create one."""
    # ``raiseload("*")`` keeps this lookup from cascading into dozens of
    # ``lazy="selectin"`` queries (artist → albums → tracks → …); callers
    # only need columns from the returned row.
    result = await session.execute(
        select(Artist).options(raiseload("*")).where(func.lower(Artist.name) == name.lower()).limit(1)
    )
    artist = cast(Optional[Artist], result.scalar_one_or_none())
    if artist:
        return artist

    artist = Artist(name=name)
    session.add(artist)
    await session.flush()
    return artist


async def _find_or_create_album(
    session: AsyncSession,
    *,
    title: str,
    artist_id: str,
    year: Optional[int] = None,
    owner_id: Optional[str] = None,
    visibility: str = Visibility.PRIVATE.value,
) -> Album:
    """Find an album by title + artist, or create one."""
    # See ``_find_or_create_artist``: suppress the selectin cascade.
    result = await session.execute(
        select(Album)
        .options(raiseload("*"))
        .where(
            func.lower(Album.title) == title.lower(),
            Album.artist_id == artist_id,
        )
        .limit(1)
    )
    album = cast(Optional[Album], result.scalar_one_or_none())
    if album:
        return album

    album = Album(
        title=title,
        artist_id=artist_id,
        release_year=year,
        owner_id=owner_id,
        visibility=visibility,
    )
    session.add(album)
    await session.flush()
    return album


async def _find_duplicate_by_bytes(
    session: AsyncSession,
    stored_file_id: str,
    owner_id: Optional[str],
) -> Optional[Track]:
    """Return a visible track that already uses the same stored file."""
    from ..models._enums import Visibility as Vis

    predicates = [Track.audio_file_id == stored_file_id]
    if owner_id is None:
        predicates.append(Track.visibility == Vis.PUBLIC.value)
    else:
        predicates.append(
            or_(
                Track.owner_id == owner_id,
                Track.visibility.in_([Vis.PUBLIC.value, Vis.LOCAL.value]),
            )
        )

    result = await session.execute(select(Track).where(*predicates).limit(1))
    return cast(Optional[Track], result.scalar_one_or_none())


async def _find_duplicate_by_metadata(
    session: AsyncSession,
    library_id: str,
    metadata: AudioMetadata,
) -> Optional[Track]:
    """Return a track in the same library matching title/artist/duration."""
    if metadata.title is None:
        return None

    artist_name = (metadata.artist or "Unknown Artist").lower()
    title = metadata.title.lower()

    stmt = (
        select(Track)
        .join(Artist, Track.artist_id == Artist.id)
        .join(LibraryTrack, LibraryTrack.track_id == Track.id)
        .where(
            LibraryTrack.library_id == library_id,
            func.lower(Artist.name) == artist_name,
            func.lower(Track.title) == title,
        )
    )

    if metadata.duration is not None:
        stmt = stmt.where(func.abs(Track.duration - metadata.duration) <= 2.0)

    result = await session.execute(stmt.limit(1))
    return cast(Optional[Track], result.scalar_one_or_none())


async def find_external_duplicate(session: AsyncSession, sha256: str) -> List[ExternalTrack]:
    """Return active or shadowed ExternalTrack rows with a linked track, matching the audio hash."""
    result = await session.execute(
        select(ExternalTrack)
        .options(selectinload(ExternalTrack.external_library))
        .where(
            ExternalTrack.sha256 == sha256,
            ExternalTrack.state.in_(["active", "shadowed"]),
            ExternalTrack.track_id.isnot(None),
        )
    )
    return list(result.scalars().all())


def _build_external_display_infos(external_tracks: List[ExternalTrack]) -> List[Dict[str, str]]:
    """Build sanitized display info for external tracks."""
    infos: List[Dict[str, str]] = []
    seen_ids: set[str] = set()
    for external_track in external_tracks:
        external_library = external_track.external_library
        if external_library is None:
            continue
        library_id = str(external_library.id)
        if library_id in seen_ids:
            continue
        seen_ids.add(library_id)
        infos.append(
            {
                "external_library_id": library_id,
                "provider_type": external_library.provider_type,
                "name": external_library.name or "",
            }
        )
    return infos


def _guess_content_type(filename: str) -> str:
    """Guess a MIME type from a filename, falling back to a binary default."""
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def _is_audio_content_type(content_type: str) -> bool:
    """Return True for MIME types that should use audio-only hashing."""
    return content_type.startswith("audio/")


async def _store_uploaded_audio_file(
    session: AsyncSession,
    storage_service: StorageService,
    file: BinaryIO,
    content_type: str,
    filename: str,
    owner_id: Optional[str],
    visibility: str,
    enforce_quota: bool = False,
) -> Tuple[StoredFile, bool]:
    fd, tmp_name = tempfile.mkstemp()
    os.close(fd)
    os.chmod(tmp_name, stat.S_IRUSR | stat.S_IWUSR)
    tmp_path = Path(tmp_name)

    try:
        async with aiofiles.open(tmp_path, "wb") as dest:
            while True:
                chunk = await asyncio.to_thread(file.read, storage_service.CHUNK_SIZE)
                if not chunk:
                    break
                await dest.write(chunk)

        try:
            hash_hex = await audio_hash(tmp_path)
        except RuntimeError as exc:
            logger.warning(
                "Could not compute audio-only hash for %s: %s; falling back to full-file hash",
                filename,
                exc,
            )
            hash_hex = None

        with open(tmp_path, "rb") as f:
            return cast(
                Tuple[StoredFile, bool],
                await storage_service.store_file(
                    session,
                    f,
                    content_type,
                    original_filename=filename,
                    owner_id=owner_id,
                    visibility=visibility,
                    content_hash=hash_hex,
                    return_duplicate=True,
                    enforce_quota=enforce_quota,
                ),
            )
    finally:
        if await aiofiles.os.path.exists(tmp_path):
            await aiofiles.os.remove(tmp_path)


async def _store_uploaded_file(
    session: AsyncSession,
    storage_service: StorageService,
    file: BinaryIO,
    content_type: str,
    filename: str,
    owner_id: Optional[str],
    visibility: str,
    enforce_quota: bool = False,
) -> Tuple[StoredFile, bool]:
    """Store the uploaded audio file and return it with a duplicate flag."""
    if _is_audio_content_type(content_type):
        return await _store_uploaded_audio_file(
            session=session,
            storage_service=storage_service,
            file=file,
            content_type=content_type,
            filename=filename,
            owner_id=owner_id,
            visibility=visibility,
            enforce_quota=enforce_quota,
        )

    return cast(
        Tuple[StoredFile, bool],
        await storage_service.store_file(
            session,
            file,
            content_type,
            original_filename=filename,
            owner_id=owner_id,
            visibility=visibility,
            return_duplicate=True,
            enforce_quota=enforce_quota,
        ),
    )


async def _extract_metadata_from_file(storage_service: StorageService, stored_file: StoredFile) -> AudioMetadata:
    """
    Materialise a local copy of the stored file and extract audio metadata.

    Temporary files returned by non-local backends are removed after extraction.
    """
    local_path = await storage_service.backend.retrieve(stored_file.storage_path)
    if local_path is None:
        raise RuntimeError(f"Could not retrieve stored file: {stored_file.storage_path}")

    should_remove = True
    base_path = getattr(storage_service.backend, "base_path", None)
    if isinstance(base_path, Path):
        try:
            if local_path.resolve().is_relative_to(base_path.resolve()):
                should_remove = False
        except (OSError, ValueError):
            pass

    try:
        return extract_metadata(Path(local_path))
    finally:
        if should_remove and os.path.exists(local_path):
            os.remove(local_path)


async def _resolve_artist_and_album(
    session: AsyncSession,
    metadata: AudioMetadata,
    owner_id: Optional[str],
    visibility: str,
) -> Tuple[Artist, Optional[Album]]:
    """Find or create the artist and album for the incoming metadata."""
    artist = await _find_or_create_artist(session, metadata.artist or "Unknown Artist")

    album = None
    if metadata.album:
        album = await _find_or_create_album(
            session,
            title=metadata.album,
            artist_id=str(artist.id),
            year=metadata.year,
            owner_id=owner_id,
            visibility=visibility,
        )

    return artist, album


async def _maybe_store_cover_art(
    session: AsyncSession,
    *,
    storage_service: StorageService,
    album: Optional[Album],
    metadata: AudioMetadata,
    owner_id: Optional[str],
    visibility: str,
) -> None:
    """Store embedded cover art and attach it to the album when appropriate."""
    if not metadata.cover_art or album is None or album.cover_file_id is not None:
        return

    cover_file, _ = cast(
        Tuple[StoredFile, bool],
        await storage_service.store_file(
            session,
            io.BytesIO(metadata.cover_art),
            metadata.cover_art_mime or "image/jpeg",
            prefix="covers",
            owner_id=owner_id,
            visibility=visibility,
            return_duplicate=True,
        ),
    )
    album.cover_file_id = str(cover_file.id)


async def _create_track_record(
    session: AsyncSession,
    params: "_TrackImportParams",
    artist: Artist,
    album: Optional[Album],
) -> Track:
    """Create and persist a Track record from extracted metadata."""
    metadata = params.metadata
    track = Track(
        title=metadata.title or Path(params.filename).stem,
        artist_id=str(artist.id),
        album_id=album.id if album else None,
        track_number=metadata.track_number,
        disc_number=metadata.disc_number,
        duration=metadata.duration,
        genre=metadata.genre,
        description=(params.description or "").strip() or None,
        audio_file_id=str(params.stored_file.id),
        raw_metadata=metadata.raw_tags,
        source=params.source,
        owner_id=params.owner_id,
        visibility=params.visibility,
        audio_mime_type=metadata.mimetype or params.content_type,
    )
    session.add(track)
    await session.flush()
    # Write the artist_credits rows — the primary plus any extra names a
    # multi-valued ``artist`` tag carried (``set_track_artist`` also keeps
    # ``artist_id``/``extra_artists`` in sync).
    from .music import set_track_artist

    await set_track_artist(
        session,
        track,
        artist,
        list(metadata.artists[1:]) if len(metadata.artists) > 1 else None,
    )
    return track


async def _register_upload_and_library_track(
    session: AsyncSession,
    *,
    track: Track,
    stored_file: StoredFile,
    library_id: str,
    owner_id: Optional[str],
    metadata: AudioMetadata,
    content_type: Optional[str],
) -> Tuple[Upload, LibraryTrack]:
    """Create the Upload and LibraryTrack records that link a track to a library."""
    upload = Upload(
        track_id=str(track.id),
        library_id=library_id,
        storage_path=stored_file.storage_path,
        storage_backend=stored_file.storage_backend,
        mimetype=metadata.mimetype or content_type,
        size=stored_file.size,
        bitrate=metadata.bitrate,
        checksum=stored_file.sha256,
        stored_file_id=str(stored_file.id),
    )
    session.add(upload)

    library_track = LibraryTrack(
        library_id=library_id,
        track_id=str(track.id),
        added_by_id=owner_id,
    )
    session.add(library_track)
    await session.flush()
    return upload, library_track


async def _is_stored_file_unreferenced(session: AsyncSession, stored_file: StoredFile) -> bool:
    """Return True when no Track or Upload references the stored file."""
    upload = await session.execute(select(Upload).where(Upload.stored_file_id == str(stored_file.id)).limit(1))
    track = await session.execute(select(Track).where(Track.audio_file_id == str(stored_file.id)).limit(1))
    return upload.scalar_one_or_none() is None and track.scalar_one_or_none() is None


async def _remove_unreferenced_stored_file(
    session: AsyncSession,
    storage_service: StorageService,
    stored_file: StoredFile,
) -> None:
    """Delete a stored file row and its backing bytes when it is unreferenced."""
    if await _is_stored_file_unreferenced(session, stored_file):
        await storage_service.delete_file(stored_file)
        await session.delete(stored_file)
        await session.flush()


def _maybe_enqueue_enrichment(track: Track, enrich: bool) -> None:
    """Enqueue a MusicBrainz enrichment task when requested."""
    if not enrich:
        return

    try:
        from ..tasks.musicbrainz import enrich_track

        enrich_track.delay(str(track.id))  # type: ignore
    except Exception:
        pass


async def _track_for_stored_file(
    session: AsyncSession,
    stored_file: StoredFile,
    owner_id: Optional[str],
) -> Optional[Track]:
    """Return the owner's track already backed by ``stored_file``, if any."""
    predicates = [Track.audio_file_id == stored_file.id]
    if owner_id is not None:
        predicates.append(Track.owner_id == owner_id)
    result = await session.execute(select(Track).where(*predicates).limit(1))
    return cast(Optional[Track], result.scalar_one_or_none())


async def _ensure_library_track(
    session: AsyncSession,
    library_id: str,
    track: Track,
    owner_id: Optional[str],
) -> None:
    """Link ``track`` to ``library_id`` when it is not already a member."""
    existing = await session.execute(
        select(LibraryTrack).where(
            LibraryTrack.library_id == library_id,
            LibraryTrack.track_id == str(track.id),
        )
    )
    if existing.scalar_one_or_none() is not None:
        return
    session.add(LibraryTrack(library_id=library_id, track_id=str(track.id), added_by_id=owner_id))
    await session.flush()


async def import_stored_audio_files(
    session: AsyncSession,
    storage_service: StorageService,
    *,
    stored_files: List[StoredFile],
    library_id: str,
    owner_id: Optional[str] = None,
    enrich: bool = False,
    source: str = "upload",
) -> List[Track]:
    """
    Import already-stored audio files into a library, best-effort.

    Non-audio files are skipped. A file already backing one of the owner's
    tracks is linked to the library instead of duplicating the track.
    External duplicates resolve as ``keep_local`` — the user explicitly
    attached the file. Per-file failures are logged and skipped so a batch
    never aborts the caller's operation; the caller owns the transaction.

    :param session: Async SQLAlchemy session.
    :param storage_service: Configured storage service.
    :param stored_files: StoredFile rows to import.
    :param library_id: Library to add the tracks to.
    :param owner_id: Owner for created tracks and library links.
    :param enrich: Whether to enqueue MusicBrainz enrichment per new track.
    :param source: Track source recorded on newly created tracks.
    :returns: The tracks now present in the library.
    """
    tracks: List[Track] = []
    for stored_file in stored_files:
        if not _is_audio_content_type(stored_file.content_type or ""):
            continue
        try:
            track = await _track_for_stored_file(session, stored_file, owner_id)
            if track is not None:
                await _ensure_library_track(session, library_id, track, owner_id)
                tracks.append(track)
                continue
            result = await import_audio_file(
                session,
                storage_service=storage_service,
                stored_file=stored_file,
                library_id=library_id,
                owner_id=owner_id,
                visibility=stored_file.visibility,
                enrich=enrich,
                source=source,
                external_duplicate_action="keep_local",
            )
            tracks.append(result.track)
        except Exception as exc:
            logger.warning(
                "Could not import stored file %s into library %s: %s",
                stored_file.id,
                library_id,
                exc,
            )
    return tracks


async def _store_duplicate_token(
    ctx: "_DuplicateContext",
    external_track_ids: List[str],
    display_infos: List[Dict[str, str]],
) -> str:
    """Store a short-lived duplicate-resolution token in Redis and return it."""
    token = str(uuid.uuid4())
    key = f"external_duplicate:{token}"
    payload = {
        "sha256": ctx.stored_file.sha256,
        "external_track_ids": external_track_ids,
        "display_infos": display_infos,
        "user_id": ctx.owner_id,
        "stored_file_id": str(ctx.stored_file.id),
        "library_id": ctx.library_id,
        "visibility": ctx.visibility,
        "filename": ctx.filename,
        "content_type": ctx.content_type,
        "stored_file_was_duplicate": ctx.stored_file_was_duplicate,
        "description": ctx.description,
        "publish": ctx.publish,
        "enrich": ctx.enrich,
    }
    assert ctx.redis is not None
    await ctx.redis.setex(key, 600, json.dumps(payload))
    return token


async def import_audio_file(
    session: AsyncSession,
    *,
    storage_service: StorageService,
    file: Optional[BinaryIO] = None,
    stored_file: Optional[StoredFile] = None,
    filename: Optional[str] = None,
    library_id: str,
    owner_id: Optional[str] = None,
    visibility: str = Visibility.PRIVATE.value,
    force: bool = False,
    enrich: bool = True,
    source: str = "upload",
    content_type: Optional[str] = None,
    external_duplicate_action: Optional[Literal["keep_local", "discard_upload"]] = None,
    redis: Optional[Redis] = None,
    description: Optional[str] = None,
    publish: bool = False,
    enforce_quota: bool = False,
) -> ImportResult:
    """
    Import an audio file: store it, extract metadata, create artist/album/track
    records, and register the upload.

    :param session: Async SQLAlchemy session.
    :param storage_service: Configured storage service.
    :param file: Readable binary audio stream.
    :param stored_file: Pre-stored audio file to import (used for token resolution).
    :param filename: Original filename, used for content-type sniffing.
    :param library_id: Library to add the track to.
    :param owner_id: Optional owner for the created track/album.
    :param visibility: Visibility for created track and any new album.
    :param force: If ``True``, create a new track even if a duplicate exists.
    :param enrich: Whether to enqueue MusicBrainz enrichment.
    :param source: Track source (``upload``, ``import``, ``federation``).
    :param content_type: MIME type for the audio file; guessed from ``filename``
        when not provided.
    :param external_duplicate_action: Resolution action for external duplicates.
    :param redis: Optional Redis client for duplicate-token storage.
    :param description: Optional free-text description for the created track.
    :param publish: Whether the caller asked to federate the track. Stored on
        the external-duplicate resolution token so the choice survives the
        pending-upload round-trip.
    :param enforce_quota: Enforce the owner's upload quota when storing new
        bytes — pass ``True`` for user-initiated uploads.
    :returns: Import result with the created records.
    :raises DuplicateTrackError: When a duplicate is detected and ``force`` is
        ``False``.
    """
    stored_file, stored_file_was_duplicate, filename, content_type = await _resolve_stored_file(
        session,
        storage_service,
        _FileSource(
            file=file,
            stored_file=stored_file,
            filename=filename,
            content_type=content_type,
            owner_id=owner_id,
            visibility=visibility,
            enforce_quota=enforce_quota,
        ),
    )

    if stored_file_was_duplicate and not force:
        existing = await _find_duplicate_by_bytes(session, str(stored_file.id), owner_id)
        if existing:
            raise DuplicateTrackError(str(existing.id), str(stored_file.id), was_duplicate=True)

    if not stored_file.sha256:
        raise RuntimeError("Stored file has no audio hash")

    discard_result = await _handle_external_duplicates(
        session,
        storage_service,
        _DuplicateContext(
            stored_file=stored_file,
            stored_file_was_duplicate=stored_file_was_duplicate,
            external_duplicate_action=external_duplicate_action,
            redis=redis,
            library_id=library_id,
            owner_id=owner_id,
            visibility=visibility,
            filename=filename,
            content_type=content_type,
            description=description,
            publish=publish,
            enrich=enrich,
        ),
    )
    if discard_result is not None:
        return discard_result

    metadata = await _extract_metadata_from_file(storage_service, stored_file)

    existing_meta = await _find_duplicate_by_metadata(session, library_id, metadata)
    if existing_meta and not force:
        raise DuplicateTrackError(str(existing_meta.id), str(stored_file.id), was_duplicate=stored_file_was_duplicate)

    track, album, upload, library_track = await _materialize_import_records(
        session,
        storage_service,
        _TrackImportParams(
            metadata=metadata,
            stored_file=stored_file,
            filename=filename,
            library_id=library_id,
            owner_id=owner_id,
            visibility=visibility,
            source=source,
            content_type=content_type,
            description=description,
        ),
    )

    _maybe_enqueue_enrichment(track, enrich)
    return ImportResult(
        track=track,
        upload=upload,
        library_track=library_track,
        stored_file=stored_file,
        was_duplicate=stored_file_was_duplicate,
    )


@dataclass
class _TrackImportParams:
    metadata: AudioMetadata
    stored_file: StoredFile
    filename: str
    library_id: str
    owner_id: Optional[str]
    visibility: str
    source: str
    content_type: Optional[str]
    description: Optional[str]


async def _materialize_import_records(
    session: AsyncSession,
    storage_service: StorageService,
    params: _TrackImportParams,
):
    """Create track/artist/album records, cover art, upload, and tags."""
    artist, album = await _resolve_artist_and_album(session, params.metadata, params.owner_id, params.visibility)
    track = await _create_track_record(session, params, artist, album)

    await _maybe_store_cover_art(
        session,
        storage_service=storage_service,
        album=album,
        metadata=params.metadata,
        owner_id=params.owner_id,
        visibility=params.visibility,
    )
    upload, library_track = await _register_upload_and_library_track(
        session,
        track=track,
        stored_file=params.stored_file,
        library_id=params.library_id,
        owner_id=params.owner_id,
        metadata=params.metadata,
        content_type=params.content_type,
    )
    await _apply_imported_track_tags(session, track, album, params.metadata, params.owner_id)
    return track, album, upload, library_track


async def _apply_imported_track_tags(
    session: AsyncSession, track, album, metadata: AudioMetadata, owner_id: Optional[str]
) -> None:
    """Apply genre and metadata-derived tags to a freshly imported track."""
    genre_names = extract_genres_from_metadata(metadata)
    if genre_names:
        await set_genres_for_entity(
            session,
            "track",
            str(track.id),
            genre_names,
        )

    if album:
        await sync_album_genres(session, album)

    auto_tags = extract_tags_from_metadata(metadata)
    genre_tags = genres_to_tags(genre_names)
    auto_tags = list(dict.fromkeys(auto_tags + genre_tags))
    if auto_tags:
        await add_tags_to_entity(
            session,
            "track",
            str(track.id),
            auto_tags,
            user_id=owner_id,
        )


@dataclass
class _FileSource:
    """Where the audio bytes come from plus owner/quota context."""

    file: Optional[BinaryIO] = None
    stored_file: Optional[StoredFile] = None
    filename: Optional[str] = None
    content_type: Optional[str] = None
    owner_id: Optional[str] = None
    visibility: str = Visibility.PRIVATE.value
    enforce_quota: bool = False


async def _resolve_stored_file(
    session: AsyncSession,
    storage_service: StorageService,
    source: _FileSource,
) -> Tuple[StoredFile, bool, str, str]:
    """Store the uploaded bytes or adopt the supplied stored file."""
    if source.stored_file is None:
        if source.file is None or source.filename is None:
            raise ValueError("Provide either a file and filename or a stored_file")
        content_type = source.content_type or _guess_content_type(source.filename)
        stored_file, was_duplicate = await _store_uploaded_file(
            session,
            storage_service,
            source.file,
            content_type,
            source.filename,
            source.owner_id,
            source.visibility,
            enforce_quota=source.enforce_quota,
        )
        return stored_file, was_duplicate, source.filename, content_type

    stored_file = source.stored_file
    content_type = source.content_type if source.content_type is not None else stored_file.content_type
    filename = source.filename if source.filename is not None else (stored_file.original_filename or "audio")
    return stored_file, False, filename, content_type


@dataclass
class _DuplicateContext:
    stored_file: StoredFile
    stored_file_was_duplicate: bool
    external_duplicate_action: Optional[Literal["keep_local", "discard_upload"]]
    redis: Optional[Redis]
    library_id: str
    owner_id: Optional[str]
    visibility: str
    filename: str
    content_type: str
    description: Optional[str]
    publish: bool
    enrich: bool


async def _handle_external_duplicates(
    session: AsyncSession,
    storage_service: StorageService,
    ctx: _DuplicateContext,
) -> Optional[ImportResult]:
    """Apply the external-duplicate resolution; ``None`` means continue."""
    external_duplicates = await find_external_duplicate(session, ctx.stored_file.sha256)
    if not external_duplicates:
        return None

    if ctx.external_duplicate_action is None:
        await _raise_external_duplicate(ctx, external_duplicates)

    if ctx.external_duplicate_action == "discard_upload":
        return await _discard_upload_for_duplicate(session, storage_service, ctx, external_duplicates)
    return None


async def _raise_external_duplicate(ctx: _DuplicateContext, external_duplicates) -> None:
    """Raise ``ExternalDuplicateError`` carrying the resolution token."""
    display_infos = _build_external_display_infos(external_duplicates)
    external_track_ids = [str(et.id) for et in external_duplicates]
    token: Optional[str] = None
    if ctx.redis is not None:
        token = await _store_duplicate_token(ctx, external_track_ids, display_infos)
    existing_track_id = next((str(et.track_id) for et in external_duplicates if et.track_id), "")
    raise ExternalDuplicateError(
        sha256=ctx.stored_file.sha256,
        external_track_ids=external_track_ids,
        display_infos=display_infos,
        stored_file_id=str(ctx.stored_file.id),
        token=token,
        user_id=ctx.owner_id,
        existing_track_id=existing_track_id,
    )


async def _discard_upload_for_duplicate(
    session: AsyncSession,
    storage_service: StorageService,
    ctx: _DuplicateContext,
    external_duplicates,
) -> ImportResult:
    """Drop the uploaded file and return the already-linked track."""
    external_track = next((et for et in external_duplicates if et.track_id), None)
    if external_track is None:
        raise RuntimeError("No external track with a linked Songhive track")
    track = await session.get(Track, external_track.track_id)
    if track is None:
        raise RuntimeError("Linked track not found")

    await _remove_unreferenced_stored_file(session, storage_service, ctx.stored_file)
    return ImportResult(
        track=track,
        upload=None,
        library_track=None,
        stored_file=None,
        was_duplicate=True,
    )


class ExternalDuplicateTokenError(Exception):
    """Raised when a duplicate resolution token is missing or expired."""

    def __init__(self, token: str):
        super().__init__(f"External duplicate token not found or expired: {token}")
        self.token = token


class ExternalDuplicatePermissionError(Exception):
    """Raised when the resolving user does not own the duplicate token."""

    def __init__(self, token: str):
        super().__init__(f"Token {token} does not belong to this user")
        self.token = token


async def resolve_external_duplicate(
    session: AsyncSession,
    token: str,
    action: Literal["keep_local", "discard_upload"],
    user_id: str,
    config: SonghiveConfig,
    storage_service: StorageService,
    redis: Optional[Redis] = None,
) -> ImportResult:
    """Validate a duplicate token and resolve the pending upload."""
    if redis is None:
        from ..services.redis import get_redis_client

        redis = get_redis_client(config)
    key = f"external_duplicate:{token}"
    raw = await redis.get(key)
    if raw is None:
        raise ExternalDuplicateTokenError(token)

    data = json.loads(cast(str, raw))
    if data.get("user_id") != user_id:
        raise ExternalDuplicatePermissionError(token)

    stored_file_id = data.get("stored_file_id")
    if stored_file_id is None:
        raise ExternalDuplicateTokenError(token)

    stored_file = await session.get(StoredFile, stored_file_id)
    if stored_file is None:
        raise ExternalDuplicateTokenError(token)

    result = await import_audio_file(
        session,
        storage_service=storage_service,
        stored_file=stored_file,
        library_id=data.get("library_id"),
        owner_id=user_id,
        visibility=data.get("visibility"),
        source="upload",
        content_type=data.get("content_type"),
        external_duplicate_action=action,
        redis=redis,
        description=data.get("description"),
        enrich=bool(data.get("enrich", True)),
    )
    result.publish = bool(data.get("publish", False))

    await redis.delete(key)
    return result
