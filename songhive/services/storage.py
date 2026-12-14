"""
Storage service: content-addressable media file management.
"""

import asyncio
import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import BinaryIO, List, Literal, Optional, Union, overload

import aiofiles
import aiofiles.os
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config.schema import StorageConfig
from ..models._enums import Visibility
from ..models.stored_file import StoredFile
from ..models.user import User
from ..storage.base import StorageBackend
from ..storage.exc import QuotaExceededError, is_unique_constraint_error
from .acl import apply_access_filter

# Storage prefix under which user-uploaded files are stored. Only rows under
# this prefix count against a user's upload quota: derived rows (``covers``,
# ``images``, ``transcoded``, ``purchases``, ``samples``, ``downloads``) also
# carry an ``owner_id`` but are not uploads.
UPLOAD_PREFIX = "files"


def resolve_upload_quota(user: Optional[User], config: StorageConfig) -> Optional[int]:
    """Return ``user``'s effective upload quota in bytes; ``None`` = unlimited.

    Admin users are never quota-limited. A ``NULL`` ``user.upload_quota``
    inherits the instance default (``storage.upload_quota``);
    ``UPLOAD_QUOTA_UNLIMITED`` (-1) opts the user out of any quota.
    """
    if user is None or user.is_admin:
        return None
    if user.upload_quota is not None:
        return None if user.upload_quota < 0 else user.upload_quota
    return config.upload_quota


async def get_upload_usage(session: AsyncSession, owner_id: str) -> int:
    """Return the stored bytes currently charged to ``owner_id``'s upload quota."""
    result = await session.scalar(
        select(func.coalesce(func.sum(StoredFile.size), 0)).where(
            StoredFile.owner_id == owner_id,
            StoredFile.storage_path.like(f"{UPLOAD_PREFIX}/%"),
        )
    )
    return int(result or 0)


class StorageService:
    """
    Service layer for storing, retrieving, and deleting media files.

    The service computes a SHA-256 hash of the uploaded content, builds a
    content-addressable storage path, and avoids storing duplicate content.
    """  # noqa: E501

    CHUNK_SIZE = 64 * 1024

    @staticmethod
    def _is_unique_constraint_error(exc: IntegrityError) -> bool:
        """Return True when an IntegrityError is a uniqueness constraint violation."""
        return is_unique_constraint_error(exc)

    def __init__(self, backend: StorageBackend, config: StorageConfig):
        self.backend = backend
        self.config = config

    def _rewind(self, file: BinaryIO) -> None:
        """Seek the stream back to the start when possible."""
        try:
            file.seek(0)
        except (OSError, AttributeError):
            pass

    async def _write_and_hash(self, file: BinaryIO, dest_path: Path) -> tuple[str, int]:
        """
        Stream ``file`` to ``dest_path`` in chunks while computing SHA-256.

        The source read is offloaded to a worker thread so the event loop is
        not blocked by synchronous I/O. Returns the hex digest and total number
        of bytes written.
        """
        hasher = hashlib.sha256()
        total = 0

        async with aiofiles.open(dest_path, "wb") as dest:
            while True:
                chunk = await asyncio.to_thread(file.read, self.CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                hasher.update(chunk)
                await dest.write(chunk)

        return hasher.hexdigest(), total

    async def _check_upload_quota(
        self,
        session: AsyncSession,
        owner_id: str,
        incoming_size: int,
    ) -> None:
        """Raise ``QuotaExceededError`` if ``owner_id``'s quota can't fit the file."""
        owner = await session.get(User, owner_id)
        quota = resolve_upload_quota(owner, self.config)
        if quota is None:
            return
        used = await get_upload_usage(session, owner_id)
        if used + incoming_size > quota:
            raise QuotaExceededError(quota=quota, used=used, incoming=incoming_size)

    @overload
    async def store_file(
        self,
        session: AsyncSession,
        file: BinaryIO,
        content_type: str,
        *,
        original_filename: Optional[str] = None,
        prefix: str = UPLOAD_PREFIX,
        owner_id: Optional[str] = None,
        visibility: str = Visibility.PRIVATE.value,
        content_hash: Optional[str] = None,
        return_duplicate: Literal[False] = False,
        enforce_quota: bool = False,
    ) -> StoredFile: ...

    @overload
    async def store_file(
        self,
        session: AsyncSession,
        file: BinaryIO,
        content_type: str,
        *,
        original_filename: Optional[str] = None,
        prefix: str = UPLOAD_PREFIX,
        owner_id: Optional[str] = None,
        visibility: str = Visibility.PRIVATE.value,
        content_hash: Optional[str] = None,
        return_duplicate: Literal[True] = True,
        enforce_quota: bool = False,
    ) -> tuple[StoredFile, bool]: ...

    async def store_file(
        self,
        session: AsyncSession,
        file: BinaryIO,
        content_type: str,
        *,
        original_filename: Optional[str] = None,
        prefix: str = UPLOAD_PREFIX,
        owner_id: Optional[str] = None,
        visibility: str = Visibility.PRIVATE.value,
        content_hash: Optional[str] = None,
        return_duplicate: bool = False,
        enforce_quota: bool = False,
    ) -> Union[StoredFile, tuple[StoredFile, bool]]:
        """
        Store a file in a content-addressable layout and return a ``StoredFile``.

        The returned instance is added to the session and flushed.  Callers are
        still responsible for committing.  ``owner_id`` and ``visibility`` only
        apply to newly created rows.  If the content already exists, the
        existing ``StoredFile`` is returned without modification.

        Set ``return_duplicate=True`` to also receive a boolean that is ``True``
        when the existing row was returned.

        Set ``enforce_quota=True`` for user-initiated uploads: when the bytes
        are new (not a content duplicate), the owner's effective upload quota
        is checked before anything is persisted and ``QuotaExceededError`` is
        raised if the file does not fit. Duplicate content is never charged.
        """
        self._rewind(file)

        fd, tmp_name = tempfile.mkstemp()
        os.close(fd)
        os.chmod(tmp_name, stat.S_IRUSR | stat.S_IWUSR)
        tmp_path = Path(tmp_name)

        try:
            file_hash, size = await self._write_and_hash(file, tmp_path)
            hash_hex = content_hash if content_hash is not None else file_hash
            path = f"{prefix}/{hash_hex[:2]}/{hash_hex[2:4]}/{hash_hex}"

            existing = await session.scalar(select(StoredFile).where(StoredFile.sha256 == hash_hex))
            if existing is not None:
                if return_duplicate:
                    return existing, True
                return existing

            if enforce_quota and owner_id is not None:
                await self._check_upload_quota(session, owner_id, size)

            if not await self.backend.exists(path):
                with open(tmp_path, "rb") as f:
                    await self.backend.store(f, path, content_type=content_type)

            stored_file = StoredFile(
                storage_path=path,
                storage_backend=self.config.backend,
                content_type=content_type,
                size=size,
                sha256=hash_hex,
                original_filename=original_filename,
                owner_id=owner_id,
                visibility=visibility,
            )

            try:
                async with session.begin_nested():
                    session.add(stored_file)
                    await session.flush()
            except IntegrityError as exc:
                if not self._is_unique_constraint_error(exc):
                    raise
                existing = await session.scalar(select(StoredFile).where(StoredFile.sha256 == hash_hex))
                if existing is not None:
                    if return_duplicate:
                        return existing, True
                    return existing
                raise

            if return_duplicate:
                return stored_file, False
            return stored_file
        finally:
            if await aiofiles.os.path.exists(tmp_path):
                await aiofiles.os.remove(tmp_path)

    async def get_url(self, stored_file: StoredFile) -> str:
        """Return a stable API-relative download URL for a stored file."""
        return f"/api/v1/files/{stored_file.id}/download"

    async def delete_file(self, stored_file: StoredFile) -> bool:
        """Delete a stored file's backing object."""
        return await self.backend.delete(stored_file.storage_path)


async def list_files(
    session: AsyncSession,
    *,
    q: Optional[str] = None,
    user: Optional[User] = None,
    limit: int = 20,
    offset: int = 0,
) -> List[StoredFile]:
    """List stored files visible to ``user``."""
    stmt = select(StoredFile)
    if q:
        stmt = stmt.where(StoredFile.original_filename.ilike(f"%{q}%"))
    stmt = apply_access_filter(stmt, StoredFile, user, "file")
    stmt = stmt.order_by(StoredFile.created_at.desc())
    stmt = stmt.offset(offset).limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def count_files(
    session: AsyncSession,
    *,
    q: Optional[str] = None,
    user: Optional[User] = None,
) -> int:
    """Return the total number of stored files visible to ``user``."""
    stmt = select(StoredFile)
    if q:
        stmt = stmt.where(StoredFile.original_filename.ilike(f"%{q}%"))
    stmt = apply_access_filter(stmt, StoredFile, user, "file")
    result = await session.execute(select(func.count()).select_from(stmt.subquery()))
    return result.scalar() or 0


async def audio_hash(file_path: Path) -> str:
    """
    Compute a SHA-256 hash of the raw audio bitstream only.

    Container metadata such as tags and cover art are ignored, so two files
    with identical audio content but different metadata produce the same hash.
    """
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin,
        "-i",
        str(file_path),
        "-map",
        "0:a:0",
        "-c",
        "copy",
        "-f",
        "streamhash",
        "-hash",
        "sha256",
        "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed with return code {proc.returncode}: {stderr.decode(errors='replace')}")

    for line in stdout.decode(errors="replace").splitlines():
        line = line.strip()
        # FFmpeg emits either ``hash=<value>`` or the streamhash CSV form
        # ``<stream>, <size>, <hash>``; comments and metadata start with ``#``.
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            return line.split("=", 1)[1].strip()
        fields = [field.strip() for field in line.split(",")]
        if len(fields) >= 3:
            return fields[-1]
    raise RuntimeError(f"unexpected ffmpeg streamhash output: {stdout!r}")
