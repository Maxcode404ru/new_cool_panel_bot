from alembic import op
import sqlalchemy as sa


revision = "080"
down_revision = "079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_ticket_message_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "message_id",
            sa.Integer(),
            sa.ForeignKey("support_ticket_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("content_type", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("message_id", "position", name="uq_support_ticket_message_images_position"),
    )
    op.create_index(
        "ix_support_ticket_message_images_message_id", "support_ticket_message_images", ["message_id"]
    )
    op.execute(
        """
        INSERT INTO support_ticket_message_images (message_id, position, data, content_type, size_bytes, created_at)
        SELECT id, 0, image_data, COALESCE(image_content_type, 'application/octet-stream'),
               COALESCE(image_size_bytes, octet_length(image_data)), created_at
        FROM support_ticket_messages
        WHERE image_data IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE support_ticket_messages
        SET image_data = NULL, image_content_type = NULL, image_size_bytes = NULL
        WHERE image_data IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE support_ticket_messages AS m
        SET image_data = i.data, image_content_type = i.content_type, image_size_bytes = i.size_bytes
        FROM support_ticket_message_images AS i
        WHERE i.message_id = m.id AND i.position = 0
        """
    )
    op.drop_index("ix_support_ticket_message_images_message_id", table_name="support_ticket_message_images")
    op.drop_table("support_ticket_message_images")
