"""Esquema inicial de proyectos, trabajadores, usuarios, visitas y planes.

Revision ID: 0001_initial
Revises: None

Para bases vacías. Una base existente necesita comprobar su esquema y respaldarse
antes de decidir su adopción; esta revisión no hace un stamp ni borra tablas previas.
Los valores UUID y defaults de negocio siguen siendo responsabilidad del ORM.
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "proyectos",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("nombre", sa.String(255), nullable=False),
        sa.Column("sede_central", sa.String(500), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "trabajadores",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("proyecto_id", sa.String(36), nullable=False),
        sa.Column("nombre", sa.String(255), nullable=False),
        sa.Column("turno_1_inicio", sa.String(5), nullable=False),
        sa.Column("turno_1_fin", sa.String(5), nullable=False),
        sa.Column("turno_2_inicio", sa.String(5), nullable=True),
        sa.Column("turno_2_fin", sa.String(5), nullable=True),
        sa.ForeignKeyConstraint(["proyecto_id"], ["proyectos.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trabajadores_proyecto_id", "trabajadores", ["proyecto_id"])
    op.create_table(
        "usuarios",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("proyecto_id", sa.String(36), nullable=False),
        sa.Column("nombre", sa.String(255), nullable=False),
        sa.Column("direccion", sa.String(500), nullable=False),
        sa.Column("restriccion", sa.String(10), nullable=False),
        sa.Column("trabajadores_fijos", sa.JSON(), nullable=True),
        sa.Column("trabajadores_preferidos", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["proyecto_id"], ["proyectos.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usuarios_proyecto_id", "usuarios", ["proyecto_id"])
    op.create_table(
        "planificaciones",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("proyecto_id", sa.String(36), nullable=False),
        sa.Column("creada_en", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("parametros", sa.JSON(), nullable=False),
        sa.Column("calendario", sa.JSON(), nullable=False),
        sa.Column("resumen", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["proyecto_id"], ["proyectos.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_planificaciones_proyecto_id", "planificaciones", ["proyecto_id"])
    op.create_table(
        "visitas_usuario",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("usuario_id", sa.String(36), nullable=False),
        sa.Column("dia_semana", sa.String(15), nullable=False),
        sa.Column("hora", sa.String(5), nullable=False),
        sa.Column("duracion_minutos", sa.Integer(), nullable=False),
        sa.Column("flexibilidad_minutos", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_visitas_usuario_usuario_id", "visitas_usuario", ["usuario_id"])


def downgrade() -> None:
    op.drop_index("ix_visitas_usuario_usuario_id", table_name="visitas_usuario")
    op.drop_table("visitas_usuario")
    op.drop_index("ix_planificaciones_proyecto_id", table_name="planificaciones")
    op.drop_table("planificaciones")
    op.drop_index("ix_usuarios_proyecto_id", table_name="usuarios")
    op.drop_table("usuarios")
    op.drop_index("ix_trabajadores_proyecto_id", table_name="trabajadores")
    op.drop_table("trabajadores")
    op.drop_table("proyectos")
