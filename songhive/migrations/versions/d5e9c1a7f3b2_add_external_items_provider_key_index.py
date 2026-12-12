"""add external_items provider_key index for cross-library dedup

Cross-library track deduplication matches incoming provider items against
``ExternalItem`` rows from *any* library by ``(kind, provider_key)`` (joined
to the library's ``provider_type``). The existing unique constraint index
leads with ``external_library_id``, so the match needs its own index.

Revision ID: d5e9c1a7f3b2
Revises: 62a0eeaa24cb
Create Date: 2026-12-11 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

from songhive.migrations.utils import index_exists

# revision identifiers, used by Alembic.
revision: str = "d5e9c1a7f3b2"
down_revision: Union[str, Sequence[str], None] = "62a0eeaa24cb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Index ``external_items (kind, provider_key)`` for cross-library lookups."""
    if not index_exists("ix_external_items_provider_key", "external_items"):
        op.create_index(
            "ix_external_items_provider_key",
            "external_items",
            ["kind", "provider_key"],
        )


def downgrade() -> None:
    """Drop the cross-library dedup lookup index."""
    if index_exists("ix_external_items_provider_key", "external_items"):
        op.drop_index("ix_external_items_provider_key", table_name="external_items")
