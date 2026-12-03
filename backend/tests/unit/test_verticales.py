"""Presets por rubro: una tabla de datos pura, sin base ni FastAPI.

Lo que se prueba no es la existencia de un `dict` sino las decisiones que el
producto toma a partir de el: que el default sea `estetica`, que un valor
inventado falle con un mensaje util, y que los campos de salud no aparezcan en
estetica. Si estos tests se rompen, el panel y la pagina publica empezarian a
pedirle "obra social" a una barberia.
"""

from __future__ import annotations

import pytest
from app.modules.businesses import verticales

pytestmark = pytest.mark.unit


class TestPerfiles:
    def test_cada_clave_tiene_su_perfil(self) -> None:
        for clave in verticales.Vertical:
            perfil = verticales.perfil(clave)
            assert perfil.clave is clave
            assert perfil.nombre
            assert perfil.glosario.servicio
            assert perfil.ejemplos_servicios

    def test_el_default_es_estetica(self) -> None:
        assert verticales.normalizar(None) is verticales.Vertical.ESTETICA
        assert verticales.perfil(None).clave is verticales.Vertical.ESTETICA

    def test_normaliza_mayusculas_y_espacios(self) -> None:
        assert verticales.validar("  SALUD ") == "salud"
        assert verticales.validar("Profesional") == "profesional"

    def test_un_rubro_inventado_falla_con_los_validos(self) -> None:
        with pytest.raises(ValueError, match="Rubro desconocido"):
            verticales.validar("kinesio")
        with pytest.raises(ValueError, match="estetica, salud, profesional"):
            verticales.perfil("otro")

    def test_salud_habla_de_paciente_y_consulta(self) -> None:
        perfil = verticales.perfil("salud")
        assert perfil.glosario.cliente == "paciente"
        assert perfil.glosario.clientes == "pacientes"
        assert perfil.glosario.servicio == "consulta"
        assert perfil.glosario.profesional == "especialista"

    def test_solo_salud_pide_cobertura(self) -> None:
        assert verticales.perfil("salud").mostrar_cobertura is True
        assert verticales.perfil("estetica").mostrar_cobertura is False
        assert verticales.perfil("profesional").mostrar_cobertura is False

    def test_motivo_visible_en_salud_y_profesionales(self) -> None:
        assert verticales.perfil("salud").mostrar_motivo is True
        assert verticales.perfil("profesional").mostrar_motivo is True
        assert verticales.perfil("estetica").mostrar_motivo is False

    def test_los_defaults_de_estetica_no_cambian_el_comportamiento_previo(self) -> None:
        defaults = verticales.perfil("estetica").defaults
        assert defaults.slot_interval_minutes == 15
        assert defaults.min_lead_minutes == 60
        assert defaults.cancellation_window_minutes == 120

    def test_profesionales_usa_grilla_de_30_minutos(self) -> None:
        assert verticales.perfil("profesional").defaults.slot_interval_minutes == 30
