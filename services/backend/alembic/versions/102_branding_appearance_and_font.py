from alembic import op
import sqlalchemy as sa


revision = "102"
down_revision = "101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project_branding",
        sa.Column("theme", sa.String(length=16), server_default=sa.text("'auto'"), nullable=False),
    )
    op.add_column(
        "project_branding",
        sa.Column("background", sa.String(length=32), server_default=sa.text("'off'"), nullable=False),
    )
    op.add_column(
        "project_branding",
        sa.Column("accent_color", sa.String(length=7), server_default=sa.text("'#7f1d1d'"), nullable=False),
    )
    op.add_column(
        "project_branding",
        sa.Column("accent_mid_color", sa.String(length=7), server_default=sa.text("'#670000'"), nullable=False),
    )
    op.add_column(
        "project_branding",
        sa.Column(
            "accent_bright_color", sa.String(length=7), server_default=sa.text("'#dc2626'"), nullable=False
        ),
    )
    op.add_column(
        "project_branding",
        sa.Column("font", sa.String(length=16), server_default=sa.text("'geist-sans'"), nullable=False),
    )
    op.add_column("project_branding", sa.Column("custom_font_data", sa.LargeBinary(), nullable=True))
    op.add_column(
        "project_branding",
        sa.Column(
            "custom_font_revision_counter", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "project_branding", sa.Column("custom_font_name", sa.String(length=120), nullable=True)
    )
    op.alter_column(
        "project_branding",
        "name",
        server_default=sa.text("'VPN PROJECT'"),
        existing_type=sa.String(length=80),
        existing_nullable=False,
    )
    op.execute(
        sa.text(
            "UPDATE project_branding SET name = 'VPN PROJECT' WHERE name = 'TWENTUR VPN'"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE project_branding SET name = 'TWENTUR VPN' WHERE name = 'VPN PROJECT'"
        )
    )
    op.alter_column(
        "project_branding",
        "name",
        server_default=sa.text("'TWENTUR VPN'"),
        existing_type=sa.String(length=80),
        existing_nullable=False,
    )
    op.drop_column("project_branding", "custom_font_name")
    op.drop_column("project_branding", "custom_font_revision_counter")
    op.drop_column("project_branding", "custom_font_data")
    op.drop_column("project_branding", "font")
    op.drop_column("project_branding", "accent_bright_color")
    op.drop_column("project_branding", "accent_mid_color")
    op.drop_column("project_branding", "accent_color")
    op.drop_column("project_branding", "background")
    op.drop_column("project_branding", "theme")
