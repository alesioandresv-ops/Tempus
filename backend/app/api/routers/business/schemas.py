"""Esquemas de entrada y salida del panel del negocio.

Tres reglas que hacen que estos esquemas no sean solo "el modelo con `Optional`":

1. **`extra="forbid"` en todo lo que llega del cliente.** Un typo en el nombre de
   un campo (`"duracion_minutes"` en vez de `"duration_minutes"`) con la
   configuracion por defecto de Pydantic se ignora en silencio: la peticion vuelve
   200 y el campo nunca se guarda. Prohibir los extras convierte el typo en un 422
   con el nombre del campo, que es justo el error que se puede corregir.

2. **`None` significa "no lo toques", no "borralo".** Es lo que hace que un `PATCH`
   del panel pueda mandar solo los campos que el usuario toco. Borrar un campo es
   una accion distinta, porque es destructiva y no deberia ser el efecto
   secundario de editar otra cosa.

3. **Los `field_validator` repiten lo que valida el servicio, y esta bien.** El
   servicio valida porque es la garantia; el esquema valida porque es la
   respuesta rapida y el mensaje util. Que esten los dos no es duplicacion
   inutil: si alguien llama al servicio desde un worker, desde un import de datos o
   desde un test, la validacion sigue estando.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from itertools import pairwise

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.models.enums import (
    BlockKind,
    BookingEventType,
    BookingSource,
    BookingStatus,
    TimeOffKind,
    TimeOffStatus,
)
from app.modules.businesses import verticales
from app.modules.professionals.service import WHATSAPP_RE
from app.modules.services.service import DURACIONES_PERMITIDAS

# --------------------------------------------------------------------------- #
# Negocio
# --------------------------------------------------------------------------- #


class NegocioPatch(BaseModel):
    """Cambios parciales de la configuracion del negocio."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2048)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    locale: str | None = Field(default=None, min_length=2, max_length=16)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    phone_e164: str | None = Field(default=None, min_length=8, max_length=20)
    address_text: str | None = Field(default=None, max_length=512)
    brand_color: str | None = Field(default=None, max_length=32)
    slot_interval_minutes: int | None = Field(default=None, ge=5, le=240)
    min_lead_minutes: int | None = Field(default=None, ge=0, le=720)
    max_advance_days: int | None = Field(default=None, ge=1, le=365)
    cancellation_window_minutes: int | None = Field(default=None, ge=0, le=10080)
    slug: str | None = Field(default=None, min_length=3, max_length=48)
    vertical: str | None = Field(default=None, max_length=32)
    specialty: str | None = Field(default=None, max_length=120)

    @field_validator("vertical")
    @classmethod
    def _rubro(cls, v: str | None) -> str | None:
        if v is None:
            return v
        try:
            return verticales.validar(v)
        except ValueError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("specialty")
    @classmethod
    def _especialidad(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip() or None

    @field_validator("name")
    @classmethod
    def _nombre(cls, v: str | None) -> str | None:
        if v is None:
            return v
        limpio = v.strip()
        if not limpio:
            raise ValueError("el nombre no puede quedar vacio despues de espacios")
        return limpio

    @field_validator("currency")
    @classmethod
    def _moneda(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return v.strip().upper()


class NegocioOut(BaseModel):
    """Configuracion del negocio, tal como la ve su administrador."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    description: str | None
    vertical: str
    specialty: str | None
    timezone: str
    locale: str
    currency: str
    phone_e164: str | None
    address_text: str | None
    brand_color: str | None
    slot_interval_minutes: int
    min_lead_minutes: int
    max_advance_days: int
    cancellation_window_minutes: int
    status: str
    created_at: dt.datetime


class SlugDisponibleOut(BaseModel):
    """Respuesta del chequeo de slug, para el selector del onboarding."""

    slug: str
    disponible: bool


# --------------------------------------------------------------------------- #
# Servicios
# --------------------------------------------------------------------------- #


class ServicioCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1024)
    duration_minutes: int = Field(ge=1, le=480)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(min_length=3, max_length=3)
    color: str | None = Field(default=None, max_length=32)
    sort_order: int | None = Field(default=None, ge=0, le=10_000)

    @field_validator("currency")
    @classmethod
    def _moneda(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("duration_minutes")
    @classmethod
    def _duracion(cls, v: int) -> int:
        # Misma lista que el servicio (`DURACIONES_PERMITIDAS`): el esquema
        # valida para el 422 rapido, el servicio para la garantia.
        if v not in DURACIONES_PERMITIDAS:
            raise ValueError(f"debe ser una de: {', '.join(str(d) for d in DURACIONES_PERMITIDAS)}")
        return v

    @field_validator("price")
    @classmethod
    def _precio(cls, v: Decimal) -> Decimal:
        # Sin esto, un `Decimal` de la base como `Decimal('30.5')` y el que manda el
        # cliente como `Decimal('30.50')` se guardan distinto y el panel ve un
        # cambio de precio que no existio.
        return v.quantize(Decimal("0.01"))


class ServicioPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1024)
    duration_minutes: int | None = Field(default=None, ge=1, le=480)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    color: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)

    @field_validator("currency")
    @classmethod
    def _moneda(cls, v: str | None) -> str | None:
        return v.strip().upper() if v is not None else None

    @field_validator("duration_minutes")
    @classmethod
    def _duracion(cls, v: int | None) -> int | None:
        # Misma lista que el servicio (`DURACIONES_PERMITIDAS`).
        if v is not None and v not in DURACIONES_PERMITIDAS:
            raise ValueError(f"debe ser una de: {', '.join(str(d) for d in DURACIONES_PERMITIDAS)}")
        return v

    @field_validator("price")
    @classmethod
    def _precio(cls, v: Decimal | None) -> Decimal | None:
        return v.quantize(Decimal("0.01")) if v is not None else None


class ServicioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    duration_minutes: int
    price: Decimal
    currency: str
    color: str | None
    is_active: bool
    sort_order: int
    archived_at: dt.datetime | None


class CoberturaServicioOut(BaseModel):
    """Un servicio del negocio y cuantos profesionales pueden hacerlo.

    Es lo que le permite al panel avisar "este servicio no lo hace nadie" antes
    de que lo descubra un cliente.
    """

    model_config = ConfigDict(from_attributes=True)

    service_id: uuid.UUID
    nombre: str
    profesionales_elegibles: int


# --------------------------------------------------------------------------- #
# Profesionales
# --------------------------------------------------------------------------- #


class ProfesionalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=160)
    bio: str | None = Field(default=None, max_length=2048)
    color: str | None = Field(default=None, max_length=32)
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    whatsapp: str | None = Field(default=None, max_length=15)
    avatar_url: str | None = Field(default=None, max_length=2048)

    @field_validator("whatsapp")
    @classmethod
    def _whatsapp(cls, v: str | None) -> str | None:
        # Mismo patron que el servicio (`WHATSAPP_RE`): el esquema
        # valida para el 422 rapido, el servicio para la garantia.
        # Vacio se deja vacio a proposito: `model_dump(exclude_unset=True)`
        # del PATCH distingue "no se mando" de "se mando vacio", y el
        # servicio es el que convierte vacio en NULL (el CHECK de la
        # base no aceptaria "").
        if v is None:
            return v
        limpio = v.strip()
        if limpio and WHATSAPP_RE.fullmatch(limpio) is None:
            raise ValueError("digitos E.164 sin '+': de 7 a 15 digitos, sin cero al inicio")
        return limpio

    @field_validator("avatar_url")
    @classmethod
    def _avatar(cls, v: str | None) -> str | None:
        if v is None:
            return v
        limpio = v.strip()
        if limpio and not limpio.lower().startswith(("http://", "https://")):
            raise ValueError("tiene que empezar con http:// o https://")
        return limpio


class ProfesionalPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    bio: str | None = Field(default=None, max_length=2048)
    color: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    whatsapp: str | None = Field(default=None, max_length=15)
    avatar_url: str | None = Field(default=None, max_length=2048)

    @field_validator("whatsapp")
    @classmethod
    def _whatsapp(cls, v: str | None) -> str | None:
        # Mismo patron que el servicio (`WHATSAPP_RE`). Vacio se deja
        # vacio: es la forma de borrar el campo (ver ProfesionalCreate).
        if v is None:
            return v
        limpio = v.strip()
        if limpio and WHATSAPP_RE.fullmatch(limpio) is None:
            raise ValueError("digitos E.164 sin '+': de 7 a 15 digitos, sin cero al inicio")
        return limpio

    @field_validator("avatar_url")
    @classmethod
    def _avatar(cls, v: str | None) -> str | None:
        if v is None:
            return v
        limpio = v.strip()
        if limpio and not limpio.lower().startswith(("http://", "https://")):
            raise ValueError("tiene que empezar con http:// o https://")
        return limpio


class ProfesionalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str
    bio: str | None
    color: str | None
    whatsapp: str | None
    avatar_url: str | None
    is_active: bool
    sort_order: int
    archived_at: dt.datetime | None


class AsignacionServicioIn(BaseModel):
    """Un servicio que puede hacer un profesional, con overrides opcionales."""

    model_config = ConfigDict(extra="forbid")

    service_id: uuid.UUID
    custom_duration_minutes: int | None = Field(default=None, ge=5, le=480)
    custom_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @field_validator("custom_price")
    @classmethod
    def _precio(cls, v: Decimal | None) -> Decimal | None:
        return v.quantize(Decimal("0.01")) if v is not None else None


class AsignacionesIn(BaseModel):
    """Conjunto completo de servicios de un profesional. Reemplaza, no agrega."""

    model_config = ConfigDict(extra="forbid")

    servicios: list[AsignacionServicioIn] = Field(default_factory=list, max_length=200)


class AsignacionServicioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    service_id: uuid.UUID
    is_active: bool
    custom_duration_minutes: int | None
    custom_price: Decimal | None


# --------------------------------------------------------------------------- #
# Horarios
# --------------------------------------------------------------------------- #


class VentanaIn(BaseModel):
    """Una ventana de horario dentro de un dia."""

    model_config = ConfigDict(extra="forbid")

    start: dt.time
    end: dt.time

    @field_validator("end")
    @classmethod
    def _termina_despues(cls, v: dt.time, info) -> dt.time:
        inicio = info.data.get("start")
        if inicio is not None and v <= inicio:
            raise ValueError("la ventana tiene que terminar despues de empezar")
        return v


class DiaHorarioIn(BaseModel):
    """El horario de un dia: cero o mas ventanas.

    Un dia sin ventanas es un dia cerrado. No hay un `abierto: bool`: la ausencia de
    ventanas ya lo dice, y un flag mas es un segundo lugar donde la respuesta puede
    ser contradictoria (`abierto=true` con cero ventanas).
    """

    model_config = ConfigDict(extra="forbid")

    #: 0 = lunes ... 6 = domingo. El mismo indice que usa la base, y no la
    #: enumeracion de Python, que no coincide.
    weekday: int = Field(ge=0, le=6)
    windows: list[VentanaIn] = Field(default_factory=list, max_length=12)

    @field_validator("windows")
    @classmethod
    def _sin_solapadas(cls, v: list[VentanaIn]) -> list[VentanaIn]:
        """Rechaza ventanas que se pisan.

        Sin este chequeo el backend acepta `09:00-13:00` y `11:00-15:00` y guarda dos
        filas que, leidas de vuelta, producen una semana con huecos imposibles. La
        base no lo restringe porque el orden de las ventanas lo define
        `window_index`; que dos de ellas se pisen es un error de la peticion.
        """
        ordenadas = sorted(v, key=lambda w: w.start)
        for anterior, siguiente in pairwise(ordenadas):
            if siguiente.start < anterior.end:
                raise ValueError(
                    f"las ventanas {anterior.start}-{anterior.end} y "
                    f"{siguiente.start}-{siguiente.end} se pisan"
                )
        return ordenadas


class SemanaHorarioIn(BaseModel):
    """La semana completa. Reemplaza todo lo que hubiera."""

    model_config = ConfigDict(extra="forbid")

    dias: list[DiaHorarioIn] = Field(default_factory=list, max_length=7)

    @field_validator("dias")
    @classmethod
    def _sin_dias_repetidos(cls, v: list[DiaHorarioIn]) -> list[DiaHorarioIn]:
        vistos = [d.weekday for d in v]
        if len(set(vistos)) != len(vistos):
            raise ValueError("hay dias repetidos en la semana")
        return v


class VentanaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    start: dt.time
    end: dt.time


class DiaHorarioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    weekday: int
    windows: list[VentanaOut]


class SemanaHorarioOut(BaseModel):
    dias: list[DiaHorarioOut]


class HorarioProfesionalOut(BaseModel):
    """El horario propio del profesional y si esta heredando el del negocio.

    `hereda` viaja explicito ademas del estado de las ventanas. El frontend no puede
    deducirlo de "no hay ventanas": cero ventanas tambien es un horario valido --
    un profesional que no atiende ningun dia. Sin el campo, el panel no puede
    distinguir "no tengo horario propio" de "atiendo cero horas".
    """

    hereda: bool
    dias: list[DiaHorarioOut]


# --------------------------------------------------------------------------- #
# Excepciones, feriados, ausencias y bloqueos
# --------------------------------------------------------------------------- #


class ExcepcionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_date: dt.date
    is_closed: bool
    reason: str | None = Field(default=None, max_length=200)
    windows: list[VentanaIn] = Field(default_factory=list, max_length=12)

    @field_validator("windows")
    @classmethod
    def _coherente(cls, v: list[VentanaIn], info) -> list[VentanaIn]:
        if info.data.get("is_closed") is True and v:
            raise ValueError("un dia cerrado no puede tener ventanas de horario")
        return sorted(v, key=lambda w: w.start)


class ExcepcionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    local_date: dt.date
    is_closed: bool
    reason: str | None


class FeriadoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_date: dt.date
    name: str = Field(min_length=1, max_length=200)


class FeriadoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    local_date: dt.date
    name: str


class AusenciaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    professional_id: uuid.UUID
    kind: TimeOffKind = TimeOffKind.VACATION
    status: TimeOffStatus = TimeOffStatus.APPROVED
    starts_at: dt.datetime
    ends_at: dt.datetime
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("ends_at")
    @classmethod
    def _termina_despues(cls, v: dt.datetime, info) -> dt.datetime:
        inicio = info.data.get("starts_at")
        if inicio is not None and v <= inicio:
            raise ValueError("la ausencia tiene que terminar despues de empezar")
        return v


class AusenciaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    professional_id: uuid.UUID
    kind: TimeOffKind
    status: TimeOffStatus
    starts_at: dt.datetime
    ends_at: dt.datetime
    reason: str | None


class BloqueoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starts_at: dt.datetime
    ends_at: dt.datetime
    kind: BlockKind = BlockKind.BLOCKED
    #: `None` bloquea a todo el negocio, no a un profesional.
    professional_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("ends_at")
    @classmethod
    def _termina_despues(cls, v: dt.datetime, info) -> dt.datetime:
        inicio = info.data.get("starts_at")
        if inicio is not None and v <= inicio:
            raise ValueError("el bloqueo tiene que terminar despues de empezar")
        return v


class BloqueoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    professional_id: uuid.UUID | None
    kind: BlockKind
    starts_at: dt.datetime
    ends_at: dt.datetime
    reason: str | None


# --------------------------------------------------------------------------- #
# Reservas
# --------------------------------------------------------------------------- #


class ReservaOut(BaseModel):
    """Una reserva para el listado del panel."""

    id: uuid.UUID
    status: BookingStatus
    source: BookingSource
    starts_at: dt.datetime
    ends_at: dt.datetime
    local_date: dt.date
    duration_minutes: int
    price_snapshot: Decimal
    currency: str
    service_id: uuid.UUID
    professional_id: uuid.UUID
    customer_id: uuid.UUID
    notes: str | None
    # Datos operativos del turno en rubros de salud/profesionales. Texto libre y
    # opcional; no son historia clinica. La respuesta publica de la reserva no los
    # expone: el link `/r/{token}` se comparte.
    motivo_consulta: str | None = None
    cobertura: str | None = None
    cancel_reason: str | None
    cancelled_at: dt.datetime | None
    created_at: dt.datetime
    # Nombres desnormalizados para pintar la fila sin una consulta por reserva.
    servicio_nombre: str | None = None
    profesional_nombre: str | None = None
    cliente_nombre: str | None = None
    cliente_telefono: str | None = None


class ReservaPagina(BaseModel):
    """Pagina de reservas con el total, para que el panel pueda paginar de verdad."""

    items: list[ReservaOut]
    total: int
    limite: int
    offset: int


class ReprogramarDesdePanelIn(BaseModel):
    """Reprogramar una reserva desde el panel.

    Los tres campos van juntos por la misma razon que en el flujo publico
    (`RescheduleRequest`): la reprogramacion no es "mover el inicio", el fin se
    recalcula con la duracion real del servicio, y mandarlos sueltos habilita el
    caso de un turno de 90 minutos con `ends_at` a 60.
    """

    model_config = ConfigDict(extra="forbid")

    new_starts_at: AwareDatetime = Field(description="Nuevo inicio (UTC)")
    new_ends_at: AwareDatetime = Field(description="Nuevo fin (UTC)")
    new_duration_minutes: int = Field(gt=0, description="Duracion real del servicio")


class OcupacionProfesionalOut(BaseModel):
    """Turnos por profesional en la ventana de las estadisticas."""

    professional_id: uuid.UUID
    nombre: str
    turnos: int
    cancelados: int


class EstadisticasOut(BaseModel):
    """Resumen numerico del panel admin para una ventana de fechas locales."""

    desde: dt.date
    hasta: dt.date
    total_reservas: int
    ingresos: Decimal
    tasa_cancelacion: float
    por_profesional: list[OcupacionProfesionalOut]


class CancelarDesdePanelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: str | None = Field(default=None, max_length=500)


class EstadoFinalIn(BaseModel):
    """Cierre de turno. Solo `completed` y `no_show` son validos."""

    model_config = ConfigDict(extra="forbid")

    estado: BookingStatus

    @field_validator("estado")
    @classmethod
    def _solo_cierres(cls, v: BookingStatus) -> BookingStatus:
        if v not in (BookingStatus.COMPLETED, BookingStatus.NO_SHOW):
            raise ValueError("solo se admiten 'completed' o 'no_show'")
        return v


class WalkinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: uuid.UUID
    professional_id: uuid.UUID | None = None
    customer_first_name: str = Field(min_length=1, max_length=160)
    customer_last_name: str = Field(default="", max_length=160)
    customer_phone_e164: str = Field(min_length=8, max_length=20)
    # `AwareDatetime`: el panel manda la hora desde un `datetime-local`, que el
    # frontend convierte a ISO con zona. Una fecha sin zona se interpretaba como
    # UTC y el turno se guardaba corrido.
    starts_at: AwareDatetime
    notas: str | None = Field(default=None, max_length=1000)
    motivo_consulta: str | None = Field(default=None, max_length=500)
    cobertura: str | None = Field(default=None, max_length=120)

    @field_validator("motivo_consulta", "cobertura")
    @classmethod
    def _texto_opcional(cls, valor: str | None) -> str | None:
        """Espacios o cadena vacia significan "sin dato", no un valor cargado."""
        if valor is None:
            return None
        return valor.strip() or None

    @field_validator("customer_first_name")
    @classmethod
    def _nombre_no_vacio(cls, valor: str) -> str:
        """Recorta y rechaza un nombre hecho solo de espacios."""
        limpio = valor.strip()
        if not limpio:
            raise ValueError("El nombre no puede estar vacio")
        return limpio

    @field_validator("customer_last_name")
    @classmethod
    def _apellido_recortado(cls, valor: str) -> str:
        """El apellido puede venir vacio; solo se recortan los espacios."""
        return valor.strip()


class EventoReservaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: BookingEventType
    actor_type: str
    from_starts_at: dt.datetime | None
    to_starts_at: dt.datetime | None
    payload: dict | None
    created_at: dt.datetime


# --------------------------------------------------------------------------- #
# Clientes
# --------------------------------------------------------------------------- #


class ClientePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, min_length=1, max_length=160)
    last_name: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=4096)
    is_opted_out: bool | None = None
    marketing_opt_in: bool | None = None


class ClienteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str | None
    phone_e164: str
    notes: str | None
    is_opted_out: bool
    marketing_opt_in: bool
    created_at: dt.datetime


class ClienteListadoOut(ClienteOut):
    """Cliente con su historial agregado.

    `total_reservas`, `ultima_reserva`, `total_gastado` y
    `profesional_mas_frecuente` son agregados sobre `bookings` hechos en la
    misma consulta, no columnas: duplicarlos en `customers` seria una segunda
    fuente de verdad que se desincroniza en la primera cancelacion.
    """

    total_reservas: int
    ultima_reserva: dt.datetime | None
    #: Suma de `price_snapshot` de reservas `confirmed`/`completed`. Los turnos
    #: cancelados o `no_show` no son gasto realizado.
    total_gastado: Decimal
    profesional_mas_frecuente: str | None


# --------------------------------------------------------------------------- #
# Configuracion de WhatsApp (Fase D-3)
# --------------------------------------------------------------------------- #


class WhatsappConfigIn(BaseModel):
    """Lo que el admin puede guardar. `None` = conservar lo que haya.

    - `access_token=None` conserva el token guardado (se puede encender sin
      volver a pegar el secreto).
    - `phone_number_id=None` conserva el numero.
    - Las plantillas `None` conservan la eleccion; vacias limpian hacia el
      default (recordatorio_24h / recordatorio_2h).
    """

    model_config = ConfigDict(extra="forbid")

    activo: bool
    phone_number_id: str | None = Field(default=None, min_length=1, max_length=64)
    access_token: str | None = Field(default=None, min_length=10, max_length=512)
    reminder_24h_template: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_]+$"
    )
    reminder_2h_template: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_]+$"
    )
    #: Coordenadas del negocio (Fase 9.2): se guardan en `businesses`, no en
    #: la conexion. `None` = conservar lo que haya.
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class WhatsappConfigOut(BaseModel):
    """Estado que ve el panel. El token nunca viaja en claro.

    `meta_app_id` y `connect_config_id` son datos **publicos** de la app de
    Meta de la plataforma (un app id de Facebook es publico por definicion):
    el frontend los usa para abrir el flujo de Conectar WhatsApp (Fase 0.5)
    con el SDK de Facebook. `None` = la plataforma no configuro la app y el
    boton no se muestra.
    """

    activo: bool
    phone_number_id: str | None
    token_ultimos: str | None
    reminder_24h_template: str
    reminder_2h_template: str
    meta_app_id: str | None = None
    connect_config_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class WhatsappConnectIn(BaseModel):
    """El `code` de un solo uso que el navegador recibio del login de Facebook.

    `extra="forbid"` por la regla del archivo: un campo inventado seria un typo
    ignorado en silencio. El exchange server-side es el unico camino aceptado
    (el `client_secret` nunca viaja al navegador); el token resultante se guarda
    cifrado en `whatsapp_connections`, nunca se devuelve.

    `redirect_uri` tiene que coincidir con el redirect URI registrado en la app
    de Meta para el login que emitio el code; los flujos basados en el SDK de
    Facebook lo derivan de la pagina y no hace falta mandarlo.
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=10, max_length=2048)
    redirect_uri: str | None = Field(default=None, max_length=2048)


class WhatsappConnectOut(BaseModel):
    """Resultado del connect. Nunca contiene el token.

    - `connected`: WABA encontrado y conexion guardada como `pending` (o ya
      activa si el negocio tenia numero registrado). Falta registrar el numero.
    - `sin_waba`: el usuario de Meta no tiene ningun WABA; hay que crearlo en
      la consola de Meta y volver a conectar.
    """

    status: str
    mensaje: str
    waba_id: str | None = None
    waba_display_phone: str | None = None
    phone_number_id: str | None = None
    activo: bool = False


__all__ = [
    "AsignacionServicioIn",
    "AsignacionServicioOut",
    "AsignacionesIn",
    "AusenciaIn",
    "AusenciaOut",
    "BloqueoIn",
    "BloqueoOut",
    "CancelarDesdePanelIn",
    "ClienteListadoOut",
    "ClienteOut",
    "ClientePatch",
    "DiaHorarioIn",
    "DiaHorarioOut",
    "EstadoFinalIn",
    "EventoReservaOut",
    "ExcepcionIn",
    "ExcepcionOut",
    "FeriadoIn",
    "FeriadoOut",
    "HorarioProfesionalOut",
    "NegocioOut",
    "NegocioPatch",
    "PaymentConfigIn",
    "PaymentConfigOut",
    "PaymentPolicyIn",
    "PaymentPolicyOut",
    "ProfesionalCreate",
    "ProfesionalOut",
    "ProfesionalPatch",
    "ReservaOut",
    "ReservaPagina",
    "SemanaHorarioIn",
    "SemanaHorarioOut",
    "ServicioCreate",
    "ServicioOut",
    "ServicioPatch",
    "SlugDisponibleOut",
    "SubscriptionActivateIn",
    "SubscriptionActivateOut",
    "SubscriptionCancelIn",
    "SubscriptionCancelOut",
    "SubscriptionStatusOut",
    "VentanaIn",
    "VentanaOut",
    "WalkinIn",
    "WhatsappConfigIn",
    "WhatsappConfigOut",
    "WhatsappConnectIn",
    "WhatsappConnectOut",
]


# --------------------------------------------------------------------------- #
# Configuracion de Pagos (Fase 9.1)
# --------------------------------------------------------------------------- #


class PaymentConfigIn(BaseModel):
    """Lo que el admin puede guardar en la configuracion de pagos.

    - `access_token=None` conserva el token guardado (se puede encender sin
      volver a pegar el secreto).
    - `public_key=None` conserva la key guardada.
    - `sandbox=None` conserva el modo sandbox.
    - `activo=None` enciende o apaga la cuenta (guardar cuenta inactiva es
      valido: vuelve a encender es un click, no volver a pegar credenciales).
    - Las politicas `None` conservan lo que haya.
    """

    model_config = ConfigDict(extra="forbid")

    activo: bool
    access_token: str | None = Field(default=None, min_length=10, max_length=512)
    public_key: str | None = Field(default=None, min_length=10, max_length=512)
    sandbox: bool | None = Field(default=None)


class PaymentConfigOut(BaseModel):
    """Estado que ve el panel. El token nunca viaja en claro.

    `token_masked` muestra solo los ultimos 4 caracteres.
    """

    model_config = ConfigDict(extra="forbid")

    activo: bool
    token_masked: str | None
    has_token: bool
    created_at: str | None
    updated_at: str | None


class PaymentPolicyIn(BaseModel):
    """Politica de pago que exige el negocio al crear una reserva.

    - `none`: no se exige pago.
    - `deposit`: exige seña (monto fijo o %).
    - `full`: exige pago completo.
    """

    model_config = ConfigDict(extra="forbid")

    policy: str  # "none", "deposit", "full"
    deposit_mode: str | None = Field(
        default=None, pattern=r"^(fixed|percent)$"
    )  # "fixed" o "percent"
    deposit_value: float | None = Field(default=None, ge=0)  # porcentaje (0-100) o monto fijo
    deposit_non_refundable: bool = Field(default=False)  # si la seña no es reembolsable


class PaymentPolicyOut(BaseModel):
    """Estado visible de la politica de pago."""

    model_config = ConfigDict(extra="forbid")

    policy: str
    deposit_mode: str | None
    deposit_value: float | None
    deposit_non_refundable: bool


class SubscriptionStatusOut(BaseModel):
    """Estado de la suscripcion vista por el negocio."""

    model_config = ConfigDict(extra="forbid")

    plan: str  # "free" o "pro"
    status: str  # segun MpSubscriptionStatus: pending, active, paused, in_arrears, cancelled
    preapproval_id: str | None
    next_billing_at: str | None  # ISO format
    activated_at: str | None
    cancelled_at: str | None
    #: Fin del mes gratis (ISO). `None` si el negocio ya no existe.
    trial_ends_at: str | None
    #: Dias enteros que le quedan al mes gratis; `0` si ya vencio o si es Pro.
    dias_restantes: int
    #: Si la pagina publica sirve al negocio hoy (status activo y mes vigente o Pro).
    #: Es lo que el panel usa para mostrar el aviso de vencimiento sin reimplementar
    #: la regla: la decide el backend en `publicacion.es_publicable`.
    es_publicable: bool
    #: A donde ir a activar Pro. Igual al `checkout_url` que trae el 402, para que el
    #: panel tenga una sola nocion de "adonde se paga".
    checkout_url: str
    #: Hasta cuando vale el Pro cobrado por transferencia (ISO). `None` si el Pro
    #: viene de suscripcion de MP (no caduca) o el negocio no es Pro.
    pro_until: str | None = None
    #: Datos de cobro por transferencia (Naranja X). Siempre presentes: el checkout
    #: los muestra aunque el negocio este en trial (para pagar antes de vencer).
    transferencia: TransferenciaOut | None = None


class TransferenciaOut(BaseModel):
    """Datos bancarios del cobro manual del plan Pro (Naranja X)."""

    model_config = ConfigDict(extra="forbid")

    banco: str
    cbu: str
    alias: str
    titular: str
    monto: float
    moneda: str
    whatsapp_soporte: str
    #: Enlace de WhatsApp con el mensaje pre-armado del comprobante.
    enlace_whatsapp: str


class PaymentIntentIn(BaseModel):
    """Entrada del intento de pago por transferencia."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=200)
    #: Fecha declarada de la transferencia ( informativo para el admin).
    fecha_transferencia: str | None = Field(default=None, max_length=64)
    #: Redundante a proposito: el backend usa el de la sesion y rechaza el
    #: pedido si no coincide. Un `business_name` distinto es un pedido mal armado,
    #: no un dato a confiar.
    business_name: str | None = Field(default=None, max_length=200)
    amount: float | None = None
    method: str = "naranja_x"


class PaymentIntentOut(BaseModel):
    """Salida del intento: el enlace de WhatsApp ya armado."""

    model_config = ConfigDict(extra="forbid")

    payment_id: str
    status: str
    enlace_whatsapp: str
    mensaje_confirmacion: str


class SubscriptionActivateIn(BaseModel):
    """Entrada para activar plan Pro."""

    model_config = ConfigDict(extra="forbid")

    back_url: str
    reason: str | None = Field(default="Suscripcion de plan Pro")
    #: Unidad de la recurrencia de MP. El monto y el conteo los fija la
    #: plataforma; el admin solo elige a donde vuelve tras autorizar.
    frequency_type: str | None = Field(default="months", pattern=r"^(months|days)$")


class SubscriptionActivateOut(BaseModel):
    """Salida de activar plan Pro.

    `init_point` es la URL de autorizacion del preapproval (sandbox o produccion
    segun el flag de la cuenta). No hay `preference`: una suscripcion es un
    preapproval, y el `init_point` sale de ahi.
    """

    model_config = ConfigDict(extra="forbid")

    subscription_id: str  # preapproval_id de MP
    preapproval_id: str
    status: str
    init_point: str
    next_billing_at: str | None
    transaction_amount: float
    currency: str


class SubscriptionCancelIn(BaseModel):
    """Entrada para cancelar suscripcion."""

    model_config = ConfigDict(extra="forbid")

    motivo: str = "cancelado por admin"


class SubscriptionCancelOut(BaseModel):
    """Salida de cancelar suscripcion."""

    model_config = ConfigDict(extra="forbid")

    subscription_id: str
    status: str
    cancelled_at: str
    plan: str  # ahora "free"
