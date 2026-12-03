"""Presets por rubro: el unico lugar donde se decide como se llama cada cosa.

**Por que un registro y no `if vertical == "salud"` repartido por el codigo.** El
producto atiende tres rubros con el mismo motor, y lo unico que cambia entre uno y
otro es el vocabulario, algunos defaults y dos campos opcionales. Si cada pantalla
decidiera por su cuenta que "un paciente no es un cliente", agregar un rubro nuevo
seria buscar strings en treinta archivos y siempre quedaria uno sin tocar. Aca hay
una sola tabla; el frontend la recibe por la API y no la reimplementa.

**El rubro no es un enum de PostgreSQL.** Los valores viven en una columna `text`
con un `CHECK`, no en un tipo enumerado. `ALTER TYPE ... ADD VALUE` no es
transaccional (ver `app/models/enums.py`), y justamente este catalogo va a crecer:
cada rubro nuevo obligaria a una migracion especial. El `CHECK` y este modulo
validan lo mismo, y agregar un rubro es tocar una lista.

**Nada de SQLAlchemy ni de FastAPI en este modulo.** Es una tabla de datos pura,
importable desde un test, desde un schema de Pydantic y desde el servicio de
onboarding sin arrastrar dependencias.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Vertical(StrEnum):
    """Los rubros que el producto atiende hoy.

    Las claves son las que se guardan en `businesses.vertical` y viajan en la API.
    No se traducen ni se renombran: el dia que se necesite una etiqueta distinta,
    se cambia `PerfilVertical.nombre`, no la clave.
    """

    ESTETICA = "estetica"
    SALUD = "salud"
    PROFESIONAL = "profesional"


@dataclass(frozen=True, slots=True)
class Glosario:
    """Como se llama cada concepto en este rubro.

    Los plurales van explicitos y no se derivan agregando una "s": "profesional"
    hace "profesionales" y "reunión" hace "reuniones", pero un rubro futuro puede
    no seguir esa regla y el texto se veria mal en la pagina publica.
    """

    negocio: str
    profesional: str
    profesionales: str
    servicio: str
    servicios: str
    cliente: str
    clientes: str
    reserva: str
    reservas: str
    accion_reservar: str
    cualquier_profesional: str


@dataclass(frozen=True, slots=True)
class Defaults:
    """Valores con los que nace un negocio de este rubro.

    **Solo se aplican al crear.** Cambiar de rubro despues no los re-aplica: pisar
    la configuracion que el dueno ya ajusto seria un bug silencioso.
    """

    slot_interval_minutes: int = 15
    min_lead_minutes: int = 60
    cancellation_window_minutes: int = 120


@dataclass(frozen=True, slots=True)
class PerfilVertical:
    """Todo lo que cambia entre un negocio de estetica y uno de salud."""

    clave: Vertical
    nombre: str
    descripcion: str
    glosario: Glosario
    defaults: Defaults
    #: Si la pagina publica pide "motivo de consulta" al reservar.
    mostrar_motivo: bool
    #: Si la pagina publica pide "obra social / cobertura" al reservar.
    mostrar_cobertura: bool
    #: Ejemplos para el onboarding y la landing. No son datos: son texto de ayuda.
    ejemplos_servicios: tuple[str, ...]


_ESTETICA = PerfilVertical(
    clave=Vertical.ESTETICA,
    nombre="Estética y barbería",
    descripcion="Barberías, peluquerías, uñas, masajes y centros de estética.",
    glosario=Glosario(
        negocio="estudio",
        profesional="profesional",
        profesionales="profesionales",
        servicio="servicio",
        servicios="servicios",
        cliente="cliente",
        clientes="clientes",
        reserva="turno",
        reservas="turnos",
        accion_reservar="Reservar turno",
        cualquier_profesional="Cualquier profesional",
    ),
    defaults=Defaults(
        slot_interval_minutes=15,
        min_lead_minutes=60,
        cancellation_window_minutes=120,
    ),
    mostrar_motivo=False,
    mostrar_cobertura=False,
    ejemplos_servicios=("Corte de cabello", "Color", "Manicura"),
)

_SALUD = PerfilVertical(
    clave=Vertical.SALUD,
    nombre="Salud y consultorios",
    descripcion="Consultorios médicos, odontológicos, kinesiología y psicología.",
    glosario=Glosario(
        negocio="consultorio",
        profesional="especialista",
        profesionales="especialistas",
        servicio="consulta",
        servicios="consultas",
        cliente="paciente",
        clientes="pacientes",
        reserva="turno",
        reservas="turnos",
        accion_reservar="Pedir turno",
        cualquier_profesional="Cualquier especialista",
    ),
    defaults=Defaults(
        slot_interval_minutes=15,
        min_lead_minutes=120,
        cancellation_window_minutes=240,
    ),
    mostrar_motivo=True,
    mostrar_cobertura=True,
    ejemplos_servicios=("Consulta clínica", "Control", "Primera consulta"),
)

_PROFESIONAL = PerfilVertical(
    clave=Vertical.PROFESIONAL,
    nombre="Servicios profesionales",
    descripcion="Abogados, contadores, consultores y estudios profesionales.",
    glosario=Glosario(
        negocio="estudio",
        profesional="profesional",
        profesionales="profesionales",
        servicio="servicio",
        servicios="servicios",
        cliente="cliente",
        clientes="clientes",
        reserva="reunión",
        reservas="reuniones",
        accion_reservar="Agendar consulta",
        cualquier_profesional="Cualquier profesional",
    ),
    defaults=Defaults(
        slot_interval_minutes=30,
        min_lead_minutes=120,
        cancellation_window_minutes=240,
    ),
    mostrar_motivo=True,
    mostrar_cobertura=False,
    ejemplos_servicios=("Consulta inicial", "Asesoramiento", "Seguimiento"),
)

PERFILES: dict[Vertical, PerfilVertical] = {
    Vertical.ESTETICA: _ESTETICA,
    Vertical.SALUD: _SALUD,
    Vertical.PROFESIONAL: _PROFESIONAL,
}

#: El rubro que se usa cuando un cliente viejo no manda ninguno. Es el que el
#: producto ya atendia antes de existir esta columna, asi que es el default seguro.
DEFAULT = Vertical.ESTETICA


def normalizar(valor: str | Vertical | None) -> Vertical:
    """Convierte lo que llega por la API en un `Vertical`, o falla.

    Se aceptan mayusculas y espacios porque el selector del panel podria mandar
    `"Salud "` sin que eso sea un rubro distinto. Lo que no se acepta es un valor
    inventado: guardarlo dejaria un negocio con etiquetas que nadie definio.
    """
    if valor is None:
        return DEFAULT
    if isinstance(valor, Vertical):
        return valor
    limpio = str(valor).strip().lower()
    try:
        return Vertical(limpio)
    except ValueError:
        validos = ", ".join(clave.value for clave in Vertical)
        raise ValueError(f"Rubro desconocido: '{valor}'. Validos: {validos}.") from None


def perfil(valor: str | Vertical | None) -> PerfilVertical:
    """El perfil del rubro. Un valor desconocido levanta `ValueError`."""
    return PERFILES[normalizar(valor)]


def validar(valor: str) -> str:
    """Valida y devuelve la clave canonica, para los `field_validator` de Pydantic."""
    return normalizar(valor).value


def claves() -> tuple[str, ...]:
    """Las claves validas, en el orden en que se muestran en el selector."""
    return tuple(clave.value for clave in Vertical)


__all__ = [
    "DEFAULT",
    "PERFILES",
    "Defaults",
    "Glosario",
    "PerfilVertical",
    "Vertical",
    "claves",
    "normalizar",
    "perfil",
    "validar",
]
