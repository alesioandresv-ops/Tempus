"""Router del panel: endpoints autenticados del negocio y del profesional.

Es la contraparte de `public/__init__.py`. La diferencia no es que estos exijan un
token: es **de donde sale el `business_id`**. En el router publico viene de resolver
un slug; aca sale del claim `tid` del principal y de ningun otro lado (ADR-0010). Por
eso aca no existe ningun parametro `business_id` en ninguna firma, y por eso
`get_tenant_session` no lo acepta: no hay forma de que un handler use el tenant de
otro, salvo que se ofrezca como parametro, y no se ofrece.

**El alcance de este router es exactamente el del §24 y el §21**, y nada mas:

- Panel administrativo (§24): negocio, profesionales, servicios, horarios,
  feriados, reservas.
- Panel del profesional (§21): su agenda, sus turnos, sus bloqueos.

Lo que **no** hay aca, a proposito:

- **Nada de "aprobar reservas online"** (§24 lo prohibe explicitamente). Las
  reservas nacen `confirmed` y el panel no tiene ningun endpoint para dejarlas
  pendientes.
- **Nada de editar la disponibilidad de otro profesional** sin el scope de
  configuracion. Un profesional ve su agenda y cierra sus turnos.
- **Nada de gestion de tenants.** Eso es del panel de plataforma, que va aparte y no
  comparte scopes.

Cada handler es corto y no contiene reglas: pide el principal, pide la sesion con
tenant, y delega en el modulo de dominio. El unico trabajo del router es traducir
HTTP a una llamada de servicio. Cuando un handler necesita una regla, esa regla
pertenece al servicio, y por eso `admin.py` de reservas esta separado de
`service.py`: los dos autorizan distinto.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import asdict
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_tenant_session, limit_panel_por_usuario, require_scopes
from app.api.errors import ConflictError, NotFoundError, ValidationError
from app.api.routers.business.gating import exigir_plan_vigente, url_de_pago
from app.api.routers.business.schemas import (
    AsignacionesIn,
    AsignacionServicioOut,
    AusenciaIn,
    AusenciaOut,
    BloqueoIn,
    BloqueoOut,
    CancelarDesdePanelIn,
    ClienteListadoOut,
    ClienteOut,
    ClientePatch,
    CoberturaServicioOut,
    DiaHorarioOut,
    EstadisticasOut,
    EstadoFinalIn,
    EventoReservaOut,
    ExcepcionIn,
    ExcepcionOut,
    FeriadoIn,
    FeriadoOut,
    HorarioProfesionalOut,
    NegocioOut,
    NegocioPatch,
    OcupacionProfesionalOut,
    PaymentConfigIn,
    PaymentConfigOut,
    PaymentIntentIn,
    PaymentIntentOut,
    PaymentPolicyIn,
    PaymentPolicyOut,
    ProfesionalCreate,
    ProfesionalOut,
    ProfesionalPatch,
    ReprogramarDesdePanelIn,
    ReservaOut,
    ReservaPagina,
    SemanaHorarioIn,
    SemanaHorarioOut,
    ServicioCreate,
    ServicioOut,
    ServicioPatch,
    SlugDisponibleOut,
    SubscriptionActivateIn,
    SubscriptionActivateOut,
    SubscriptionCancelIn,
    SubscriptionCancelOut,
    SubscriptionStatusOut,
    TransferenciaOut,
    VentanaOut,
    WalkinIn,
    WhatsappConfigIn,
    WhatsappConfigOut,
    WhatsappConnectIn,
    WhatsappConnectOut,
)
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.time import now
from app.models.enums import BookingStatus, BusinessUserRole
from app.modules.auth.scopes import Scope
from app.modules.auth.tokens import Principal
from app.modules.bookings import admin as bookings_admin
from app.modules.bookings import reportes
from app.modules.bookings.models import BookingEvent
from app.modules.bookings.service import ReglasAgenda
from app.modules.businesses import service as negocios
from app.modules.businesses.models import Business
from app.modules.customers import service as clientes
from app.modules.notifications import config as whatsapp_config
from app.modules.notifications import meta_signup
from app.modules.notifications.models import NotificationRequest
from app.modules.payments import config as pagos_config
from app.modules.payments import pro_pagos
from app.modules.payments import subscriptions as suscripciones
from app.modules.professionals import service as profesionales
from app.modules.professionals.models import Professional
from app.modules.schedules import service as horarios
from app.modules.services import service as servicios

#: 600/min por usuario (§10.5), por `user_id` del token y no por IP. El criterio esta
#: en `api.dependencies.limit_panel_por_usuario`.
#:
#: Ademas de la cuota, este router lleva la guardia de plan: cuando el mes gratis
#: del negocio vence, sus rutas de **escritura** responden 402 y las de lectura
#: siguen andando. Ver `gating.exigir_plan_vigente`.
router = APIRouter(
    prefix="/business",
    tags=["Panel del negocio"],
    dependencies=[Depends(limit_panel_por_usuario), Depends(exigir_plan_vigente)],
)

#: El mismo prefijo y el mismo rate limit, **sin** la guardia de plan.
#:
#: Es para los endpoints de suscripcion, que tienen que poder usarse precisamente
#: cuando el plan vencio: son la salida del 402, no otra cosa que bloquear. Van en
#: un router propio y no en una excepcion dentro de la guardia porque la guardia
#: corta por metodo HTTP (toda `POST` cae), y meterle una lista de rutas exentas
#: seria volver a enumerar endpoints a mano.
billing_router = APIRouter(
    prefix="/business",
    tags=["Panel del negocio"],
    dependencies=[Depends(limit_panel_por_usuario)],
)

logger = get_logger(__name__)

#: Sesion con el tenant del principal. Es la unica sesion que usan estos handlers:
#: todas las tablas que tocan tienen RLS.
Sesion = Annotated[AsyncSession, Depends(get_tenant_session)]

# --------------------------------------------------------------------------- #
# Contexto
# --------------------------------------------------------------------------- #


def _bid(principal: Principal) -> uuid.UUID:
    """El `business_id` del principal.

    `get_tenant_session` ya se encargo de rechazar los tokens de plataforma con un
    403, asi que llegar aca con `business_id=None` es imposible. El `assert` esta
    para el tipador, no para el servidor: no es una rama de runtime, es la
    declaracion de que lo que la dependencia garantiza se puede usar sin chequeo.
    """
    if principal.business_id is None:
        raise AssertionError("get_tenant_session garantiza business_id; no se llego aca")
    return principal.business_id


def _es_admin(principal: Principal) -> bool:
    return principal.role == BusinessUserRole.ADMIN


# --------------------------------------------------------------------------- #
# Yo / negocio
# --------------------------------------------------------------------------- #


@router.get("/me", response_model=dict, summary="Quien soy y que puedo hacer")
async def mi_perfil(principal: Annotated[Principal, Depends(require_scopes())], sesion: Sesion):
    """Identidad, rol y scopes del token.

    No exige ningun scope a proposito: el unico endpoint al que tiene que poder
    entrar alguien es este, y sin el el frontend no tiene forma de saber que mostrar
    antes de esconder la parte del panel que no le corresponde.

    Devuelve los scopes ordenados porque van directo a la lista de checks del
    frontend, y un `set` de Python no tiene orden estable entre corridas.

    `business_name` es el nombre real del negocio de la sesion. Sale de una lectura
    a `businesses` y es `None` si el negocio ya no existe: el perfil no debe 404 por
    eso. Lo muestra el header del panel para que un admin logueado en el negocio
    equivocado lo note, y el frontend lo oculta si llega `None`.

    `vertical` viaja en el perfil porque **el panel entero depende de el** para
    elegir el glosario (turnos/reuniones, cliente/paciente) y no exige el scope de
    configuracion: un profesional que solo ve su agenda tambien necesita las
    etiquetas correctas. Es `None` en el mismo caso que `business_name`.
    """
    fila = (
        await sesion.execute(
            select(Business.name, Business.vertical).where(Business.id == principal.business_id)
        )
    ).first()
    return {
        "user_id": str(principal.user_id),
        "business_id": str(principal.business_id),
        "business_name": fila.name if fila else None,
        "vertical": fila.vertical if fila else None,
        "role": str(principal.role),
        "scopes": sorted(principal.scopes),
        "is_admin": _es_admin(principal),
    }


@router.get(
    "/negocio",
    response_model=NegocioOut,
    summary="Configuracion del negocio",
)
async def leer_negocio(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> Any:
    return await negocios.get_business(sesion, _bid(principal))


@router.patch(
    "/negocio",
    response_model=NegocioOut,
    summary="Editar la configuracion del negocio",
)
async def editar_negocio(
    cuerpo: NegocioPatch,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Any:
    """Aplica los cambios parciales que llegan.

    El slug se maneja aparte del resto porque necesita un chequeo de disponibilidad
    que los otros campos no requieren: es la unica clave global de la tabla y dos
    negocios podrian pedir el mismo a la vez. Se resuelve antes de tocar nada, para
    que un slug ocupado no deje la mitad de la edicion aplicada.
    """
    cambios = cuerpo.model_dump(exclude_unset=True, exclude={"slug"})
    slug_nuevo = cuerpo.slug

    business = await negocios.actualizar_configuracion(sesion, _bid(principal), cambios)

    if slug_nuevo is not None and slug_nuevo != business.slug:
        slug_final = negocios.slugify(slug_nuevo)
        if await negocios.slug_disponible(sesion, slug_final, excluir=business.id):
            negocios.cambiar_slug(business, slug_final)
        else:
            # Se levanta antes de aplicar `cambios`. Al revés, un slug tomado
            # dejaria el nombre, el telefono o el horario ya cambiados y el
            # administrador creyendo que no se guardo nada.
            raise ConflictError(f"El slug '{slug_final}' ya esta en uso.")

    await sesion.flush()
    return await negocios.get_business(sesion, _bid(principal))


@router.get(
    "/negocio/slug-disponible",
    response_model=SlugDisponibleOut,
    summary="Comprobar si un slug esta libre",
)
async def comprobar_slug(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
    slug: Annotated[str, Query(min_length=3, max_length=64, description="Slug a comprobar")],
) -> Any:
    """Para el selector de slug mientras se escribe.

    Se responde 200 con `disponible: false` en vez de 409: el frontend lo consulta
    en cada tecla y un error por cada slug tomado seria ruido de consola, no
    informacion. El 409 sigue reservandose para el guardado, que es donde importa.
    """
    candidato = negocios.slugify(slug)
    if not candidato:
        return SlugDisponibleOut(slug=candidato, disponible=False)
    return SlugDisponibleOut(
        slug=candidato,
        disponible=await negocios.slug_disponible(sesion, candidato, excluir=_bid(principal)),
    )


# --------------------------------------------------------------------------- #
# Servicios
# --------------------------------------------------------------------------- #


@router.get("/servicios", response_model=list[ServicioOut], summary="Listar servicios")
async def listar_servicios(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_READ))],
    incluir_archivados: Annotated[bool, Query()] = False,
    incluir_inactivos: Annotated[bool, Query()] = False,
) -> Any:
    return await servicios.listar_servicios(
        sesion,
        _bid(principal),
        incluir_archivados=incluir_archivados,
        incluir_inactivos=incluir_inactivos,
    )


@router.get(
    "/cobertura",
    response_model=list[CoberturaServicioOut],
    summary="Cuantos profesionales pueden hacer cada servicio",
)
async def cobertura_de_servicios(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_READ))],
) -> Any:
    """Que servicios del negocio **no tiene nadie que los haga**.

    Es una lectura, no una escritura, asi que la guardia de plan no la corta: un
    negocio con el mes gratis vencido igual tiene que poder ver que le falta
    asignar un profesional a un servicio, porque es justamente lo que va a tener
    que arreglar.

    Solo devuelve los servicios **ofrecidos** (activos y no archivados): uno
    archivado no se reserva y no puede confundir a nadie.
    """
    return await servicios.cobertura_de_servicios(sesion, _bid(principal))


@router.get(
    "/servicios/{service_id}",
    response_model=ServicioOut,
    summary="Obtener un servicio",
)
async def obtener_servicio(
    service_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_READ))],
) -> Any:
    return await servicios.obtener_servicio(sesion, service_id, business_id=_bid(principal))


@router.post(
    "/servicios",
    response_model=ServicioOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un servicio",
)
async def crear_servicio(
    cuerpo: ServicioCreate,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    return await servicios.crear_servicio(
        sesion,
        _bid(principal),
        servicios.ServiceCreate(
            name=cuerpo.name,
            description=cuerpo.description,
            duration_minutes=cuerpo.duration_minutes,
            price=cuerpo.price,
            currency=cuerpo.currency,
            color=cuerpo.color,
            sort_order=cuerpo.sort_order or 0,
        ),
    )


@router.patch("/servicios/{service_id}", response_model=ServicioOut, summary="Editar un servicio")
async def editar_servicio(
    service_id: uuid.UUID,
    cuerpo: ServicioPatch,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    cambios = cuerpo.model_dump(exclude_unset=True)
    return await servicios.actualizar_servicio(
        sesion,
        service_id,
        _bid(principal),
        servicios.ServiceUpdate(**cambios),
    )


@router.delete(
    "/servicios/{service_id}",
    response_model=ServicioOut,
    summary="Archivar un servicio",
)
async def archivar_servicio(
    service_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Archiva, no borra fisicamente.

    Hay `bookings.service_id` con FK `RESTRICT` apuntando ahi. Un borrado real de un
    servicio que se uso falla, y translated a 500 le diria al administrador que el
    sistema esta roto cuando lo que paso es que el servicio tiene historia. Archivar
    saca el servicio de la reserva online y deja la historia intacta.

    Responde 200 con el servicio archivado y no 204: el panel muestra el estado
    resultante, y devolverselo evita un segundo pedido para confirmar lo que paso.
    """
    return await servicios.archivar_servicio(sesion, service_id, _bid(principal))


# --------------------------------------------------------------------------- #
# Profesionales
# --------------------------------------------------------------------------- #


@router.get("/profesionales", response_model=list[ProfesionalOut], summary="Listar profesionales")
async def listar_profesionales(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_READ))],
    incluir_archivados: Annotated[bool, Query()] = False,
    incluir_inactivos: Annotated[bool, Query()] = False,
    service_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Any:
    return await profesionales.listar_profesionales(
        sesion,
        _bid(principal),
        incluir_archivados=incluir_archivados,
        incluir_inactivos=incluir_inactivos,
        service_id=service_id,
    )


@router.post(
    "/profesionales",
    response_model=ProfesionalOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un profesional",
)
async def crear_profesional(
    cuerpo: ProfesionalCreate,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    return await profesionales.crear_profesional(
        sesion,
        _bid(principal),
        profesionales.ProfessionalCreate(
            display_name=cuerpo.display_name,
            bio=cuerpo.bio,
            color=cuerpo.color,
            sort_order=cuerpo.sort_order,
            whatsapp=cuerpo.whatsapp,
            avatar_url=cuerpo.avatar_url,
        ),
    )


@router.patch(
    "/profesionales/{professional_id}",
    response_model=ProfesionalOut,
    summary="Editar un profesional",
)
async def editar_profesional(
    professional_id: uuid.UUID,
    cuerpo: ProfesionalPatch,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    cambios = cuerpo.model_dump(exclude_unset=True)
    return await profesionales.actualizar_profesional(
        sesion, professional_id, _bid(principal), profesionales.ProfessionalUpdate(**cambios)
    )


@router.delete(
    "/profesionales/{professional_id}",
    response_model=ProfesionalOut,
    summary="Archivar un profesional",
)
async def archivar_profesional(
    professional_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Archiva al profesional y **no** le cierra la cuenta.

    Son dos acciones distintas y mezclarlas seria un problema: archivar sacude a
    alguien de la reserva online (puede atender aun el turno de manana que ya tiene),
    mientras que cerrarle la cuenta le impide entrar. Archivar solo lo saca del
    selector; desvincular la cuenta es `DELETE /profesionales/{id}/cuenta`.
    """
    return await profesionales.archivar_profesional(sesion, professional_id, _bid(principal))


@router.delete(
    "/profesionales/{professional_id}/cuenta",
    response_model=ProfesionalOut,
    summary="Desvincular la cuenta de login",
)
async def desvincular_cuenta(
    professional_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Saca el acceso. A diferencia del archivado, esto **no** se puede deshacer solo.

    Es endpoint aparte justamente porque la consecuencia es de seguridad y no de
    agenda: la persona deja de poder entrar. Un unico `DELETE` que hiciera las dos
    cosas dejaria sin forma de "dar de baja" sin tambien cerrar la cuenta.
    """
    return await profesionales.desvincular_usuario(sesion, professional_id, _bid(principal))


@router.get(
    "/profesionales/{professional_id}/servicios",
    response_model=list[AsignacionServicioOut],
    summary="Servicios que puede hacer",
)
async def servicios_del_profesional(
    professional_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_READ))],
) -> Any:
    return await profesionales.listar_servicios_de(sesion, professional_id, _bid(principal))


@router.put(
    "/profesionales/{professional_id}/servicios",
    response_model=list[AsignacionServicioOut],
    summary="Reemplazar los servicios que puede hacer",
)
async def asignar_servicios(
    professional_id: uuid.UUID,
    cuerpo: AsignacionesIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Reemplazo completo, no un delta.

    El frontend manda la lista entera que quiere y el resultado es exactamente esa
    lista. Un endpoint que agrega y quita obliga al cliente a conocer el estado
    actual para calcular la diferencia, y en un formulario con "guardar" eso
    convierte un fallo de red en servicios cambiados a la mitad sin que nadie lo
    note hasta que un cliente no puede reservar.
    """
    filas = await profesionales.asignar_servicios(
        sesion,
        professional_id,
        _bid(principal),
        [(a.service_id, a.custom_duration_minutes, a.custom_price) for a in cuerpo.servicios],
    )
    return filas


# --------------------------------------------------------------------------- #
# Horarios del negocio
# --------------------------------------------------------------------------- #


@router.get("/horarios", response_model=SemanaHorarioOut, summary="Horario semanal")
async def leer_horarios(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> Any:
    filas = await horarios.listar_horarios(sesion, _bid(principal))
    return SemanaHorarioOut(
        dias=[
            DiaHorarioOut(
                weekday=dia.weekday,
                windows=[VentanaOut(start=v.start, end=v.end) for v in dia.windows],
            )
            for dia in horarios.agrupar_horarios_por_dia(filas)
        ]
    )


@router.put("/horarios", response_model=SemanaHorarioOut, summary="Reemplazar el horario semanal")
async def reemplazar_horarios(
    cuerpo: SemanaHorarioIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Any:
    """Reemplaza la semana entera, en una transaccion.

    El dia que no viene en la lista queda cerrado. Es la semantica de "este es mi
    horario", no de "agregar estos dias": el panel manda los 7 y el que no tiene
    ventanas queda sin horario, que es lo que el administrador quiere decir cuando
    desmarca un dia.
    """
    filas = await horarios.reemplazar_horarios(
        sesion,
        _bid(principal),
        [
            horarios.HorarioDia(
                weekday=d.weekday,
                windows=[horarios.Ventana(start=w.start, end=w.end) for w in d.windows],
            )
            for d in cuerpo.dias
        ],
    )
    return SemanaHorarioOut(
        dias=[
            DiaHorarioOut(
                weekday=dia.weekday,
                windows=[VentanaOut(start=v.start, end=v.end) for v in dia.windows],
            )
            for dia in horarios.agrupar_horarios_por_dia(filas)
        ]
    )


# --------------------------------------------------------------------------- #
# Horarios del profesional
# --------------------------------------------------------------------------- #


@router.get(
    "/profesionales/{professional_id}/horarios",
    response_model=HorarioProfesionalOut,
    summary="Horario propio de un profesional",
)
async def leer_horarios_profesional(
    professional_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.AVAILABILITY_READ))],
) -> Any:
    """Devuelve las ventanas propias y si esta heredando las del negocio.

    `hereda` se deduce de que no haya filas propias (ADR-0005). Viaja explicito
    porque el frontend no puede deducirlo: cero ventanas es un horario valido --un
    profesional que no atiende ningun dia-- y "sin filas" puede significar las dos
    cosas.
    """
    filas = await horarios.listar_horarios_profesional(sesion, professional_id, _bid(principal))
    return HorarioProfesionalOut(
        hereda=not filas,
        dias=[
            DiaHorarioOut(
                weekday=dia.weekday,
                windows=[VentanaOut(start=v.start, end=v.end) for v in dia.windows],
            )
            for dia in horarios.agrupar_horarios_por_dia(filas)
        ],
    )


@router.put(
    "/profesionales/{professional_id}/horarios",
    response_model=HorarioProfesionalOut,
    summary="Reemplazar el horario de un profesional",
)
async def reemplazar_horarios_profesional(
    professional_id: uuid.UUID,
    cuerpo: SemanaHorarioIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Any:
    """Reemplaza el horario propio, o devuelve el profesional a heredar.

    Un profesional sin horario propio sigue el del negocio. Es un estado valido y el
    mas comun: se representa con **cero filas**, no con un flag. Un flag "heredar"
    conviviendo con filas propias genera tres estados y solo dos son coherentes.
    """
    filas = await horarios.reemplazar_horarios_profesional(
        sesion,
        professional_id,
        _bid(principal),
        [
            horarios.HorarioDia(
                weekday=d.weekday,
                windows=[horarios.Ventana(start=w.start, end=w.end) for w in d.windows],
            )
            for d in cuerpo.dias
        ],
        heredar=not cuerpo.dias,
    )
    return HorarioProfesionalOut(
        hereda=not filas,
        dias=[
            DiaHorarioOut(
                weekday=dia.weekday,
                windows=[VentanaOut(start=v.start, end=v.end) for v in dia.windows],
            )
            for dia in horarios.agrupar_horarios_por_dia(filas)
        ],
    )


# --------------------------------------------------------------------------- #
# Excepciones y feriados
# --------------------------------------------------------------------------- #


@router.get("/excepciones", response_model=list[ExcepcionOut], summary="Listar excepciones de dia")
async def listar_excepciones(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> Any:
    return await horarios.listar_excepciones(sesion, _bid(principal))


@router.post(
    "/excepciones",
    response_model=ExcepcionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una excepcion de dia",
)
async def crear_excepcion(
    cuerpo: ExcepcionIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Any:
    """Cierra un dia o le cambia el horario.

    Una excepcion **reemplaza** el horario normal de ese dia: si trae ventanas, el
    negocio abre solo esas; si `is_closed`, no abre. Por eso `is_closed` con ventanas
    es una contradiccion y se rechaza antes de insertar nada.
    """
    return await horarios.crear_excepcion(
        sesion,
        _bid(principal),
        local_date=cuerpo.local_date,
        is_closed=cuerpo.is_closed,
        reason=cuerpo.reason,
        windows=[horarios.Ventana(start=w.start, end=w.end) for w in cuerpo.windows],
    )


@router.delete(
    "/excepciones/{exception_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Borrar una excepcion",
)
async def eliminar_excepcion(
    exception_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Response:
    """Idempotente: borrar una excepcion que no existe es el resultado que se quiere.

    Un 404 en un "quitar" de la UI molesta y no informa: el usuario pidio que ya no
    este, y ya no esta.
    """
    await horarios.eliminar_excepcion(sesion, _bid(principal), exception_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/feriados", response_model=list[FeriadoOut], summary="Listar feriados")
async def listar_feriados(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> Any:
    return await horarios.listar_feriados(sesion, _bid(principal))


@router.post(
    "/feriados",
    response_model=FeriadoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un feriado",
)
async def crear_feriado(
    cuerpo: FeriadoIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Any:
    """El nombre es obligatorio.

    Sin nombre, el panel muestra un dia tachado y el administrador no sabe que esta
    cerrado. Es el dato que explica el cierre cuando alguien pregunta dos meses
    despues.
    """
    return await horarios.crear_feriado(
        sesion, _bid(principal), local_date=cuerpo.local_date, name=cuerpo.name
    )


@router.delete(
    "/feriados/{holiday_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Borrar un feriado",
)
async def eliminar_feriado(
    holiday_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> Response:
    await horarios.eliminar_feriado(sesion, _bid(principal), holiday_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Ausencias y bloqueos
# --------------------------------------------------------------------------- #


@router.get("/ausencias", response_model=list[AusenciaOut], summary="Listar ausencias")
async def listar_ausencias(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.AVAILABILITY_READ))],
    professional_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Any:
    return await horarios.listar_ausencias(sesion, _bid(principal), professional_id=professional_id)


@router.post(
    "/ausencias",
    response_model=AusenciaOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una ausencia",
)
async def crear_ausencia(
    cuerpo: AusenciaIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Vacaciones, licencias o ausencias.

    Solo se crean ausencias **aprobadas** desde el panel. El estado `pending` existe
    para cuando la reporta el propio profesional y tiene que aprobarla alguien con
    `TEAM_WRITE`; crear una pendiente desde el panel seria un estado que nadie revisa.
    """
    return await horarios.crear_ausencia(
        sesion,
        _bid(principal),
        professional_id=cuerpo.professional_id,
        starts_at=cuerpo.starts_at,
        ends_at=cuerpo.ends_at,
        kind=str(cuerpo.kind),
        status=str(cuerpo.status),
        reason=cuerpo.reason,
    )


@router.delete(
    "/ausencias/{time_off_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Borrar una ausencia",
)
async def eliminar_ausencia(
    time_off_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Response:
    await horarios.eliminar_ausencia(sesion, _bid(principal), time_off_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/bloqueos", response_model=list[BloqueoOut], summary="Listar bloqueos")
async def listar_bloqueos(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.AVAILABILITY_READ))],
    professional_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Any:
    """Sin `professional_id`, devuelve los bloqueos de todo el negocio.

    Ojo con lo que significa: un bloqueo con `professional_id=None` es un cierre de
    todo el negocio, y uno con id es de una persona. La lista sin filtro trae los dos
    y el frontend tiene que distinguir por el `professional_id` que venga `None`.
    """
    return await horarios.listar_bloqueos(sesion, _bid(principal), professional_id=professional_id)


@router.post(
    "/bloqueos",
    response_model=BloqueoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un bloqueo",
)
async def crear_bloqueo(
    cuerpo: BloqueoIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Any:
    """Bloquea a un profesional o a todo el negocio.

    Sin `professional_id` el bloqueo es general. Un profesional puede bloquearse a si
    mismo con su propio scope de agenda, pero desde este endpoint hace falta
    `TEAM_WRITE`: decidir el calendario de otra persona es decision del negocio.
    """
    return await horarios.crear_bloqueo(
        sesion,
        _bid(principal),
        starts_at=cuerpo.starts_at,
        ends_at=cuerpo.ends_at,
        kind=str(cuerpo.kind),
        professional_id=cuerpo.professional_id,
        reason=cuerpo.reason,
        created_by_user_id=principal.user_id,
    )


@router.delete(
    "/bloqueos/{block_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Borrar un bloqueo",
)
async def eliminar_bloqueo(
    block_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.TEAM_WRITE))],
) -> Response:
    await horarios.eliminar_bloqueo(sesion, _bid(principal), block_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
# Reservas
# --------------------------------------------------------------------------- #


@router.get("/reservas", response_model=ReservaPagina, summary="Listar reservas")
async def listar_reservas(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_ANY))],
    desde: Annotated[dt.date | None, Query(description="Fecha local inicial")] = None,
    hasta: Annotated[dt.date | None, Query(description="Fecha local final")] = None,
    professional_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
    customer_id: uuid.UUID | None = None,
    estado: BookingStatus | None = None,
    solo_pendientes: Annotated[bool, Query(description="Turnos futuros sin cerrar")] = False,
    q: Annotated[
        str | None,
        Query(
            description=(
                "Busqueda libre por nombre o telefono del cliente. Matchea parcial: "
                '"juan" o "54911" encuentran lo mismo que el numero completo.'
            )
        ),
    ] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Reservas del negocio, filtrables.

    `desde`/`hasta` son **fechas locales del negocio**, no UTC: un filtro por UTC
    dejaria afuera el turno de las 22:00 del dia pedido, que en Buenos Aires ya es
    el dia siguiente. Por eso el filtro va por `bookings.local_date`, que ya esta
    calculada con el timezone del negocio.

    Devuelve el total ademas de la pagina para que el panel pueda mostrar "pagina 3
    de 47" sin adivinar por si la ultima vino llena.
    """
    filtros = bookings_admin.ReservaFiltros(
        desde=desde,
        hasta=hasta,
        professional_id=professional_id,
        service_id=service_id,
        customer_id=customer_id,
        estado=estado,
        solo_pendientes=solo_pendientes,
        busqueda=q,
        limite=limite,
        offset=offset,
    )
    filas, total = await bookings_admin.listar_reservas(sesion, _bid(principal), filtros)
    return ReservaPagina(
        items=[_a_reserva_out(f) for f in filas],
        total=total,
        limite=limite,
        offset=offset,
    )


def _a_reserva_out(detalle: bookings_admin.ReservaDetalle) -> ReservaOut:
    """Arma el schema de salida desde el detalle con nombres.

    Los nombres vienen del `LEFT JOIN` de la consulta y no de consultas aparte por
    fila: la version ingenua --servicio, profesional y cliente por cada reserva-- es
    la razon por la que un listado de 50 filas tarda medio segundo.
    """
    b = detalle.booking
    return ReservaOut(
        id=b.id,
        status=b.status,
        source=b.source,
        starts_at=b.starts_at,
        ends_at=b.ends_at,
        local_date=b.local_date,
        duration_minutes=b.duration_minutes,
        price_snapshot=b.price_snapshot,
        currency=b.currency,
        service_id=b.service_id,
        professional_id=b.professional_id,
        customer_id=b.customer_id,
        notes=b.notes,
        motivo_consulta=b.motivo_consulta,
        cobertura=b.cobertura,
        cancel_reason=b.cancel_reason,
        cancelled_at=b.cancelled_at,
        created_at=b.created_at,
        servicio_nombre=detalle.servicio_nombre,
        profesional_nombre=detalle.profesional_nombre,
        cliente_nombre=detalle.cliente_nombre,
        cliente_telefono=detalle.cliente_telefono,
    )


@router.get(
    "/reservas/{booking_id}",
    response_model=ReservaOut,
    summary="Ver una reserva",
)
async def leer_reserva(
    booking_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_ANY))],
) -> Any:
    detalle = await bookings_admin.obtener_reserva(sesion, booking_id, business_id=_bid(principal))
    return _a_reserva_out(detalle)


@router.get(
    "/reservas/{booking_id}/eventos",
    response_model=list[EventoReservaOut],
    summary="Historial de una reserva",
)
async def eventos_reserva(
    booking_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_ANY))],
) -> Any:
    """La traza de auditoria: creada, reprogramada, cancelada, cerrada.

    Es la unica fuente de "que paso con este turno". El estado actual dice como termino
    la reserva; esta lista dice como llego hasta ahi, que es lo que necesita el
    administrador cuando un cliente reclama que le movieron el horario.
    """
    await bookings_admin.obtener_reserva(sesion, booking_id, business_id=_bid(principal))
    result = await sesion.execute(
        select(BookingEvent)
        .where(
            BookingEvent.booking_id == booking_id,
            BookingEvent.business_id == _bid(principal),
        )
        .order_by(BookingEvent.created_at)
    )
    return list(result.scalars())


@router.post(
    "/reservas/{booking_id}/cancelar",
    response_model=ReservaOut,
    summary="Cancelar una reserva desde el panel",
)
async def cancelar_reserva(
    booking_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_WRITE_ANY))],
    cuerpo: Annotated[CancelarDesdePanelIn | None, Body()] = None,
) -> Any:
    """Cancela sin pedir secure token, porque la autorizacion es el principal.

    Aplica las mismas reglas que el cancelado del cliente: respeta la ventana de
    cancelacion del negocio y no cancela lo que ya empezo. Un negocio que necesite
    cancelar en cualquier momento pone la ventana en 0.

    Cancelar en cascada los recordatorios programados, igual que en el camino
    publico: un turno cancelado al que le saltan dos recordatorios despues es la
    peor clase de recordatorio.
    """
    business = await negocios.get_business(sesion, _bid(principal))
    await bookings_admin.cancelar_desde_panel(
        sesion,
        booking_id,
        business_id=business.id,
        cancellation_window_minutes=business.cancellation_window_minutes,
        motivo=cuerpo.motivo if cuerpo else None,
        actor_user_id=principal.user_id,
    )
    detalle = await bookings_admin.obtener_reserva(sesion, booking_id, business_id=_bid(principal))
    return _a_reserva_out(detalle)


@router.post(
    "/reservas/{booking_id}/estado",
    response_model=ReservaOut,
    summary="Marcar la reserva como completada o no-asistio",
)
async def marcar_estado(
    booking_id: uuid.UUID,
    cuerpo: EstadoFinalIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_WRITE_ANY))],
) -> Any:
    """Cierra el turno: el cliente vino, o no vino.

    Solo se permite si el turno **ya termino**. Un "no asistio" antes de la hora seria
    una mentira en la agenda, y un "completado" antes de la hora es un error de dedo
    que despues nadie puede distinguir de un dato real.
    """
    await bookings_admin.marcar_estado_final(
        sesion,
        booking_id,
        business_id=_bid(principal),
        estado=cuerpo.estado,
        actor_user_id=principal.user_id,
    )
    detalle = await bookings_admin.obtener_reserva(sesion, booking_id, business_id=_bid(principal))
    return _a_reserva_out(detalle)


@router.post(
    "/reservas/{booking_id}/reprogramar",
    response_model=ReservaOut,
    summary="Reprogramar una reserva desde el panel",
)
async def reprogramar_reserva(
    booking_id: uuid.UUID,
    cuerpo: ReprogramarDesdePanelIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_WRITE_ANY))],
) -> Any:
    """Mueve el turno sin pedir el secure token del cliente.

    Es el cancelado/reprogramar del admin: la autorizacion es el `Principal`, no el
    token que se le mando al cliente por WhatsApp. Las reglas son las mismas que en
    el flujo publico --no se mueve una reserva cancelada o cerrada, el horario nuevo
    no puede estar en el pasado y la EXCLUDE sigue siendo la autoridad
    anti-solapamiento: si el horario nuevo ya esta tomado, la base responde 409.
    """
    business = await negocios.get_business(sesion, _bid(principal))
    await bookings_admin.reprogramar_desde_panel(
        sesion,
        booking_id,
        business_id=business.id,
        new_starts_at=cuerpo.new_starts_at,
        new_ends_at=cuerpo.new_ends_at,
        new_duration_minutes=cuerpo.new_duration_minutes,
        timezone=business.timezone,
        actor_user_id=principal.user_id,
        # El panel escribe la hora a mano: grilla de 1 minuto y sin antelacion,
        # pero con las reglas reales de agenda (horario, bloqueos, feriados,
        # solapamiento) verificadas por el mismo motor que la vista publica.
        agenda=ReglasAgenda.de_negocio(business, min_lead_minutes=0, slot_interval_minutes=1),
    )
    detalle = await bookings_admin.obtener_reserva(sesion, booking_id, business_id=_bid(principal))
    return _a_reserva_out(detalle)


@router.post(
    "/reservas/walkin",
    response_model=ReservaOut,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar un cliente sin reserva",
)
async def registrar_walkin(
    cuerpo: WalkinIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_WALKIN))],
) -> Any:
    """Agrega a mano un cliente que llego al mostrador (§23).

    Es una reserva mas: ocupa horario, aparece en la agenda y puede chocar con la
    EXCLUDE si ese horario ya estaba tomado. La unica diferencia es que no dispara
    WhatsApp, porque el cliente esta ahi mismo y un recordatorio de dos horas para
    alguien que ya llego es directamente falso.

    El horario puede no estar en la grilla de la disponibilidad --un turno entre dos
    reservas, por ejemplo-- y aun asi se registra. La EXCLUDE es la autoridad: si el
    hueco esta libre, el turno es valido. Prefijar esta operacion con una validacion
    de grilla haria que el panel no pueda registrar la realidad, y la agenda dejaria
    de reflejar lo que paso.
    """
    business = await negocios.get_business(sesion, _bid(principal))
    booking = await bookings_admin.registrar_walkin(
        sesion,
        business_id=business.id,
        service_id=cuerpo.service_id,
        professional_id=cuerpo.professional_id,
        customer_first_name=cuerpo.customer_first_name,
        customer_last_name=cuerpo.customer_last_name,
        customer_phone_e164=cuerpo.customer_phone_e164,
        starts_at=cuerpo.starts_at,
        timezone=business.timezone,
        actor_user_id=principal.user_id,
        notas=cuerpo.notas,
        motivo_consulta=cuerpo.motivo_consulta,
        cobertura=cuerpo.cobertura,
    )
    detalle = await bookings_admin.obtener_reserva(sesion, booking.id, business_id=_bid(principal))
    return _a_reserva_out(detalle)


@router.get(
    "/estadisticas",
    response_model=EstadisticasOut,
    summary="Resumen estadistico de reservas",
)
async def resumen_estadisticas(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_ANY))],
    desde: Annotated[
        dt.date | None, Query(description="Fecha local inicial (default: hace 29 dias)")
    ] = None,
    hasta: Annotated[dt.date | None, Query(description="Fecha local final (default: hoy)")] = None,
) -> Any:
    """Tarjetas del panel admin: ingresos, volumen, cancelaciones y ocupacion.

    La ventana va por **fechas locales del negocio** (`bookings.local_date`), igual
    que el listado de reservas. Sin parametros muestra los ultimos 30 dias corriendo,
    que es lo que alcanza a ver un admin sin tocar nada.
    """
    business = await negocios.get_business(sesion, _bid(principal))
    hoy = now().astimezone(_zona(business.timezone)).date()
    fin = hasta or hoy
    inicio = desde or (fin - dt.timedelta(days=29))
    resumen = await bookings_admin.resumen_estadistico(
        sesion,
        _bid(principal),
        desde=inicio,
        hasta=fin,
    )
    return EstadisticasOut(
        desde=resumen.desde,
        hasta=resumen.hasta,
        total_reservas=resumen.total_reservas,
        ingresos=resumen.ingresos,
        tasa_cancelacion=resumen.tasa_cancelacion,
        por_profesional=[
            OcupacionProfesionalOut(
                professional_id=p.professional_id,
                nombre=p.nombre,
                turnos=p.turnos,
                cancelados=p.cancelados,
            )
            for p in resumen.por_profesional
        ],
    )


# --------------------------------------------------------------------------- #
# Agenda del profesional (§21)
# --------------------------------------------------------------------------- #


@router.get(
    "/profesional/agenda",
    response_model=list[ReservaOut],
    summary="Mi agenda",
)
async def mi_agenda(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_OWN))],
    desde: Annotated[dt.date | None, Query()] = None,
    hasta: Annotated[dt.date | None, Query()] = None,
) -> Any:
    """Turnos del profesional que esta mirando, para una ventana de fechas.

    Se resuelve el `professional_id` desde el `user_id` del principal, nunca desde un
    parametro. Aceptar un `professional_id` en la URL permitiria que un profesional con
    `BOOKINGS_READ_OWN` lea la agenda de otro cambiando un query param: el scope dice
    "los suyos" y la URL no puede ampliarlo.
    """
    professional_id = await _professional_id_del_principal(sesion, principal)
    if professional_id is None:
        return []

    business = await negocios.get_business(sesion, _bid(principal))
    tz = _zona(business.timezone)
    hoy = now().astimezone(tz).date()
    inicio = dt.datetime.combine(desde or hoy, dt.time.min, tzinfo=tz)
    fin = dt.datetime.combine(hasta or hoy, dt.time.max, tzinfo=tz)

    filas = await bookings_admin.agenda_del_profesional(
        sesion, _bid(principal), professional_id, desde=inicio, hasta=fin
    )
    return [_a_reserva_out(f) for f in filas]


def _zona(timezone: str) -> ZoneInfo:
    """El timezone del negocio. Lanza `ZoneInfoNotFoundError` si esta mal guardado.

    Que lance es correcto: el timezone se valida al guardarlo, asi que si aparece
    aca es que alguien lo metio en la base saltandose el servicio. Un `timezone`
    invalido no puede caerse a un default silencioso, porque las fechas locales de la
    agenda dejarian de coincidir con las que ve el cliente.
    """
    return ZoneInfo(timezone)


async def _professional_id_del_principal(
    sesion: AsyncSession, principal: Principal
) -> uuid.UUID | None:
    """El `professional_id` del usuario autenticado, o `None` si no es profesional.

    Va por `business_users.id`, que es el `user_id` del token. Un administrador que
    entra al panel del profesional no tiene profesional asociado y recibe una agenda
    vacia en vez de un error: no es un caso roto, es un rol que no usa esa vista.
    """
    result = await sesion.execute(
        select(Professional.id).where(
            Professional.business_id == _bid(principal),
            Professional.user_id == principal.user_id,
            Professional.archived_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


# --------------------------------------------------------------------------- #
# Clientes
# --------------------------------------------------------------------------- #


@router.get("/clientes", response_model=list[ClienteListadoOut], summary="Listar clientes")
async def listar_clientes(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.CLIENTS_READ))],
    busqueda: Annotated[str | None, Query(max_length=100)] = None,
    solo_optout: Annotated[bool, Query()] = False,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Clientes del negocio, con su historial de reservas.

    El conteo de reservas y la fecha de la ultima se agregan en la misma consulta, no
    como columnas de `customers`: guardarlos seria una segunda fuente de verdad que
    se desincroniza en la primera cancelacion, y el panel empezaria a mentir sin que
    nadie se entere.
    """
    filas = await clientes.listar_clientes(
        sesion,
        _bid(principal),
        busqueda=busqueda,
        solo_optout=solo_optout,
        limite=limite,
        offset=offset,
    )
    return [
        ClienteListadoOut(
            **ClienteOut.model_validate(item.customer).model_dump(),
            total_reservas=item.booking_count,
            ultima_reserva=item.last_booking_at,
            total_gastado=item.total_gastado,
            profesional_mas_frecuente=item.profesional_mas_frecuente,
        )
        for item in filas
    ]


@router.get(
    "/clientes/{customer_id}/reservas",
    response_model=ReservaPagina,
    summary="Historial de reservas de un cliente",
)
async def historial_reservas_cliente(
    customer_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.CLIENTS_READ))],
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Todas las reservas de un cliente, para el historial del modal del panel.

    Reutiliza el listado de reservas con el filtro `customer_id`: la fila trae
    servicio, profesional, precio y estado, que es exactamente lo que pinta el
    historial. El cliente se valida primero con `obtener_cliente` para que un
    `customer_id` de otro tenant sea un 404 y no una lista vacia--la misma regla
    que ya aplica `GET /clientes/{id}`.
    """
    await clientes.obtener_cliente(sesion, customer_id, business_id=_bid(principal))
    filas, total = await bookings_admin.listar_reservas(
        sesion,
        _bid(principal),
        bookings_admin.ReservaFiltros(
            customer_id=customer_id,
            limite=limite,
            offset=offset,
        ),
    )
    return ReservaPagina(
        items=[_a_reserva_out(f) for f in filas],
        total=total,
        limite=limite,
        offset=offset,
    )


@router.get("/clientes/{customer_id}", response_model=ClienteOut, summary="Ver un cliente")
async def leer_cliente(
    customer_id: uuid.UUID,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.CLIENTS_READ))],
) -> Any:
    return await clientes.obtener_cliente(sesion, customer_id, business_id=_bid(principal))


@router.patch(
    "/clientes/{customer_id}",
    response_model=ClienteOut,
    summary="Editar un cliente",
)
async def editar_cliente(
    customer_id: uuid.UUID,
    cuerpo: ClientePatch,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.CLIENTS_WRITE))],
) -> Any:
    """Edita nombre, notas y estado de mensajes.

    El opt-out y el marketing se mueven juntos porque la base tiene un
    `CHECK` que lo exige: un cliente dado de baja tiene `marketing_opt_in = false`.
    Sacar el opt-out **no** reactiva el marketing solo; volver a dar permiso de
    marketing es otra decision, con su propio campo en el mismo pedido.
    """
    cambios = cuerpo.model_dump(exclude_unset=True)
    return await clientes.actualizar_cliente(
        sesion,
        customer_id,
        _bid(principal),
        clientes.CustomerUpdate(**cambios),
    )


# --------------------------------------------------------------------------- #
# Reportes (Fase D-2)
# --------------------------------------------------------------------------- #


@router.get(
    "/reportes/mensual",
    summary="Exportar las reservas de un mes en CSV o XLSX",
)
async def reporte_mensual(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BOOKINGS_READ_ANY))],
    mes: Annotated[
        str,
        Query(
            pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
            description=(
                "Mes a exportar en formato YYYY-MM, en el timezone del negocio: "
                "el turno de las 23:30 del 31 es del mes siguiente en UTC."
            ),
        ),
    ],
    formato: Annotated[
        Literal["csv", "xlsx"],
        Query(description="Formato de la exportacion: CSV plano o XLSX con resumen."),
    ] = "csv",
    professional_id: uuid.UUID | None = None,
    estado: Annotated[
        BookingStatus | None,
        Query(description="Filtra la exportacion por estado de reserva."),
    ] = None,
) -> Response:
    """Exporta las reservas del mes como archivo para descargar.

    El archivo viaja como `attachment` (`reservas_2026-10.csv` / `.xlsx`) y
    trae **solo las reservas del mes pedido**: la ventana es `local_date`, la
    misma que usa todo el panel. Sin reservas para el mes y los filtros, se
    responde 404 en vez de un archivo vacio--el panel muestra "Sin datos" y no
    descarga nada.

    El XLSX agrega una hoja "Resumen": total de reservas, ingresos (solo
    `confirmed`/`completed`: una cancelada no es dinero que entro), canceladas
    y el desglose de ingresos por profesional y por servicio.
    """
    filas, zona = await reportes.reservas_del_mes(
        sesion,
        _bid(principal),
        mes=mes,
        professional_id=professional_id,
        estado=estado,
    )
    if not filas:
        raise NotFoundError("Sin reservas para el mes y los filtros elegidos.")

    if formato == "csv":
        contenido = reportes.generar_csv(filas, zona)
        media = "text/csv; charset=utf-8"
    else:
        contenido = reportes.generar_xlsx(filas, zona)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    return Response(
        content=contenido,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="reservas_{mes}.{formato}"'},
    )


# --------------------------------------------------------------------------- #
# Configuracion de WhatsApp (Fase D-3)
# --------------------------------------------------------------------------- #


@router.get(
    "/config/whatsapp",
    response_model=WhatsappConfigOut,
    summary="Ver la configuracion de WhatsApp del negocio",
)
async def ver_config_whatsapp(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> WhatsappConfigOut:
    """Estado de los recordatorios por WhatsApp: activo o inactivo.

    Sin fila en `whatsapp_connections` responde el default inactivo:
    todo negocio nace con los recordatorios apagados, y encenderlos
    es guardar la configuracion una vez. El token nunca vuelve al
    panel: se muestra solo el estado y sus ultimos cuatro caracteres,
    que alcanzan para reconocer de cual cuenta se trata.
    """
    config = await whatsapp_config.obtener_config(sesion, _bid(principal))
    return WhatsappConfigOut(**asdict(config))


@router.put(
    "/config/whatsapp",
    response_model=WhatsappConfigOut,
    summary="Guardar la configuracion de WhatsApp del negocio",
)
async def guardar_config_whatsapp(
    datos: WhatsappConfigIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> WhatsappConfigOut:
    """Crea o actualiza la conexion de WhatsApp del negocio.

    `activo=true` enciende los recordatorios 24h y 2h; se exige el
    Phone Number ID y el token porque una conexion "activa" sin
    credenciales crearia recordatorios que nunca salen y un panel
    que dice lo contrario. Desactivar conserva las credenciales:
    volver a encender es un click, no volver a pegar el secreto.

    El token se guarda cifrado con Fernet (`ENCRYPTION_KEY`), nunca
    en claro. Quien lo guarda lo pega una sola vez: despues este
    endpoint no lo devuelve, solo la marca de "hay token configurado".
    """
    config = await whatsapp_config.guardar_config(
        sesion,
        _bid(principal),
        activo=datos.activo,
        phone_number_id=datos.phone_number_id,
        access_token=datos.access_token,
        reminder_24h_template=datos.reminder_24h_template,
        reminder_2h_template=datos.reminder_2h_template,
        latitude=datos.latitude,
        longitude=datos.longitude,
    )
    return WhatsappConfigOut(**asdict(config))


@router.post(
    "/config/whatsapp/connect",
    response_model=WhatsappConnectOut,
    summary="Conectar la cuenta de WhatsApp del negocio (Embedded Signup)",
)
async def conectar_whatsapp(
    datos: WhatsappConnectIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> WhatsappConnectOut:
    """Intercambia el `code` de Facebook Login por credenciales de Meta.

    El flujo de Conectar WhatsApp (Fase 0.5): el admin autoriza con su cuenta
    de Facebook en un popup (`whatsapp_business_management`), el navegador
    recibe un `code` de un solo uso y este endpoint lo cambia por un token de
    acceso **del lado del servidor** --el `client_secret` nunca viaja al
    navegador--, lee el WABA del negocio y guarda la conexion cifrada con
    Fernet en `whatsapp_connections`.

    El registro del numero queda **pendiente** a proposito: requiere el chip
    con el SMS de verificacion de Meta, que no esta disponible en esta etapa.
    La conexion se guarda como `pending` e inactiva (la outbox la saltea) y se
    completa cuando el negocio registra el numero y activa el switch. Si el
    negocio ya tenia numero y la conexion estaba activa, refrescar el token no
    la apaga.
    """
    settings = get_settings()
    if not settings.meta_app_id or not settings.meta_app_secret.get_secret_value():
        raise ValidationError(
            "Conectar WhatsApp no esta disponible: la plataforma no configuro la "
            "app de Meta (META_APP_ID y META_APP_SECRET)."
        )

    try:
        token = await meta_signup.intercambiar_code(
            datos.code, datos.redirect_uri, settings=settings
        )
    except meta_signup.MetaSignupError as exc:
        raise ValidationError(str(exc)) from exc

    try:
        wabas = await meta_signup.listar_wabas(token.access_token, settings=settings)
    except meta_signup.MetaSignupError as exc:
        raise ValidationError(str(exc)) from exc

    if not wabas:
        return WhatsappConnectOut(
            status="sin_waba",
            mensaje=(
                "El usuario de Meta no tiene un WABA (cuenta de WhatsApp Business). "
                "Crealo en la consola de Meta for Developers y volve a conectar."
            ),
        )

    waba = wabas[0]
    try:
        config = await whatsapp_config.guardar_conexion_pendiente(
            sesion,
            _bid(principal),
            access_token=token.access_token,
            expires_in=token.expires_in,
            waba_id=waba.waba_id,
            display_phone=waba.display_phone,
            phone_number_id=waba.phone_number_id,
            quality_rating=waba.quality_rating,
            messaging_limit_tier=waba.messaging_limit_tier,
        )
    except IntegrityError as exc:
        # Unica conexion por WABA: si ya pertenece a otro negocio, el guardado
        # choca con `uq_whatsapp_connections_waba_id`. Chequeo previo no hay a
        # proposito --el dato que importa es el mismo que el constraint, y un
        # guardado optimista con 409 al choque es mas simple que un SELECT +
        # un race que igual habria que atrapar.
        raise ConflictError("Esa cuenta de WhatsApp ya esta conectada a otro negocio.") from exc

    mensaje = (
        "Cuenta de WhatsApp conectada. Falta registrar el numero del WABA "
        f"{waba.waba_id} (requiere el chip con el SMS de Meta) y activar el "
        "switch de recordatorios."
        if not config.activo
        else "Conexion actualizada: el negocio ya tenia numero y sigue activo."
    )
    return WhatsappConnectOut(
        status="connected",
        mensaje=mensaje,
        waba_id=waba.waba_id,
        waba_display_phone=waba.display_phone,
        phone_number_id=waba.phone_number_id,
        activo=config.activo,
    )


# --------------------------------------------------------------------------- #
# Notificaciones (diagnostico del panel)
# --------------------------------------------------------------------------- #


@router.get(
    "/notificaciones",
    response_model=list[dict],
    summary="Ver el estado de los mensajes programados",
)
async def listar_notificaciones(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
    reserva_id: Annotated[uuid.UUID | None, Query()] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Any:
    """Los mensajes programados y su estado. Diagnostico, no gestion.

    Existe para responder "¿le llego el recordatorio a este cliente?". Un recordatorio
    que salio a las 10:07 y el cliente dice que no le llego, y la respuesta esta en
    estas filas: el estado es `sent`, o `pending` con el motivo del reintento, o
    `skipped` porque el cliente pidio no recibir mensajes.

    Es de solo lectura y no reintenta nada. Reintentar desde el panel permitiria
    duplicar mensajes a un cliente que ya los recibio, y esa decision necesita un
    criterio que todavia no esta definido.
    """
    filtros = [
        NotificationRequest.business_id == _bid(principal),
    ]
    if reserva_id is not None:
        filtros.append(NotificationRequest.booking_id == reserva_id)

    result = await sesion.execute(
        select(NotificationRequest)
        .where(*filtros)
        .order_by(NotificationRequest.scheduled_for.desc())
        .limit(limite)
    )
    return [
        {
            "id": str(n.id),
            "booking_id": str(n.booking_id),
            "kind": str(n.kind),
            "status": str(n.status),
            "attempts": n.attempts,
            "max_attempts": n.max_attempts,
            "scheduled_for": n.scheduled_for,
            "error": n.error,
        }
        for n in result.scalars()
    ]


# --------------------------------------------------------------------------- #
# Configuracion de Pagos (Fase 9.1)
# --------------------------------------------------------------------------- #


@router.get(
    "/config/payments",
    response_model=PaymentConfigOut,
    summary="Ver la configuracion de Mercado Pago",
)
async def ver_config_pagos(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> PaymentConfigOut:
    """Estado de la cuenta de Mercado Pago del negocio.

    Sin fila en `mp_payment_accounts` responde el default inactivo. El access
    token nunca vuelve: se muestra solo enmascarado (`****1234`) y una marca de
    "hay token guardado", suficiente para reconocer la cuenta.
    """
    vista = await pagos_config.obtener_cuenta(sesion, _bid(principal))
    if vista is None:
        return PaymentConfigOut(
            activo=False,
            token_masked=None,
            has_token=False,
            created_at=None,
            updated_at=None,
        )
    return _payment_config_out(vista)


@router.put(
    "/config/payments",
    response_model=PaymentConfigOut,
    summary="Guardar credenciales de Mercado Pago",
)
async def guardar_config_pagos(
    datos: PaymentConfigIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> PaymentConfigOut:
    """Crea o actualiza la cuenta de Mercado Pago del negocio.

    `access_token` viaja una sola vez y se guarda cifrado con Fernet
    (`ENCRYPTION_KEY`); despues el panel solo ve la mascara. Guardar con
    `access_token=None` y `activo=false` apaga la cuenta sin borrar el secreto:
    volver a encender es un click, no volver a pegar el token.
    """
    try:
        vista = await pagos_config.guardar_cuenta(
            sesion,
            _bid(principal),
            access_token=datos.access_token,
            public_key=datos.public_key,
            sandbox=datos.sandbox,
            is_active=datos.activo,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    return _payment_config_out(vista)


@router.get(
    "/config/payments/policy",
    response_model=PaymentPolicyOut,
    summary="Ver la politica de pago de reservas",
)
async def ver_politica_pago(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> PaymentPolicyOut:
    """Que se exige al reservar online: nada, seña o pago completo.

    El default es `none`: ningun negocio cambia su flujo de reserva hasta que
    configura una politica a proposito.
    """
    politica = await pagos_config.obtener_politica_pago(sesion, _bid(principal))
    if politica is None:
        raise NotFoundError("El negocio no existe.")
    return PaymentPolicyOut(**politica)


@router.put(
    "/config/payments/policy",
    response_model=PaymentPolicyOut,
    summary="Guardar la politica de pago de reservas",
)
async def guardar_politica_pago(
    datos: PaymentPolicyIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> PaymentPolicyOut:
    """Guarda la politica de pago, validando la coherencia seña/porcentaje.

    `deposit` exige `deposit_mode` y `deposit_value`; un porcentaje no puede pasar
    de 100. La validacion vive en el servicio, que es quien conoce la regla, y el
    router solo traduce el `ValueError` a un 422 con el motivo.
    """
    try:
        politica = await pagos_config.guardar_politica_pago(
            sesion,
            _bid(principal),
            policy=datos.policy,
            deposit_mode=datos.deposit_mode,
            deposit_value=datos.deposit_value,
            deposit_non_refundable=datos.deposit_non_refundable,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    return PaymentPolicyOut(**politica)


@billing_router.get(
    "/suscripcion",
    response_model=SubscriptionStatusOut,
    summary="Ver el estado de la suscripcion del negocio",
)
async def ver_suscripcion(
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> SubscriptionStatusOut:
    """Plan actual y estado del preapproval de Mercado Pago.

    `status="none"` cuando nunca se activo Pro. El plan sale de `businesses.plan`
    y el estado del registro de `mp_subscriptions`: son dos datos y pueden no
    coincidir, que es justamente lo que el panel necesita ver.

    Ademas expone la ventana del mes gratis (`trial_ends_at`, `dias_restantes`,
    `es_publicable`) y `checkout_url`, para que el panel muestre el aviso de
    vencimiento sin reimplementar la regla de `publicacion`. Este endpoint vive en
    `billing_router`, **sin** la guardia de plan: es la salida del 402.
    """
    estado = await suscripciones.estado_suscripcion(sesion, _bid(principal))
    respuesta = SubscriptionStatusOut(**estado, checkout_url=url_de_pago())
    # Datos de transferencia + pro_until: se agregan aqui y no en el servicio de
    # suscripciones porque son de la capa de cobro manual, no de la de MP.
    negocio = await sesion.get(Business, _bid(principal))
    respuesta.pro_until = negocio.pro_until.isoformat() if negocio and negocio.pro_until else None
    datos = pro_pagos.datos_de_transferencia()
    respuesta.transferencia = TransferenciaOut(
        banco=datos["banco"],
        cbu=datos["cbu"],
        alias=datos["alias"],
        titular=datos["titular"],
        monto=datos["monto"],
        moneda=datos["moneda"],
        whatsapp_soporte=datos["whatsapp_soporte"],
        enlace_whatsapp=pro_pagos.enlace_whatsapp_comprobante(negocio.name if negocio else "", ""),
    )
    return respuesta


@billing_router.post(
    "/payments/intent",
    response_model=PaymentIntentOut,
    summary="Registrar el intento de pago del plan Pro por transferencia",
)
async def crear_payment_intent(
    datos: PaymentIntentIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_READ))],
) -> PaymentIntentOut:
    """Guarda el intento de pago `pending` y devuelve el enlace de WhatsApp.

    Vive en `billing_router` (sin guardia de plan) porque es la salida del
    vencimiento: un negocio con el trial vencido tiene que poder declarar que
    pagó. No activa nada: la activacion la hace el admin al aprobar.
    """
    negocio = await sesion.get(Business, _bid(principal))
    if negocio is None:
        raise NotFoundError("Negocio no encontrado")
    if datos.business_name and datos.business_name != negocio.name:
        raise ValidationError("El nombre del negocio no coincide con la cuenta.")
    if (
        datos.amount is not None
        and abs(datos.amount - get_settings().pro_transfer_price_ars) > 0.01
    ):
        raise ValidationError("El monto no coincide con el precio del plan Pro.")

    pago = await pro_pagos.crear_intento(
        sesion,
        negocio,
        email=datos.email,
        fecha_transferencia=datos.fecha_transferencia,
    )
    await sesion.commit()
    return PaymentIntentOut(
        payment_id=str(pago.id),
        status=pago.status.value,
        enlace_whatsapp=pro_pagos.enlace_whatsapp_comprobante(negocio.name, datos.email),
        mensaje_confirmacion=(
            "¡Listo! Cuando el equipo de Tempus reciba tu comprobante por WhatsApp, "
            "activamos tu cuenta en menos de 2hs. Tu web de reservas seguirá pausada "
            "hasta entonces."
        ),
    )


@billing_router.post(
    "/suscripcion/activar",
    response_model=SubscriptionActivateOut,
    summary="Activar el plan Pro (suscripcion Mercado Pago)",
)
async def activar_suscripcion(
    datos: SubscriptionActivateIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> SubscriptionActivateOut:
    """Crea el preapproval y devuelve la URL de autorizacion de MP.

    El plan **no** cambia aca: pasa a `pro` cuando MP confirma por webhook. Esta
    respuesta es solo el `init_point` al que el admin tiene que ir a autorizar el
    cobro recurrente.
    """
    settings = get_settings()
    precio = settings.mercadopago_pro_plan_price
    if precio <= 0:
        raise ValidationError(
            "El plan Pro no tiene precio configurado: la plataforma debe definir "
            "MERCADOPAGO_PRO_PLAN_PRICE."
        )
    try:
        resultado = await suscripciones.activar_plan_pro(
            sesion,
            _bid(principal),
            back_url=datos.back_url,
            transaction_amount=precio,
            reason=datos.reason or "Suscripcion de plan Pro",
            frequency_type=datos.frequency_type or "months",
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    return SubscriptionActivateOut(
        subscription_id=resultado["subscription_id"],
        preapproval_id=resultado["preapproval_id"],
        status=resultado["status"],
        init_point=resultado["init_point"],
        next_billing_at=resultado["next_billing_at"],
        transaction_amount=resultado["amount"],
        currency=resultado["currency"],
    )


@billing_router.post(
    "/suscripcion/cancelar",
    response_model=SubscriptionCancelOut,
    summary="Cancelar la suscripcion Pro",
)
async def cancelar_suscripcion(
    datos: SubscriptionCancelIn,
    sesion: Sesion,
    principal: Annotated[Principal, Depends(require_scopes(Scope.BUSINESS_CONFIG_WRITE))],
) -> SubscriptionCancelOut:
    """Da de baja el preapproval y devuelve el negocio al plan `free`.

    Aun si MP falla, el corte local se hace igual: es peor seguir mostrando una
    suscripcion que ya no se va a poder cancelar. `motivo` se registra en el log.
    """
    try:
        resultado = await suscripciones.cancelar_suscripcion(sesion, _bid(principal))
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    logger.info("suscripcion_cancelada", motivo=datos.motivo)
    return SubscriptionCancelOut(**resultado)


def _payment_config_out(vista: dict[str, Any]) -> PaymentConfigOut:
    """Proyecta la vista del servicio al schema del panel.

    `PaymentConfigOut` tiene `extra="forbid"`, asi que no se puede volcar la vista
    entera (trae `business_id` y `sandbox`, que el panel no usa): se arma campo por
    campo.
    """
    return PaymentConfigOut(
        activo=vista["activo"],
        token_masked=vista["token_masked"],
        has_token=vista["has_token"],
        created_at=vista["created_at"],
        updated_at=vista["updated_at"],
    )


__all__ = ["router"]
