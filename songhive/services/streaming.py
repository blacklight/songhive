"""
Streaming service: resolve track backing files, transcode cache, and listen history.
"""

import io
import logging
import os
import tempfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import AsyncIterator, Optional, Union, cast

import aiofiles
import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload, selectinload

from ..config.schema import SonghiveConfig
from ..external.errors import ExternalItemNotFound, ExternalPermissionDenied, UnsupportedExternalOperation
from ..external.registry import get_external_adapter
from ..external.types import ExternalItemRef, ExternalStream
from ..models.external_item import ExternalItem
from ..models.external_library import ExternalLibrary
from ..models.external_track import ExternalTrack
from ..models.history import ListeningHistory
from ..models.stored_file import StoredFile
from ..models.track import Track
from ..models.transcoded_file import TranscodedFile
from ..models.upload import Upload
from . import scrobbler
from .secrets import decrypt_json
from .storage import StorageService

logger = logging.getLogger(__name__)


async def get_upload_for_track(session: AsyncSession, track_id: str) -> Optional[Upload]:
    """
    Get the best available upload for a track.

    Lean on purpose: ``Upload`` relationships are ``lazy="selectin"``, and on
    the stream path only ``stored_file`` is ever needed — a plain select would
    issue an extra SELECT per relationship before the first byte is sent.
    """
    result = await session.execute(
        select(Upload)
        .where(Upload.track_id == track_id)
        .options(raiseload("*"), selectinload(Upload.stored_file))
        .limit(1)
    )
    return cast(Optional[Upload], result.scalar_one_or_none())


async def resolve_track_file(session: AsyncSession, track_id: str) -> Optional[StoredFile]:
    """Return the StoredFile backing a track, falling back to an upload."""
    result = await session.execute(
        select(Track).where(Track.id == track_id).options(raiseload("*"), selectinload(Track.audio_file))
    )
    track = result.scalar_one_or_none()
    if track is None:
        return None

    if track.audio_file_id is not None:
        return track.audio_file

    upload = await get_upload_for_track(session, track_id)
    if upload is not None and upload.stored_file_id is not None:
        return upload.stored_file

    return None


async def get_cached_transcode(
    session: AsyncSession,
    track_id: str,
    format_: str,
    bitrate: str,
) -> Optional[StoredFile]:
    """Return a cached StoredFile for the given track/format/bitrate or None."""
    result = await session.execute(
        select(TranscodedFile)
        .where(
            TranscodedFile.track_id == track_id,
            TranscodedFile.format == format_,
            TranscodedFile.bitrate == bitrate,
        )
        .options(selectinload(TranscodedFile.stored_file))
    )
    transcoded_file = result.scalar_one_or_none()
    if transcoded_file is None:
        return None
    return transcoded_file.stored_file


async def cache_transcode(
    session: AsyncSession,
    storage_service: StorageService,
    track: Track,
    format_: str,
    bitrate: str,
    output_bytes: bytes,
    content_type: str,
) -> StoredFile:
    """
    Store transcoded bytes and create a TranscodedFile cache row.

    The ``StoredFile`` creation and ``TranscodedFile`` insert share a single
    savepoint so a duplicate ``TranscodedFile`` race does not leave an
    unreferenced (orphaned) ``StoredFile`` row behind.
    """
    file_like = io.BytesIO(output_bytes)

    try:
        async with session.begin_nested():
            existing = await get_cached_transcode(session, track.id, format_, bitrate)
            if existing is not None:
                return existing

            stored_file = await storage_service.store_file(
                session,
                file_like,
                content_type,
                prefix="transcoded",
                owner_id=track.owner_id,
                visibility=track.visibility,
            )

            transcoded_file = TranscodedFile(
                track_id=track.id,
                format=format_,
                bitrate=bitrate,
                stored_file_id=stored_file.id,
            )
            session.add(transcoded_file)
            await session.flush()
    except IntegrityError as exc:
        if not StorageService._is_unique_constraint_error(exc):
            raise

        # Another request cached the same transcode concurrently; reuse it.
        existing = await get_cached_transcode(session, track.id, format_, bitrate)
        if existing is not None:
            return existing
        raise

    return stored_file


async def record_listen(
    session: AsyncSession,
    user_id: str,
    track_id: str,
    played_at: Optional[datetime] = None,
) -> None:
    """
    Record a listen: insert history and increment the track play count.

    ``played_at`` carries the client-reported play time (e.g. Subsonic
    ``scrobble.view`` ``time``) so queued submissions keep the real
    timestamp; ``None`` means "now".

    The play count is incremented with an atomic ``UPDATE`` expression so
    concurrent listens do not silently under-count.
    """
    entry = ListeningHistory(user_id=user_id, track_id=track_id)
    if played_at is not None:
        entry.created_at = played_at
    session.add(entry)
    await session.execute(update(Track).where(Track.id == track_id).values(play_count=Track.play_count + 1))

    track = await session.get(Track, track_id)
    if track is not None:
        await session.flush()
        await session.refresh(track)

    # Every listen-recording path funnels here, so this is the single point
    # where a completed play is scrobbled. Skip enqueueing when the user has
    # no active scrobble config; the task deduplicates the calls that remain
    # (history report and streamed-byte threshold both land here).
    if await scrobbler.has_active_config(session, user_id):
        scrobbler.enqueue_scrobble(
            user_id,
            track_id,
            int(played_at.timestamp()) if played_at is not None else None,
        )


async def record_remote_listen(
    session: AsyncSession,
    user_id: str,
    remote_object_id: str,
    played_at: Optional[datetime] = None,
) -> None:
    """
    Record a listen of a cached remote object (``remote_objects`` row id).

    Remote tracks never get a local ``Track`` row, so there is no play count
    to bump — the history row references the cached object, and the scrobble
    submission resolves its metadata (folding renditions onto their music
    entity) on the worker.
    """
    entry = ListeningHistory(user_id=user_id, remote_object_id=remote_object_id)
    if played_at is not None:
        entry.created_at = played_at
    session.add(entry)

    if await scrobbler.has_active_config(session, user_id):
        scrobbler.enqueue_remote_scrobble(
            user_id,
            remote_object_id,
            int(played_at.timestamp()) if played_at is not None else None,
        )


def _parse_external_range_header(
    range_header: Optional[str],
    size: Optional[int],
) -> Optional[tuple[int, int]]:
    """Parse a ``Range`` header into a closed byte interval for the adapter."""
    if not range_header:
        return None

    if not range_header.lower().startswith("bytes="):
        raise ValueError(f"Unsupported range unit: {range_header!r}")

    spec = range_header[6:].split(",")[0].strip()
    if "-" not in spec:
        raise ValueError(f"Invalid range syntax: {range_header!r}")

    start_str, end_str = spec.split("-", 1)
    try:
        start = int(start_str) if start_str else None
        end = int(end_str) if end_str else None
    except ValueError as exc:
        raise ValueError(f"Invalid range syntax: {range_header!r}") from exc

    if start is None and end is None:
        raise ValueError(f"Invalid range syntax: {range_header!r}")

    if start is None:
        if size is None or end is None or end <= 0:
            return None
        start = max(0, size - end)
        end = size - 1
    else:
        if end is None:
            if size is None:
                return None
            end = size - 1
        elif size is not None:
            end = min(end, size - 1)

    if start < 0 or end < 0 or start > end:
        raise ValueError(f"Invalid range: {range_header!r}")

    return start, end


@lru_cache(maxsize=None)
def _provider_stream_policy(provider_type: str) -> Optional[str]:
    """Return the configured stream policy for a provider type, if any.

    Provider configs live under ``external_libraries.<provider>``; only
    providers that define a ``stream_policy`` setting (TIDAL) participate.

    The result is memoized: this is on the per-track response-building hot
    path, and a full ``load_config`` (env + TOML re-parse) per track made
    large cloud-backed artist/playlist responses take minutes of pure CPU.
    Restart the app to pick up config changes.
    """
    try:
        from ..config.loader import load_config

        cfg = load_config([])
    except Exception:
        return None
    provider_cfg = getattr(cfg.external_libraries, provider_type, None)
    policy = getattr(provider_cfg, "stream_policy", None)
    return policy if isinstance(policy, str) and policy else None


async def _listener_library_config(session: AsyncSession, provider_type: str, user_id: str) -> Optional[dict]:
    """Return the decrypted config of an enabled provider library owned by ``user_id``."""
    from ..models.library import Library

    result = await session.execute(
        select(ExternalLibrary)
        .join(Library, ExternalLibrary.library_id == Library.id)
        .where(
            ExternalLibrary.provider_type == provider_type,
            ExternalLibrary.enabled.is_(True),
            Library.owner_id == str(user_id),
        )
        .limit(1)
    )
    library = result.scalar_one_or_none()
    if library is None:
        return None
    raw = library.config
    if isinstance(raw, str):
        try:
            return decrypt_json(raw)
        except Exception:
            return None
    return dict(raw or {})


async def _enforce_stream_policy(
    session: AsyncSession,
    external_library: ExternalLibrary,
    config: dict,
    user,
) -> dict:
    """Enforce the provider's stream policy, returning the config to stream with.

    Policies (configured per provider, e.g. ``external_libraries.tidal``):

    - ``owner``: only the library owner (and admins) stream the account's bytes.
    - ``listener_account``: a non-owner streams through their own provider
      library when they have one; otherwise denied.
    - ``anyone``: any authenticated local user streams through the owner's
      session — anonymous requests are still refused.
    """
    policy = _provider_stream_policy(external_library.provider_type)
    if policy is None:
        return config

    from ..models.library import Library

    library = (
        await session.execute(select(Library).where(Library.id == external_library.library_id).options(raiseload("*")))
    ).scalar_one_or_none()
    owner_id = library.owner_id if library is not None else external_library.created_by_id
    is_admin = user is not None and getattr(user, "role", None) == "admin"

    if policy == "anyone":
        if user is None:
            raise ExternalPermissionDenied("Streaming this track requires a local account", operation="stream")
        return config

    if user is not None and (str(user.id) == str(owner_id) or is_admin):
        return config

    if policy == "listener_account" and user is not None:
        own_config = await _listener_library_config(session, external_library.provider_type, str(user.id))
        if own_config is not None:
            return own_config

    raise ExternalPermissionDenied(
        "Streaming this track is restricted to the library owner's provider account",
        operation="stream",
    )


async def external_stream_allowed(
    session: AsyncSession,
    external_library: ExternalLibrary,
    user,
    *,
    cache: Optional[dict] = None,
) -> bool:
    """Return whether ``user`` may stream from ``external_library``.

    Read-path predicate used by response builders; ``cache`` (keyed by
    provider type + user) lets list endpoints avoid repeated lookups.
    """
    policy = _provider_stream_policy(external_library.provider_type)
    if policy is None:
        return True
    key = f"{external_library.provider_type}:{getattr(user, 'id', None)}"
    if cache is not None and key in cache:
        return cache[key]
    try:
        await _enforce_stream_policy(session, external_library, {}, user)
        allowed = True
    except ExternalPermissionDenied:
        allowed = False
    if cache is not None:
        cache[key] = allowed
    return allowed


_TERMINAL_EXTERNAL_STATES = ("shadowed", "tombstoned", "missing", "error")


def _external_ref_priority(ref: Union[ExternalTrack, ExternalItem]) -> tuple:
    """Sort key ordering a track's external refs from most to least local.

    File-backed ``ExternalTrack`` rows (``local``, ``sftp``, ``webdav``,
    ``s3``, ``gdrive``, ``dropbox``) come first — they serve real bytes with
    no provider account involved. Within that tier ``local`` wins (no remote
    I/O at all), then the most recently seen. Entity-backed
    ``ExternalItem`` rows (``tidal``, ``youtube``, ``jellyfin``…) follow.
    """
    library = ref.external_library
    provider_type = library.provider_type if library is not None else ""
    last_seen = ref.last_seen_at.timestamp() if ref.last_seen_at is not None else 0.0
    return (1 if isinstance(ref, ExternalItem) else 0, 0 if provider_type == "local" else 1, -last_seen)


def preferred_external_ref(track) -> Optional[Union[ExternalTrack, ExternalItem]]:
    """Return the track's best loaded external ref: file-backed first, active preferred.

    Each ``uselist=False`` relationship resolves at most one row; this picks
    an *active* ref, preferring the file-backed one, and falls back to
    whichever row exists otherwise. Evaluating every ref across libraries
    (several ``ExternalTrack``/``ExternalItem`` rows) needs queries — see
    ``_external_refs_by_track``.
    """
    ext_track = getattr(track, "external_track", None)
    ext_item = getattr(track, "external_item", None)
    for ref in (ext_track, ext_item):
        if ref is not None and ref.state == "active":
            return ref
    return ext_track or ext_item


async def _external_refs_by_track(
    session: AsyncSession,
    track_ids: list,
) -> dict:
    """Batch-load every external ref for ``track_ids``, grouped by track id."""
    refs: dict = {}
    if not track_ids:
        return refs
    ext_tracks = (
        (
            await session.execute(
                select(ExternalTrack)
                .where(ExternalTrack.track_id.in_(track_ids))
                .options(raiseload("*"), selectinload(ExternalTrack.external_library))
            )
        )
        .scalars()
        .all()
    )
    ext_items = (
        (
            await session.execute(
                select(ExternalItem)
                .where(ExternalItem.track_id.in_(track_ids), ExternalItem.kind == "track")
                .options(raiseload("*"), selectinload(ExternalItem.external_library))
            )
        )
        .scalars()
        .all()
    )
    all_refs: list[Union[ExternalTrack, ExternalItem]] = [*ext_tracks, *ext_items]
    for ref in all_refs:
        refs.setdefault(str(ref.track_id), []).append(ref)
    for track_refs in refs.values():
        track_refs.sort(key=_external_ref_priority)
    return refs


async def streamable_external_track_ids(
    session: AsyncSession,
    tracks,
    user,
) -> set:
    """Return the ids of externally backed tracks ``user`` may stream.

    A track qualifies when it has no local backing file and at least one
    ``active`` external reference whose library is enabled and advertises
    byte or URL streaming, and the provider's stream policy admits the
    requester — anonymous included where the policy allows. Every external
    ref is tried in preference order (local file-backed before cloud
    entities), so an unusable primary ref never masks a servable one. Used
    by share-page rendering, where a share token authorizes ACL access but
    provider policies still apply per-requester.
    """
    candidates = [t for t in tracks if t is not None and not t.audio_file_id]
    refs_by_track = await _external_refs_by_track(session, [str(t.id) for t in candidates])
    ids = set()
    cache: dict = {}
    for track in candidates:
        for external_ref in refs_by_track.get(str(track.id), []):
            if external_ref.state != "active":
                continue
            external_library = external_ref.external_library
            if external_library is None or not external_library.enabled:
                continue
            capabilities = external_library.capabilities or {}
            if not (capabilities.get("read_bytes") or capabilities.get("stream_url")):
                continue
            if not await external_stream_allowed(session, external_library, user, cache=cache):
                continue
            ids.add(str(track.id))
            break
    return ids


async def _mark_unavailable(
    session: AsyncSession,
    external_library: ExternalLibrary,
    external_ref: Union[ExternalTrack, ExternalItem],
    exc: Exception,
) -> None:
    """Flag an entity-backed provider object that reported itself unavailable."""
    if not isinstance(external_ref, ExternalItem):
        return
    try:
        async with session.begin_nested():
            external_ref.state = "error"
            external_ref.sync_error = str(exc)[:500]
            from .provider_catalog import mark_unavailable

            await mark_unavailable(
                session,
                external_library.provider_type,
                external_ref.kind,
                external_ref.provider_key,
            )
    except Exception:
        logger.debug("Failed to flag unavailable provider item", exc_info=True)


async def _load_external_stream_request(
    session: AsyncSession,
    track_id: str,
    range_header: Optional[str],
    *,
    user=None,
    variant: str = "audio",
) -> Optional[tuple[Track, list]]:
    """Load the track and evaluate its external refs in preference order.

    Returns ``(track, candidates)`` where ``candidates`` is a list of
    ``(external_ref, config, adapter, item, range_tuple)`` tuples ordered
    by :func:`_external_ref_priority` — file-backed (local) refs first,
    entity-backed (cloud) refs last — ready for the caller to try in turn.

    ``user`` is the requesting local user; provider stream policies
    (``external_libraries.<provider>.stream_policy``) are enforced against
    it per ref — a denied ref falls through to the next candidate rather
    than failing the request outright. ``variant`` selects the rendition
    for multi-rendition providers (``audio`` default; ``video`` asks for
    video+audio). Raises ``ExternalPermissionDenied`` when every candidate
    was policy-denied, ``ExternalItemNotFound`` when nothing is servable.
    """
    result = await session.execute(select(Track).where(Track.id == track_id).options(raiseload("*")))
    track = cast(Optional[Track], result.scalar_one_or_none())
    if track is None:
        return None

    # File-backed providers reference the track via ``ExternalTrack``;
    # entity-backed providers via ``ExternalItem(kind="track")``. A track
    # may carry several refs of both kinds (e.g. a local file deduped onto
    # a provider track by MusicBrainz id), so all are evaluated.
    refs = (await _external_refs_by_track(session, [track_id])).get(track_id, [])
    if not refs:
        return None

    candidates: list = []
    denied: Optional[ExternalPermissionDenied] = None
    missing: Optional[ExternalItemNotFound] = None
    for external_ref in refs:
        if external_ref.state in _TERMINAL_EXTERNAL_STATES:
            missing = missing or ExternalItemNotFound(
                f"External track {track_id} is not available",
                provider_key=external_ref.provider_key,
            )
            continue

        external_library = external_ref.external_library
        if external_library is None or not external_library.enabled:
            missing = missing or ExternalItemNotFound(
                f"External library for track {track_id} is not available",
                provider_key=external_ref.provider_key,
            )
            continue

        config = _external_library_config(track_id, external_ref, external_library)
        adapter = get_external_adapter(external_library.provider_type)()

        # Per-provider stream policy (e.g. TIDAL): may swap ``config`` for
        # the listener's own account or raise ``ExternalPermissionDenied``.
        try:
            config = await _enforce_stream_policy(session, external_library, config, user)
        except ExternalPermissionDenied as exc:
            denied = denied or exc
            continue

        item = _external_item_ref(track, external_ref, variant)

        capabilities = external_library.capabilities or {}
        range_tuple: Optional[tuple[int, int]] = None
        if capabilities.get("range_read") is not False and range_header:
            try:
                range_tuple = _parse_external_range_header(range_header, item.size)
            except ValueError:
                range_tuple = None

        candidates.append((external_ref, config, adapter, item, range_tuple))

    if not candidates:
        if denied is not None:
            raise denied
        raise missing or ExternalItemNotFound(f"External track {track_id} is not available")

    return track, candidates


def _external_library_config(track_id: str, external_ref, external_library) -> dict:
    raw_config = external_library.config
    if isinstance(raw_config, str):
        try:
            return decrypt_json(raw_config)
        except Exception as exc:
            raise ExternalItemNotFound(
                f"Could not decrypt external library config for track {track_id}",
                provider_key=external_ref.provider_key,
            ) from exc
    return dict(raw_config or {})


def _external_item_ref(track: Track, external_ref, variant: str) -> ExternalItemRef:
    provider_size: Optional[int] = None
    provider_mime_type: Optional[str] = None
    checksum: Optional[str] = None
    sha256: Optional[str] = None
    display_path = external_ref.provider_key
    if isinstance(external_ref, ExternalTrack):
        provider_size = external_ref.provider_size
        provider_mime_type = external_ref.provider_mime_type
        checksum = external_ref.provider_checksum
        sha256 = external_ref.sha256
    else:
        raw_meta = external_ref.raw_metadata or {}
        if isinstance(raw_meta.get("display_path"), str):
            display_path = raw_meta["display_path"]
        raw_size = raw_meta.get("Size")
        try:
            provider_size = int(raw_size) if raw_size is not None else None
        except (TypeError, ValueError):
            provider_size = None

    return ExternalItemRef(
        provider_key=external_ref.provider_key,
        display_path=display_path,
        etag=external_ref.provider_etag,
        mtime=external_ref.provider_mtime,
        size=provider_size,
        mime_type=track.audio_mime_type or provider_mime_type,
        checksum=checksum,
        sha256=sha256,
        variant=variant,
    )


async def resolve_external_stream(
    session: AsyncSession,
    track_id: str,
    range_header: Optional[str] = None,
    *,
    user=None,
    variant: str = "audio",
) -> Optional[ExternalStream]:
    """Resolve an external byte stream for the given track, or return None.

    Candidate refs are tried in preference order (local file-backed first,
    cloud entities last); a candidate that reports itself gone is marked
    unavailable and the next one is attempted.
    """
    loaded = await _load_external_stream_request(session, track_id, range_header, user=user, variant=variant)
    if loaded is None:
        return None
    track, candidates = loaded

    stream: Optional[ExternalStream] = None
    for external_ref, config, adapter, item, range_tuple in candidates:
        try:
            stream = await adapter.open_stream(config, item, range=range_tuple)
        except ExternalItemNotFound as exc:
            await _mark_unavailable(session, external_ref.external_library, external_ref, exc)
            continue
        if stream is not None:
            break
    else:
        stream = None
    if stream is None:
        raise ExternalItemNotFound(f"External track {track_id} is not available")

    # Adopt the provider-reported content type the first time we see it.
    if stream.content_type and not track.audio_mime_type and variant == "audio":
        try:
            async with session.begin_nested():
                track.audio_mime_type = stream.content_type
        except Exception:
            logger.debug("Failed to persist audio_mime_type for track %s", track_id, exc_info=True)
    return stream


async def resolve_external_download_stream(
    session: AsyncSession,
    track_id: str,
    range_header: Optional[str] = None,
    *,
    user=None,
) -> Optional[ExternalStream]:
    """Resolve an external download stream, preferring ``download`` over ``open_stream``.

    Candidate refs are tried in preference order (local file-backed first,
    cloud entities last); a candidate that reports itself gone is marked
    unavailable and the next one is attempted.
    """
    loaded = await _load_external_stream_request(session, track_id, range_header, user=user)
    if loaded is None:
        return None
    _, candidates = loaded

    for external_ref, config, adapter, item, range_tuple in candidates:
        try:
            stream = await adapter.download(config, item)
        except UnsupportedExternalOperation:
            stream = None
        except ExternalItemNotFound as exc:
            await _mark_unavailable(session, external_ref.external_library, external_ref, exc)
            continue

        if stream is None:
            capabilities = (external_ref.external_library.capabilities or {}) if external_ref.external_library else {}
            if not (capabilities.get("read_bytes") or capabilities.get("stream_url")):
                continue
            try:
                stream = await adapter.open_stream(config, item, range=range_tuple)
            except ExternalItemNotFound as exc:
                await _mark_unavailable(session, external_ref.external_library, external_ref, exc)
                continue

        if stream is not None:
            return stream

    raise ExternalItemNotFound(f"External track {track_id} is not available")


async def _ensure_stream_temp_dir(config: SonghiveConfig) -> Path:
    """Return the configured temp directory, creating it if necessary."""
    temp_dir = config.external_libraries.stream_temp_dir
    if temp_dir is None:
        return Path(tempfile.gettempdir())
    path = Path(temp_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


_FTYP_MAJOR_BRAND_OFFSET = 8
_FTYP_AUDIO_BRANDS = {b"M4A ", b"M4B ", b"M4P "}


def _audio_ftyp_major_brand(header: bytes) -> Optional[bytes]:
    """
    Return the replacement ``ftyp`` major brand for an audio payload, or None.

    Audio-only MP4/M4A files frequently carry a generic ``isom``/``mp4*`` major
    brand, which content sniffers (libmagic, and therefore Fediverse media
    fetchers like Mastodon's Paperclip detector) report as ``video/mp4``
    regardless of the served Content-Type. Rewriting the major brand to
    ``M4A `` makes the same bytes sniff as ``audio/x-m4a`` without affecting
    decoding — the brand is advisory metadata.
    """
    if len(header) < 12:
        return None
    box_size = int.from_bytes(header[0:4], "big")
    if box_size < 16 or header[4:8] != b"ftyp":
        return None
    if header[8:12] in _FTYP_AUDIO_BRANDS:
        return None
    return b"M4A "


def _is_audio_content_type(content_type: Optional[str]) -> bool:
    return (content_type or "").lower().startswith("audio/")


def _normalize_audio_container_bytes(data: bytes, content_type: Optional[str]) -> bytes:
    """Rewrite the MP4 ``ftyp`` major brand to an audio brand when needed."""
    if not _is_audio_content_type(content_type):
        return data
    brand = _audio_ftyp_major_brand(data[:12])
    if brand is None:
        return data
    return data[:_FTYP_MAJOR_BRAND_OFFSET] + brand + data[12:]


async def _normalize_audio_container_path(path: Path, content_type: Optional[str]) -> Path:
    """Rewrite the MP4 ``ftyp`` major brand in a materialized file when needed."""
    if not _is_audio_content_type(content_type):
        return path
    async with aiofiles.open(path, "r+b") as handle:
        header = await handle.read(12)
        brand = _audio_ftyp_major_brand(header)
        if brand is not None:
            await handle.seek(_FTYP_MAJOR_BRAND_OFFSET)
            await handle.write(brand)
    return path


async def _collect_from_iterator(
    iterator: AsyncIterator[bytes],
    max_bytes: Optional[int],
    temp_dir: Path,
    chunk_size: int,
) -> Union[bytes, Path]:
    """Collect an async byte iterator into memory or a temp file if it exceeds the limit."""
    buffer = bytearray()
    temp_path: Optional[Path] = None
    temp_file = None
    try:
        async for chunk in iterator:
            if not chunk:
                continue
            if temp_file is None:
                buffer.extend(chunk)
                if max_bytes is not None and len(buffer) > max_bytes:
                    fd, name = tempfile.mkstemp(dir=temp_dir, prefix="external-")
                    os.close(fd)
                    temp_path = Path(name)
                    temp_file = await aiofiles.open(temp_path, "wb")
                    await temp_file.write(buffer)
                    buffer = bytearray()
            else:
                await temp_file.write(chunk)
    finally:
        if temp_file is not None:
            await temp_file.close()

    if temp_path is not None:
        return temp_path
    return bytes(buffer)


async def _collect_from_url(
    stream: ExternalStream,
    max_bytes: Optional[int],
    temp_dir: Path,
    chunk_size: int,
    config: SonghiveConfig,
) -> Union[bytes, Path]:
    """Fetch an external URL and collect the bytes into memory or a temp file."""
    timeout = httpx.Timeout(config.external_libraries.stream_proxy_timeout_seconds)
    buffer = bytearray()
    temp_path: Optional[Path] = None
    temp_file = None
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            async with client.stream("GET", cast(str, stream.url), headers=stream.headers) as resp:
                if resp.status_code == 404:
                    raise ExternalItemNotFound(
                        f"External URL not found: {stream.url}",
                        provider_key=cast(str, stream.url),
                    )
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes(chunk_size=chunk_size):
                    if not chunk:
                        continue
                    if temp_file is None:
                        buffer.extend(chunk)
                        if max_bytes is not None and len(buffer) > max_bytes:
                            fd, name = tempfile.mkstemp(dir=temp_dir, prefix="external-")
                            os.close(fd)
                            temp_path = Path(name)
                            temp_file = await aiofiles.open(temp_path, "wb")
                            await temp_file.write(buffer)
                            buffer = bytearray()
                    else:
                        await temp_file.write(chunk)
    finally:
        if temp_file is not None:
            await temp_file.close()

    if temp_path is not None:
        return temp_path
    return bytes(buffer)


async def collect_external_stream(
    stream: ExternalStream,
    config: SonghiveConfig,
) -> Union[bytes, Path]:
    """
    Materialize an external stream into bytes or a local temp file path.

    Audio-typed payloads in MP4 containers get their ``ftyp`` major brand
    normalized to ``M4A `` so remote content sniffers (e.g. Mastodon) classify
    them as audio. Non-temporary ``path`` streams are returned untouched —
    they reference files owned by the adapter (e.g. the local library) and
    must not be mutated.
    """
    if stream.kind == "path":
        path = cast(Path, stream.path)
        if stream.temporary:
            return await _normalize_audio_container_path(path, stream.content_type)
        return path

    temp_dir = await _ensure_stream_temp_dir(config)
    max_bytes = config.external_libraries.stream_max_proxy_bytes
    chunk_size = config.streaming.chunk_size

    if stream.kind == "iterator":
        payload = await _collect_from_iterator(
            cast(AsyncIterator[bytes], stream.iterator),
            max_bytes,
            temp_dir,
            chunk_size,
        )
    elif stream.kind == "url":
        payload = await _collect_from_url(stream, max_bytes, temp_dir, chunk_size, config)
    else:
        raise ValueError(f"Unsupported external stream kind: {stream.kind}")

    if isinstance(payload, Path):
        return await _normalize_audio_container_path(payload, stream.content_type)
    return _normalize_audio_container_bytes(payload, stream.content_type)
