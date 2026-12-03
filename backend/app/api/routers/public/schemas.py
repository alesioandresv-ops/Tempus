"""Schemas Pydantic para el router público."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator


class BusinessPublicInfo(BaseModel):
    """Información pública de un negocio."""

    id: UUID
    name: str
    description: str | None = None
    vertical: str = "estetica"
    specialty: str | None = None
    timezone: str
    locale: str
    currency: str
    slot_interval_minutes: int
    min_lead_minutes: int
    brand_color: str | None = None
    address_text: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class GlosarioVerticalOut(BaseModel):
    """Cómo se llama cada concepto en un rubro."""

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


class DefaultsVerticalOut(BaseModel):
    """Valores con los que nace un negocio de este rubro."""

    slot_interval_minutes: int
    min_lead_minutes: int
    cancellation_window_minutes: int


class PerfilVerticalOut(BaseModel):
    """Un rubro y todo lo que cambia en la interfaz.

    El frontend no reimplementa estas etiquetas: las pide acá. Agregar un rubro es
    tocar `businesses/verticales.py` y una migración del CHECK, no treinta archivos
    de React.
    """

    clave: str
    nombre: str
    descripcion: str
    glosario: GlosarioVerticalOut
    defaults: DefaultsVerticalOut
    mostrar_motivo: bool
    mostrar_cobertura: bool
    ejemplos_servicios: list[str]


class ServicePublicInfo(BaseModel):
    """Servicio público de un negocio."""

    id: UUID
    name: str
    description: str | None = None
    duration_minutes: int
    price: Decimal
    currency: str


class ProfessionalPublicInfo(BaseModel):
    """Profesional público de un negocio."""

    id: UUID
    display_name: str
    bio: str | None = None
    color: str | None = None


class AvailabilityRequest(BaseModel):
    """Request para calcular disponibilidad."""

    service_id: UUID
    professional_id: UUID | None = Field(
        default=None,
        description="ID del profesional, o null para 'cualquier profesional'",
    )
    date: dt.date = Field(description="Fecha local del negocio")


class AvailabilitySlot(BaseModel):
    """Un horario offered.

    `professional_id` viaja en cada slot y no solo en la consulta, porque en
    "cualquier profesional" cada horario puede ser de una persona distinta. Si el
    backend devolviera los slots sin decir de quien son, el cliente no puede
    elegir: reservaria "las 09:00" y el backend le asignaria la primera.
    """

    starts_at: dt.datetime
    ends_at: dt.datetime
    professional_id: UUID | None = None


class AvailabilityResponse(BaseModel):
    """Response con slots disponibles."""

    slots: list[AvailabilitySlot] = Field(
        description="Lista de slots con starts_at y ends_at en ISO format",
    )


class AvailabilitySlotCandidatos(BaseModel):
    """Un horario con **todos** los profesionales que pueden atenderlo.

    Es la diferencia con `AvailabilitySlot` (el del POST): ese viaja con
    el primero de los candidatos porque el cliente del POST reserva "a
    quien le toca". Este es para el GET, donde la lista completa ordenada
    por la estrategia de asignacion es lo que el cliente quiere mostrar:
    quien pregunta puede elegir a quien, y el orden ya dice quien la
    tiene mas libre.
    """

    starts_at: dt.datetime
    ends_at: dt.datetime
    candidatos: list[UUID] = Field(
        description=(
            "Quienes pueden atenderlo, ordenados por la estrategia "
            "(menos carga del dia primero, desempate por sort_order)"
        ),
    )


class AvailabilityDetailResponse(BaseModel):
    """Response de disponibilidad con el contexto de la consulta.

    `business_id`, `service_id` y `date` viajan ademas de los slots para
    que el cliente pueda cachear la respuesta por el pedido que la genero
    y no solo por su contenido: dos pedidos del mismo servicio en la
    misma fecha producen el mismo cuerpo, y los tres datos son la clave
    de esa igualdad.
    """

    business_id: UUID
    service_id: UUID
    date: dt.date = Field(description="Fecha local del negocio")
    slots: list[AvailabilitySlotCandidatos] = Field(
        description="Lista de slots con starts_at y ends_at en ISO 8601 UTC",
    )


class BookingCreateRequest(BaseModel):
    """Request para crear una reserva."""

    slug: str = Field(description="Slug del negocio")
    service_id: UUID
    professional_id: UUID | None = Field(
        default=None,
        description="ID del profesional, o null para asignación automática",
    )
    customer_first_name: str = Field(min_length=1, max_length=120)
    customer_last_name: str = Field(min_length=1, max_length=120)
    customer_phone_e164: str = Field(description="Teléfono en formato E.164")
    # `AwareDatetime` y no `datetime`: una fecha sin zona es ambigua y el servidor
    # la interpretaba como UTC, corriendo el turno varias horas para cualquier
    # negocio de LatAm. Mejor un 422 que explica el problema que un turno mal
    # guardado que nadie relaciona con la zona horaria.
    starts_at: AwareDatetime = Field(description="Inicio del servicio (UTC)")
    ends_at: AwareDatetime = Field(description="Fin del servicio (UTC)")
    # Se acepta por compatibilidad con `docs/api.md`, pero **no se usa**: el
    # servidor deriva la fecha local de `starts_at` y la zona del negocio. Un
    # `local_date` del cliente equivocado archivaba el turno en el dia equivocado.
    local_date: dt.date = Field(description="Fecha local del negocio (informativa)")
    idempotency_key: str | None = Field(
        default=None,
        description="Clave de idempotencia (opcional)",
    )
    # Datos operativos que el cliente puede dejar al reservar en salud o servicios
    # profesionales. Texto libre y opcional; **no** son historia clinica. No entran
    # en el hash de idempotencia: cambiar el motivo no cambia el turno.
    motivo_consulta: str | None = Field(default=None, max_length=500)
    cobertura: str | None = Field(default=None, max_length=120)
    turnstile_token: str | None = Field(
        default=None,
        description=(
            "Token de Cloudflare Turnstile. Solo se exige cuando el backend tiene "
            "`TURNSTILE_ENABLED`; con la proteccion apagada se ignora."
        ),
    )

    @field_validator("customer_first_name", "customer_last_name")
    @classmethod
    def _nombre_no_vacio(cls, valor: str) -> str:
        """Recorta y rechaza un nombre vacio.

        `min_length=1` no alcanza: `"   "` mide tres y se guardaria como nombre de
        la reserva. El snapshot se muestra tal cual en la agenda y en WhatsApp, y
        un espacio no es un nombre.
        """
        limpio = valor.strip()
        if not limpio:
            raise ValueError("El nombre no puede estar vacio")
        return limpio

    @field_validator("motivo_consulta", "cobertura")
    @classmethod
    def _texto_opcional(cls, valor: str | None) -> str | None:
        """Espacios o cadena vacia significan "sin dato", no un valor cargado."""
        if valor is None:
            return None
        return valor.strip() or None


class RescheduleRequest(BaseModel):
    """Request para reprogramar una reserva.

    Los tres campos van juntos porque la reprogramacion no es "mover el inicio":
    el fin se recalcula a partir de la duracion real del servicio, y mandarlos
    sueltos habilita el caso de un turno de 90 minutos con `ends_at` a 60.
    """

    new_starts_at: AwareDatetime = Field(description="Nuevo inicio (UTC)")
    new_ends_at: AwareDatetime = Field(description="Nuevo fin (UTC)")
    new_duration_minutes: int = Field(
        gt=0,
        description="Duracion real del servicio",
    )


class BookingPaymentOut(BaseModel):
    """Estado del pago de una reserva (Fase 9.1).

    Es `None` cuando el negocio no cobra por adelantado: la
    reserva se confirmo en el acto y no hay pago que mostrar.
    Mientras el pago esta pendiente, `init_point` es la URL de
    checkout de Mercado Pago que el cliente tiene que abrir;
    solo la respuesta de creacion la trae (caduca, no se
    relee del historial).
    """

    status: str  # pending, in_process, approved, rejected, refunded
    policy: str  # "deposit" o "full"
    deposit_mode: str | None = None  # "fixed" o "percent"
    deposit_amount: float = Field(description="Lo que se cobra ahora")
    remaining: float = Field(description="Lo que se abona en el local")
    preference_id: str | None = None
    init_point: str | None = Field(
        default=None,
        description="URL de checkout de MP (solo la devuelve la creacion)",
    )


class BookingResponse(BaseModel):
    """Response con información de una reserva.

    **No expone datos personales del cliente.** La página de gestión muestra
    nombre y un código, nunca email ni teléfono: el README lo fija como requisito
    de privacidad y la URL `/r/{token}` es lo que el cliente tiene, asi que
    devolver el teléfono en la respuesta lo expone a cualquiera que tenga el
    enlace.
    """

    booking_id: UUID
    secure_token: str = Field(description="Token para gestionar la reserva")
    starts_at: dt.datetime
    ends_at: dt.datetime
    professional_id: UUID
    status: str
    service_id: UUID | None = Field(
        default=None,
        description=(
            "Servicio reservado. Lo necesita la pantalla de gestion para pedir "
            "disponibilidad real al reprogramar; sin el, la unica salida era que "
            "el cliente tipeara una fecha y hora a mano."
        ),
    )
    service_name: str | None = None
    professional_name: str | None = None
    customer_first_name: str | None = Field(
        default=None,
        description="Solo nombre. El apellido y el telefono no se exponen.",
    )
    business_name: str | None = None
    business_phone: str | None = None
    business_slug: str | None = None
    business_timezone: str | None = Field(
        default=None,
        description=(
            "Zona IANA del negocio. La pantalla de gestion la usa para saber que "
            "fecha es 'hoy' donde atiende el negocio, que es lo que pide la "
            "disponibilidad; sin ella dependia de la zona del navegador."
        ),
    )
    local_date: dt.date | None = None
    price: Decimal | None = None
    currency: str | None = None
    cancelled_at: dt.datetime | None = None
    pago: BookingPaymentOut | None = None


__all__ = [
    "AvailabilityDetailResponse",
    "AvailabilityRequest",
    "AvailabilityResponse",
    "AvailabilitySlot",
    "AvailabilitySlotCandidatos",
    "BookingCreateRequest",
    "BookingPaymentOut",
    "BookingResponse",
    "BusinessPublicInfo",
    "DefaultsVerticalOut",
    "GlosarioVerticalOut",
    "PerfilVerticalOut",
    "ProfessionalPublicInfo",
    "RescheduleRequest",
    "ServicePublicInfo",
]
