# ADR-0021: Multi-rubro con un solo motor y presets

- **Estado:** Aceptada
- **Fecha:** 2026-12-04
- **Referencia:** PROJECT_MASTER §2 (producto), §8 (flujo de reserva); ARCHITECTURE.md §5 (modelo de datos)
- **Migraciones:** `0033_vertical_negocio`, `0034_campos_reserva_vertical`

## Contexto

Tempus nació como agenda para barberías y peluquerías, pero el dominio ya era genérico:
`Business`, `Professional`, `Service`, `Customer`, `Booking`, horarios, bloqueos y
disponibilidad no saben de cortes ni de barbas. Lo específico de barbería estaba en el
copy (landing, alta, login, legal), en los ejemplos y en los seeds.

El producto quiere atender tres rubros de lanzamiento --estética/barbería, salud y
consultorios, servicios profesionales-- sin forkear la base de código ni duplicar el
motor. La tentación es hacer "Tempus Barber" y "Tempus Salud" como productos separados,
o meter `if vertical == "salud"` en cada pantalla. Las dos salidas terminan con tres
productos que se arreglan tres veces y un archivo que siempre quedó sin tocar.

Hay además una restricción de datos: una clínica necesita pedir **motivo de consulta** y
**obra social**, pero Tempus no es una historia clínica. Guardar diagnósticos, recetas o
adjuntos cambia el régimen de responsabilidad, el tamaño del problema de seguridad y el
producto que se está vendiendo.

Y hay una restricción de dominio: una agenda es de una persona. Un consultorio con dos
salas en paralelo no se modela con `professional = agenda` sin agregar recursos.

## Decisión

**Un solo motor, una sola base de código. El rubro es un preset, no un producto.**

### 1. Un registro puro como única fuente

`backend/app/modules/businesses/verticales.py` define `Vertical` (`estetica`, `salud`,
`profesional`) y un `PerfilVertical` por rubro con:

- **glosario**: cómo se llama negocio, profesional, servicio, cliente, reserva y la
  acción de reservar (en salud: consultorio, especialista, consulta, paciente, turno);
- **defaults**: `slot_interval_minutes`, `min_lead_minutes` y
  `cancellation_window_minutes`;
- **campos opcionales**: `mostrar_motivo` y `mostrar_cobertura`;
- **ejemplos de servicios** para el alta y la landing.

Es un módulo sin SQLAlchemy ni FastAPI: se importa desde un test, desde Pydantic y desde
el onboarding sin arrastrar dependencias. El frontend **no reimplementa el glosario**:
lo recibe de `GET /public/verticales` y lo expone con `PerfilVerticalProvider`,
`palabra` y `etiqueta` (`frontend/src/lib/verticales.tsx`). Ninguna pantalla decide por
su cuenta que "un paciente no es un cliente".

### 2. `vertical` es texto con CHECK, no un enum de PostgreSQL

`businesses.vertical` es `text NOT NULL DEFAULT 'estetica'` con
`CHECK (vertical IN ('estetica', 'salud', 'profesional'))`. `specialty` es texto
nullable y es copy, no una regla de negocio.

El catálogo de rubros va a crecer. `ALTER TYPE ... ADD VALUE` no es transaccional, así
que cada rubro nuevo obligaría a una migración especial que no puede correr dentro de la
transacción del deploy. Con texto + CHECK, agregar un rubro es tocar la lista del módulo
y una migración que reemplace el CHECK.

`estetica` es el default porque es el único rubro que el producto atendía antes de la
columna: todas las filas existentes quedan correctas sin backfill.

### 3. Una sola capa toca la base

El preset tiene cuatro capas --glosario, defaults, campos y copy-- y solo la tercera
toca el esquema, con dos columnas opcionales en `bookings`: `motivo_consulta` y
`cobertura`. Son **datos operativos de la reserva**, no ficha clínica:

- no se agregan a `customers` porque la cobertura puede cambiar entre turnos;
- `notes` sigue siendo la nota operativa del negocio; no se mezcla con el motivo del
  cliente;
- la respuesta pública de la reserva (`/r/{token}`) **no** los expone: el link se
  comparte y no necesita llevar información personal de más;
- no hay matrícula profesional, historia clínica, recetas ni adjuntos en v1.

### 4. Defaults solo al crear

El alta aplica los defaults del perfil (`onboarding/service.py`). Cambiar de rubro desde
Configuración **solo cambia etiquetas**: nunca re-aplica duración, anticipación ni
ventana de cancelación. Pisar la configuración que el dueño ya ajustó sería un bug
silencioso. Por la misma razón, el rubro se escribe con un `UPDATE` después de fijar el
GUC de tenant, sin cambiar la firma de `tempus_create_business` (función
`SECURITY DEFINER` con owner y ACL manuales).

### 5. Sin salas ni recursos en v1

`professional = agenda`. Un negocio que necesita dos consultas en paralelo a la misma
hora crea dos profesionales (uno por sala) o espera la fase de recursos. Se documenta
como limitación conocida en vez de simularla con horarios superpuestos.

### 6. Los rubros de lanzamiento se dicen explícitos

La landing ofrece Estética · Salud · Profesionales y aclara "también para otros servicios
con turnos". No promete "cualquier rubro": un producto que dice que sirve para todo no
le habla a ninguno, y los rubros que no están pensados (por ejemplo, restaurantes con
mesas) tienen otro modelo de dominio.

El rubro se elige en el alta (`/register?rubro=salud`) con `estetica` como default de la
API, y se puede cambiar después desde Configuración.

## Consecuencias

### Positivas

- **Agregar un rubro no duplica pantallas.** Se toca un registro y, si hace falta un
  campo nuevo, una migración. Las pantallas siguen siendo una sola con etiquetas
  dinámicas.
- **El vocabulario no se desincroniza.** El backend es la única fuente; el panel y la
  página pública pintan lo que reciben. Un test unitario fija que salud diga "paciente"
  y que estética no pida obra social.
- **El motor no se toca.** Disponibilidad, `EXCLUDE` anti-doble-reserva, RLS, WhatsApp,
  pagos y reprogramación son los mismos para los tres rubros.
- **El alcance de datos de salud queda acotado por diseño.** Motivo y cobertura son
  texto libre opcional; no hay diagnóstico, receta ni adjunto. La cláusula legal lo dice
  y el campo de motivo pide no incluir datos clínicos sensibles.
- **Los negocios existentes no cambian.** `estetica` por default deja las filas viejas
  correctas sin backfill y sin re-aplicar defaults.

### Negativas / costos aceptados

- **Hay dos listas que mantener:** el `StrEnum` del módulo y el CHECK de la migración.
  Se aceptan porque el CHECK es la garantía en la base y el módulo es la fuente del
  vocabulario; agregar un rubro exige tocar las dos, y los tests de alta y catálogo
  fallan si se olvida una.
- **Un rubro nuevo no trae su diseño.** El preset cubre glosario, defaults y flags; la
  landing y el copy de marketing se agregan a mano. Es deliberado: el copy vende, no se
  deduce de una tabla.
- **Cambiar de rubro no convierte los datos.** Un negocio que pasa de estética a salud
  conserva sus servicios y horarios; las etiquetas cambian, los precios y duraciones no.
  Es lo correcto, pero el dueño tiene que revisar su configuración.
- **Sin recursos, una clínica con salas paralelas no entra completa.** El workaround es
  un profesional por sala; la fase de recursos queda para cuando haya demanda real.

## Alternativas consideradas

### A) Productos separados por rubro (o forks)

Descarte: triplica el motor, los arreglos de disponibilidad y las migraciones. El bug de
doble reserva o de RLS se arreglaría tres veces, y la versión de barbería quedaría sin
los arreglos de la de salud.

### B) Enum de PostgreSQL para `vertical`

Descarte: `ALTER TYPE ... ADD VALUE` no es transaccional y no puede correr dentro de la
transacción del deploy. Justamente el catálogo que se quiere hacer crecer quedaría con
migraciones especiales. Texto + CHECK da la misma garantía sin esa rigidez.

### C) Etiquetas configurables por negocio (glosario libre)

Descarte: convierte cada negocio en un mini producto y hace imposible dar soporte o
escribir una guía. El valor del preset es que "consultorio" ya está resuelto; lo que el
negocio personaliza es su marca y sus servicios, no el vocabulario del producto.

### D) `if vertical === "salud"` repartido en las pantallas

Descarte: agregar un rubro se vuelve buscar strings en treinta archivos y siempre queda
uno sin tocar. El glosario vive en un registro y el frontend lo consume; no se copia.

### E) Modelar salas/recursos en v1

Descarte: es un cambio de dominio grande (recurso, disponibilidad por recurso, reserva
por recurso) para un caso que no es el negocio típico. `professional = agenda` cubre el
lanzamiento y la limitación queda escrita.

### F) Guardar historia clínica o matrícula

Descarte: cambia el producto, el régimen de responsabilidad y la superficie de seguridad.
Tempus gestiona el turno, no la atención. Motivo y cobertura alcanzan para que el
profesional sepa a qué viene el paciente; el resto vive en el sistema clínico del negocio.

### G) Re-aplicar defaults al cambiar de rubro

Descarte: un negocio de estética que pasa a salud perdería la duración y la anticipación
que ya ajustó, sin aviso. El rubro cambia etiquetas; la configuración es del dueño.

## Verificación

- `backend/tests/unit/test_verticales.py`: cada clave tiene perfil, el default es
  `estetica`, un rubro inventado falla con los válidos, salud habla de paciente/consulta
  y solo salud pide cobertura.
- `backend/tests/integration/test_public_verticales.py`: `GET /public/verticales`
  devuelve los tres rubros con glosario, flags y defaults; el alta y la reserva guardan
  motivo/cobertura, y la respuesta pública de la reserva no los expone.
- `backend/tests/integration/test_onboarding.py`: alta con `vertical=salud` persiste
  rubro y especialidad; sin rubro cae en `estetica`; un valor inválido da 422; cambiar
  de rubro desde el panel no re-aplica defaults.
- `backend/tests/integration/test_bookings_admin.py`: el panel y el walk-in aceptan y
  devuelven los campos nuevos.
- Migraciones `0033`/`0034`: upgrade, downgrade y `alembic check` sin drift.
- Frontend: `npx tsc --noEmit` y `npm run build` en verde; recorrido manual en navegador
  real de los tres rubros (landing → alta → configuración → página pública → reserva →
  panel).

## Revisar si

- Aparecen **salas o recursos** como necesidad real: el modelo `professional = agenda`
  deja de alcanzar y hay que decidir si el recurso es una entidad o una variante de
  profesional.
- Se suman **muchos rubros** o se quiere que un socio agregue uno sin deploy: el registro
  en código deja de ser suficiente y conviene una tabla de presets.
- Se pide **historia clínica, recetas, adjuntos o matrícula**: ya no es este ADR, es otro
  producto con otro régimen de datos.
- Se quiere **precio distinto por rubro** o un marketplace de negocios: cambia el modelo
  comercial, no el preset.
- Un rubro necesita **campos obligatorios** propios (no opcionales): el flag
  `mostrar_*` no alcanza y hay que versionar el schema de la reserva.
