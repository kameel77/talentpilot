"""Add HNSW pgvector indexes on knowledge_items and user_queries.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-08 11:50:00.000000
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_knowledge_items_embedding_hnsw "
            "ON knowledge_items USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_user_queries_embedding_hnsw "
            "ON user_queries USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_user_queries_scope "
            "ON user_queries (organization_id, target_user_id, language)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_user_queries_scope")
        op.execute("DROP INDEX IF EXISTS ix_user_queries_embedding_hnsw")
        op.execute("DROP INDEX IF EXISTS ix_knowledge_items_embedding_hnsw")
