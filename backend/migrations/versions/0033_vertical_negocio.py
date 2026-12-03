"""Rubro del negocio: `vertical` y `specialty`.

**Una columna de texto con CHECK, no un enum de PostgreSQL.** Los rubros de
lanzamiento son tres, pero el catalogo va a crecer y `ALTER TYPE ... ADD VALUE` no
es transaccional: cada rubro nuevo obligaria a una migracion especial que no puede
correr dentro de la transaccion del deploy. Con texto + CHECK, agregar un rubro es
tocar la lista de `app/modules/businesses/verticales.py` y una migracion que
reemplace el CHECK.

**`estetica` es el default.** Es el unico rubro que el producto atendia antes de
esta columna, asi que todas las filas existentes quedan con el valor correcto sin
backfill. `specialty` nace nullable: es copy, no una regla de negocio.

**El permiso de escritura es por columna.** `tempus_app` tiene SELECT sobre
`businesses` y UPDATE solo sobre una lista blanca (`0011`, ampliada en `0020` y
`0028`). Sin este `GRANT`, cambiar el rubro desde Configuracion fallaria con
"permission denied for table businesses" aunque la politica `businesses_write`
permita la fila.

**No se toca `tempus_create_business`.** La funcion `SECURITY DEFINER` tiene owner
y ACL hechos a mano (`0014`); cambiarle la firma obligaria a repetir ese trabajo y
romperia a cualquier llamador con la firma vieja. El alta escribe el rubro con un
`UPDATE` despues de poner el GUC de tenant, que es como ya escribe cualquier otro
campo del negocio.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033_vertical_negocio"
down_revision: str | None = "0032_snapshot_nombre_cliente"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _grant_if_exists(sql_grant: str, role_name: str) -> None:
    op.execute(
        f""" DO $do$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role_name}') THEN EXECUTE $g${sql_grant}$g$; END IF; END $do$; """
    )


def upgrade() -> None:
    op.add_column(
        "businesses",
        sa.Column(
            "vertical",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'estetica'"),
        ),
    )
    op.add_column("businesses", sa.Column("specialty", sa.Text(), nullable=True))
    op.create_check_constraint(
        "vertical_valido",
        "businesses",
        "vertical IN ('estetica', 'salud', 'profesional')",
    )
    _grant_if_exists(
        "GRANT UPDATE (vertical, specialty) ON businesses TO tempus_app",
        "tempus_app",
    )


def downgrade() -> None:
    _grant_if_exists(
        "REVOKE UPDATE (vertical, specialty) ON businesses FROM tempus_app",
        "tempus_app",
    )
    op.drop_constraint("vertical_valido", "businesses", type_="check")
    op.drop_column("businesses", "specialty")
    op.drop_column("businesses", "vertical")
