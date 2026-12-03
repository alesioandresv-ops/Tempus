"""El catálogo de rubros tal como lo consume el frontend.

Lo que importa no es que el endpoint exista sino que **las etiquetas y los flags
viajen completos**: si `mostrar_cobertura` no llega, la página de reserva de un
consultorio no pide obra social; si falta el glosario, el panel vuelve a decir
"cliente" donde debería decir "paciente". Es el contrato entre el backend que
decide el vocabulario y el React que lo muestra.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.integration

URL_VERTICALES = "/api/v1/public/verticales"


class TestCatalogoDeRubros:
    async def test_devuelve_los_tres_rubros_de_lanzamiento(self, http_client: AsyncClient) -> None:
        respuesta = await http_client.get(URL_VERTICALES)

        assert respuesta.status_code == 200, respuesta.text
        claves = [perfil["clave"] for perfil in respuesta.json()]
        assert claves == ["estetica", "salud", "profesional"]

    async def test_salud_trae_su_vocabulario_y_sus_flags(self, http_client: AsyncClient) -> None:
        perfiles = {p["clave"]: p for p in (await http_client.get(URL_VERTICALES)).json()}
        salud = perfiles["salud"]

        assert salud["glosario"]["cliente"] == "paciente"
        assert salud["glosario"]["servicio"] == "consulta"
        assert salud["glosario"]["profesional"] == "especialista"
        assert salud["mostrar_motivo"] is True
        assert salud["mostrar_cobertura"] is True
        assert salud["defaults"]["min_lead_minutes"] == 120

    async def test_estetica_no_pide_datos_de_salud(self, http_client: AsyncClient) -> None:
        perfiles = {p["clave"]: p for p in (await http_client.get(URL_VERTICALES)).json()}
        estetica = perfiles["estetica"]

        assert estetica["mostrar_motivo"] is False
        assert estetica["mostrar_cobertura"] is False
        assert estetica["glosario"]["cliente"] == "cliente"

    async def test_profesionales_pide_motivo_pero_no_cobertura(
        self, http_client: AsyncClient
    ) -> None:
        perfiles = {p["clave"]: p for p in (await http_client.get(URL_VERTICALES)).json()}
        profesional = perfiles["profesional"]

        assert profesional["mostrar_motivo"] is True
        assert profesional["mostrar_cobertura"] is False
        assert profesional["glosario"]["reserva"] == "reunión"
