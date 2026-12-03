"""Campos opcionales de la reserva para rubros de salud y profesionales.

`motivo_consulta` y `cobertura` son **datos operativos del turno**, no una ficha
clinica: texto libre, opcional, y visible para el negocio que lo recibe. Viven en
`bookings` y no en `customers` porque la cobertura puede cambiar entre un turno y
el siguiente, y porque el motivo es de esa consulta.

**No hacen falta grants nuevos.** A diferencia de `businesses`, `bookings` tiene
INSERT/UPDATE a nivel de tabla para `tempus_app`; una columna nueva queda cubierta
por el permiso existente. La RLS de tenant tampoco cambia: la fila ya lleva
`business_id`.

Las columnas nacen nullable para que las reservas existentes y los inserts
directos de tests sigan funcionando sin backfill: no hay un valor correcto que
inventar para un turno que se tomo antes de que el campo existiera.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_campos_reserva_vertical"
down_revision: str | None = "0033_vertical_negocio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("motivo_consulta", sa.Text(), nullable=True))
    op.add_column("bookings", sa.Column("cobertura", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("bookings", "cobertura")
    op.drop_column("bookings", "motivo_consulta")
