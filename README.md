# Tempus

**Plataforma SaaS multi-tenant de gestiÃ³n de turnos y recordatorios por WhatsApp**  
Backend en Python/FastAPI + PostgreSQL Â· Frontend en React/TypeScript Â· Arquitectura orientada a producciÃ³n

[![CI](https://github.com/alesioandresv-ops/Tempus/actions/workflows/ci.yml/badge.svg)](https://github.com/alesioandresv-ops/Tempus/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1?logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-Frontend-3178C6?logo=typescript&logoColor=white)
![Tests](https://img.shields.io/badge/backend%20tests-2179%20collected-2ea44f)
![License](https://img.shields.io/badge/license-TBD-lightgrey)

> **Estado:** release candidate 1.0.0-rc1 · [release](https://github.com/alesioandresv-ops/Tempus/releases/tag/v1.0.0-rc1) · checklist de entrega en [ENTREGA.md](ENTREGA.md#entrega--tempus-v100-rc1).
>
> Conteo verificado en el working tree (2026-12-15): **2179 tests de backend recolectados** (pytest --collect-only -q). Es un conteo de colección, no una corrida completa de "passed"; la cobertura actual no fue medida con una corrida de cobertura limpia en este entorno.

---

## Resumen del proyecto

Tempus es un SaaS B2B para que negocios gestionen reservas online, agenda, clientes y recordatorios automÃ¡ticos por WhatsApp desde un solo sistema. EstÃ¡ diseÃ±ado como producto real: multi-rubro, multi-tenant, con aislamiento de datos por negocio, reglas de dominio en base de datos y despliegue reproducible.

**Problema que resuelve:** reemplazar la gestiÃ³n manual de turnos (mensajes sueltos, doble reserva, ausencias) por un flujo de reserva pÃºblica, confirmaciÃ³n y recordatorios con trazabilidad.

**Rubros soportados (un solo motor):** estÃ©tica/barberÃ­a, salud/consultorios y servicios profesionales. El rubro funciona como preset (vocabulario, defaults y campos opcionales), no como producto separado. Ver [ADR-0021](docs/adr/0021-multirrubro-y-presets.md).

## Lo que demuestra este proyecto (perfil tÃ©cnico)

- **Backend API:** diseÃ±o e implementaciÃ³n de API REST con FastAPI, validaciÃ³n con Pydantic, autenticaciÃ³n JWT, control de acceso por rol y manejo de errores consistente.
- **Arquitectura multi-tenant:** aislamiento por `business_id` con PostgreSQL Row Level Security (RLS), foreign keys compuestas y contexto de tenant por request/sesiÃ³n.
- **Modelado de dominio:** reglas crÃ­ticas en la base de datos (restricciÃ³n `EXCLUDE` para evitar doble reserva), migraciones versionadas con Alembic y decisiones documentadas en ADRs.
- **Calidad y testing:** 2179 tests automatizados recolectados (unitarios, integraciÃ³n, tenancy y concurrencia), pytest, CI en GitHub Actions, lint/format con Ruff y type checking con mypy en mÃ³dulos crÃ­ticos.
- **Seguridad aplicada:** hashing de contraseÃ±as con Argon2id, rate limiting, CSRF/origin checks, secretos cifrados en reposo (Fernet), separaciÃ³n de roles de BD (app vs migraciones).
- **Integraciones y async:** recordatorios por WhatsApp (Cloud API/Meta), webhooks/pagos (Mercado Pago), outbox/jobs en PostgreSQL para trabajo asÃ­ncrono.
- **Frontend productivo:** aplicaciÃ³n React + TypeScript + Vite con panel administrativo, flujo pÃºblico de reservas, validaciones y consumo de API.
- **DocumentaciÃ³n de ingenierÃ­a:** especificaciÃ³n funcional, arquitectura tÃ©cnica, 21 ADRs y runbooks operativos.

## Stack tecnolÃ³gico

| Ãrea | TecnologÃ­as |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic, SQLAlchemy (async), Alembic |
| Base de datos | PostgreSQL 18, Row Level Security (RLS), EXCLUDE constraints, pgcrypto-aware migrations |
| Frontend | React 18, TypeScript, Vite, React Router, TanStack Query |
| Auth / Seguridad | JWT (PyJWT), Argon2id (pwdlib/argon2-cffi), CSRF/origin validation, rate limiting, Fernet encryption |
| Testing / Calidad | pytest, pytest-asyncio, pytest-cov, Ruff, mypy, GitHub Actions CI |
| Infra / DevOps | Docker Compose, scripts operativos, despliegue Cloudflare + Render + Neon (perfil $0) |
| Integraciones | WhatsApp Business Platform (Cloud API), Mercado Pago, Turnstile |

## Arquitectura (alto nivel)

- **Monolito modular** por dominios (`auth`, `businesses`, `bookings`, `customers`, `professionals`, `services`, `schedules`, `availability`, `notifications`, `payments`) con un solo deploy.
- **Multi-tenancy por esquema compartido:** `business_id` en las tablas de negocio + RLS en PostgreSQL como Ãºltima capa de aislamiento.
- **Disponibilidad como dominio puro:** cÃ¡lculo de slots sin efectos secundarios; la persistencia y la concurrencia se resuelven en capas separadas.
- **PrevenciÃ³n de doble reserva en DB:** la consistencia no depende de â€œcheck-then-insertâ€ en la app.
- **Trabajo asÃ­ncrono en PostgreSQL:** outbox/jobs sin broker externo para mantener operaciÃ³n simple y confiable.
- **Decisiones trazables:** el â€œpor quÃ©â€ tÃ©cnico estÃ¡ en [`docs/adr/`](docs/adr/README.md).

## MÃ©tricas verificables (fuente del repo)

- **2179 tests de backend recolectados** (`cd backend && python -m pytest --collect-only -q`, 2026-12-15).
- **21 ADRs** con decisiones y alternativas descartadas (`docs/adr/`).
- **36 migraciones** Alembic numeradas manualmente (`backend/migrations/versions/`).
- **100 mÃ³dulos Python** en backend y **47 archivos TS/TSX** en frontend (conteo rÃ¡pido del repo).
- **CI en GitHub Actions**: formato/lint, migraciones (upgrade/downgrade/idempotencia), tests y build de frontend (`.github/workflows/ci.yml`).

> Nota: la cobertura porcentual histÃ³rica (93% en una fase anterior) figura en ADR-0016 como registro histÃ³rico; no se publica un % actual sin una corrida de cobertura completa y limpia en este entorno.

## Estado actual (honesto)

- **Producto:** RC funcional con flujo de alta, login, panel, reservas pÃºblicas, agenda y base de notificaciones/pagos.
- **PublicaciÃ³n de negocios:** autoservicio con 30 dÃ­as de trial; al vencer sin plan Pro, el panel pasa a solo lectura (HTTP 402) y la reserva pÃºblica se deshabilita (ver [ADR-0017](docs/adr/0017-publicabilidad-y-plan.md)).
- **En curso:** Fase 0.5 (Meta/WhatsApp Business Platform) â€” Embedded Signup/webhook implementado; validaciÃ³n viva depende de aprobaciÃ³n/chip. Runbook: [`docs/fase-05-meta.md`](docs/fase-05-meta.md).
- **Deuda conocida (transparente):** `mypy` completo de `app tests` no pasa aÃºn; el gate de CI exige `mypy` limpio en `app/core` y `app/modules/auth`. Detalle en la secciÃ³n â€œDeuda conocidaâ€.

## Arranque rÃ¡pido (local)

```bash
# 1. Base de datos (PostgreSQL 18, dos roles, dos bases)
docker compose up -d

# 2. Dependencias backend
cd backend
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"      # Windows
# pip install -e ".[dev]"                   # Linux/macOS

# 3. ConfiguraciÃ³n
cp ../.env.example .env

# 4. Migraciones
python -m alembic upgrade head

# 5. API
python -m uvicorn app.main:app --reload
```

API local:
- Docs: `http://localhost:8000/api/v1/docs`
- Health: `http://localhost:8000/healthz` y `http://localhost:8000/readyz`

Frontend (otra terminal):

```bash
cd frontend
npm install
npm run dev
```

## VerificaciÃ³n (calidad)

```bash
cd backend

# Lint y formato
python -m ruff format --check .
python -m ruff check .

# Type check (gate crÃ­tico usado en CI)
python -m mypy app/core app/modules/auth

# Tests (requiere PostgreSQL para integration/tenancy/concurrency)
python -m pytest
```

Para habilitar la suite completa localmente:

```bash
cd backend
python scripts/preparar_base_test.py
python -m pytest
```

Notas operativas importantes:
- Los tests de integraciÃ³n/tenancy/concurrency **se saltan** (no fallan) si no hay `TEST_DATABASE_URL`.
- La BD de tests se fuerza a `TEST_DATABASE_URL` (guardia para no escribir en la BD de desarrollo).
- En Windows, `tzdata` es requerido para validaciÃ³n de timezones IANA.

## Rate limiting y proxies (producciÃ³n)

Los lÃ­mites de seguridad identifican al cliente por `request.client.host`. DetrÃ¡s de un proxy, uvicorn debe confiar solo en proxies conocidos (`--forwarded-allow-ips` / `FORWARDED_ALLOW_IPS`).

Ejemplo (conceptual) detrÃ¡s de Cloudflare:

```bash
FORWARDED_ALLOW_IPS=$(curl -s https://www.cloudflare.com/ips-v4 | tr '\n' ',')
```

Si esto se configura mal, mÃºltiples usuarios pueden colapsar en un mismo bucket de rate limit (sÃ­ntoma tÃ­pico: 429 en login para todo el producto).

## Deuda conocida (transparencia tÃ©cnica)

- **`mypy app tests` no pasa completo.** El gate crÃ­tico de CI sÃ­ pasa: `app/core` y `app/modules/auth` estÃ¡n limpios.
- **Cobertura HTTP E2E de aislamiento cross-tenant**: la garantÃ­a existe a nivel DB/tenancy tests (`tests/tenancy/test_rls_isolation.py`), pero falta cubrir ese caso puntual en el script HTTP `diagnostico_bugs.py`.

## DocumentaciÃ³n tÃ©cnica

| Documento | Contenido |
|---|---|
| [`PROJECT_MASTER.md`](PROJECT_MASTER.md) | EspecificaciÃ³n funcional y de producto (quÃ© construir) |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | DiseÃ±o tÃ©cnico, modelo de datos, API, dominio, despliegue y roadmap |
| [`docs/adr/README.md`](docs/adr/README.md) | Ãndice de ADRs (decisiones arquitectÃ³nicas y trade-offs) |
| [`.env.example`](.env.example) | Variables de entorno documentadas (cubiertas por test) |
| [`ENTREGA.md`](ENTREGA.md) | Checklist de verificaciÃ³n y estado de entrega |

## Decisiones tÃ©cnicas destacadas

- **PostgreSQL RLS para aislamiento multi-tenant** (defensa en profundidad).
- **RestricciÃ³n `EXCLUDE` para anti double-booking** (consistencia en DB).
- **Dominio de disponibilidad puro** (testeable y predecible).
- **Outbox/jobs en PostgreSQL** (sin broker extra en etapa actual).
- **Roles de BD separados** (`tempus_app` runtime / `tempus_owner` migraciones).
- **Regla de publicabilidad centralizada** (`publicacion.py`) para evitar lÃ³gica duplicada.

## Seguridad y privacidad (diseÃ±o)

- Los datos de clientes finales no se exportan desde Tempus.
- La pÃ¡gina pÃºblica no expone email/telÃ©fono del cliente; usa identificadores de gestiÃ³n.
- Las rutas sensibles aplican controles de autenticaciÃ³n, rate limit y validaciones de origen/CSRF segÃºn flujo.

## Contacto profesional

- GitHub: [alesioandresv-ops](https://github.com/alesioandresv-ops)
- Repositorio: [Tempus](https://github.com/alesioandresv-ops/Tempus)

Si estÃ¡s evaluando este proyecto para una posiciÃ³n de desarrollo backend/full-stack, puedo recorrer la arquitectura, decisiones de diseÃ±o, trade-offs y estrategia de testing en una entrevista tÃ©cnica.



