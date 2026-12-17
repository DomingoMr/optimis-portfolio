# Optimis — Backend API

API REST para la gestión y optimización de horarios de asistencia domiciliaria.

Estado de esta copia: corrección funcional y protecciones de seguridad sobre la
versión local más reciente. Véanse [Seguridad](SECURITY.md),
[bloque 3](docs/SEGURIDAD_BLOQUE_3.md), [bloque 2](docs/CORRECCION_FUNCIONAL_BLOQUE_2.md)
y el [diagnóstico inicial](docs/DIAGNOSTICO_BLOQUE_1.md).

## Stack tecnológico

- **Framework**: FastAPI + Uvicorn
- **Base de datos**: PostgreSQL (SQLAlchemy ORM)
- **Migraciones**: Alembic configurado; todavía sin revisiones de esquema versionadas
- **Planificadores**: OR-Tools (Google) y simulador de coordinador determinista

## Estructura del proyecto

```
optimis/
├── .env.example                 # Plantilla; copiar a .env para uso local
├── requirements.txt
├── alembic/                     # Migraciones de BD
│   └── versions/
└── app/
    ├── alembic.ini              # Configuración de Alembic
    ├── server.py                # Punto de entrada Uvicorn
    ├── api/                     # Capa HTTP (FastAPI routers)
    │   ├── app.py               # Instancia FastAPI + routers + CORS
    │   └── routers/
    │       ├── proyectos.py
    │       ├── trabajadores.py
    │       ├── usuarios.py
    │       └── optimizacion.py
    ├── db/                      # Capa de base de datos
    │   ├── base.py              # DeclarativeBase SQLAlchemy
    │   ├── session.py           # Engine + SessionLocal + get_db
    │   └── models/              # Modelos ORM
    │       ├── proyecto.py
    │       ├── trabajador.py
    │       ├── usuario.py
    │       └── planificacion.py
    ├── schemas/                 # Schemas Pydantic (request/response)
    │   ├── proyecto.py
    │   ├── trabajador.py
    │   ├── usuario.py
    │   └── optimizacion.py
    ├── services/                # Lógica de negocio y orquestación
    │   ├── proyecto_service.py
    │   ├── trabajador_service.py
    │   ├── usuario_service.py
    │   └── optimizacion_service.py  # Orquesta las fases y persiste los resultados
    ├── core/                    # Modelos, restricciones y motores de planificación
    │   ├── data_model.py
    │   ├── optimizer.py
    │   ├── coordinator_simulator.py
    │   ├── osrm_api.py
    │   └── weekly_assignment.py
    └── utils/                   # Importación, geocodificación y generación de PDF
        ├── data_loader.py
        ├── geocoder.py
        └── pdf_generator.py
```

## Requisitos previos

- Entorno comprobado: Python 3.13.2 y PostgreSQL 18.7. Otras versiones pendientes
  de validación; esto no modifica el mínimo previsto originalmente (Python 3.11).
- Un servicio OSRM local en el puerto 5001 para la ejecución normal del planificador.
  El perfil de rutas debe corresponder al modo solicitado; la URL no configura
  por sí misma un perfil peatonal o de conducción.
- Las fuentes `DejaVuSans.ttf` y `DejaVuSans-Bold.ttf` en `app/utils/` para generar PDF.
  Existen en la copia local original, pero están ignoradas en Git: un clon nuevo
  necesita incorporarlas antes de usar este flujo. Su distribución queda pendiente.

## Configuración inicial

### 1. Clonar e instalar dependencias

```bash
cd optimis
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip==26.2
python -m pip install -r requirements.txt
```

Para repetir el entorno observado, se incluye `constraints-validated.txt`. Es una
instantánea de macOS arm64/Python 3.13, no una garantía de compatibilidad universal:

```bash
python -m pip install -r requirements-validation.txt -c constraints-validated.txt
```

### 2. Configurar la base de datos

Copiar `.env.example` a `.env` y editarlo con los datos de una instancia de desarrollo:

```env
DATABASE_URL=postgresql+psycopg2://optimis:CAMBIAR_PASSWORD@127.0.0.1:5432/optimis
GOOGLE_MAPS_API_KEY=
```

También es obligatorio generar una credencial privada de operador. Por ejemplo,
para mantenerla solo en el entorno de la terminal actual:

```bash
read -r OPTIMIS_API_TOKEN < <(python -c 'import secrets; print(secrets.token_urlsafe(32))')
export OPTIMIS_API_TOKEN
```

Si se guarda en `.env`, proteger ese archivo con permisos `600` y mantenerlo fuera
de Git. La credencial permite acceder a todos los proyectos de esta instancia;
no debe incrustarse en un frontend público.

El driver `psycopg2` se indica expresamente porque es el declarado en las
dependencias. Con SQLAlchemy 2.1, `postgresql://` selecciona `psycopg` y puede fallar
con `ModuleNotFoundError` al no estar instalado. Si la contraseña contiene caracteres
reservados, deben codificarse para una URL.

Crear previamente la base de datos y el usuario configurados; por ejemplo, con
los permisos de administración apropiados:

```bash
createdb --owner=optimis optimis
```

### 3. Arrancar el servidor

```bash
# Desde el directorio raíz del proyecto
source .venv/bin/activate
PYTHONDONTWRITEBYTECODE=1 python -m uvicorn app.server:app --host 127.0.0.1 --port 8000 --no-access-log
```

El servidor estará disponible en `http://127.0.0.1:8000`. La creación automática
de tablas está desactivada. Hasta disponer de migraciones reales, solo para
inicializar una base local vacía se puede arrancar con `OPTIMIS_AUTO_CREATE_SCHEMA=true`;
la operación ocurre en el inicio de la aplicación, nunca al importar módulos.
La configuración de base de datos no tiene credenciales predeterminadas.

La salud (`GET /`) es pública. Las operaciones de datos requieren el token:

```bash
curl -H "Authorization: Bearer $OPTIMIS_API_TOKEN" http://127.0.0.1:8000/proyectos/
```

Para acceso fuera de loopback, terminar HTTPS en un proxy de confianza y configurar
`OPTIMIS_ALLOWED_HOSTS` y los orígenes web exactos en `OPTIMIS_CORS_ORIGINS`.

## Ejecución rápida con CSV

Para generar una planificación de prueba sin pasar por el front ni por la base de datos,
usa únicamente CSV sintéticos o cuyo uso tengas autorizado. Los ficheros históricos
se han retirado del árbol de trabajo y conservado en cuarentena local. `examples/`
contiene únicamente formatos sintéticos. Sus direcciones son ficticias: no son
una demo de geocodificación real. Los CSV y la sede deben indicarse expresamente:

```bash
python app/run_csv.py \
  --trabajadores /ruta/sintetica/trabajadores.csv \
  --usuarios /ruta/sintetica/usuarios.csv \
  --sede "DIRECCION_DE_PRUEBA"
```

Por defecto usa el modo `coordinador`, que simula una planificación manual no óptima,
y genera `app/planificacion_coordinador_YYYY-MM-DD.pdf`. Puedes compararlo con el
motor optimizado usando `--modo-planificacion optimizador`.

También puedes ajustar la salida y algunos parámetros:

```bash
python app/run_csv.py \
  --trabajadores /ruta/sintetica/trabajadores.csv \
  --usuarios /ruta/sintetica/usuarios.csv \
  --sede "DIRECCION_DE_PRUEBA" \
  --modo-planificacion optimizador \
  --salida .local-validation/planificacion_prueba.pdf \
  --modo-ruta walking --espera-max 120 --extra-max 30
```

Sustituir las rutas y la sede por valores de prueba propios. Este flujo normal usa
geocodificación externa y OSRM; para comprobar el programa sin enviar direcciones
fuera del equipo, utilizar `scripts/validate_local.py` según el informe del bloque 1.

Opciones útiles:

- `--trabajadores`: ruta alternativa a `trabajadores.csv`.
- `--usuarios`: ruta alternativa a `usuarios.csv`.
- `--modo-planificacion`: `coordinador` (manual no óptimo) u `optimizador` (OR-Tools).
- `--continuidad`: activa la continuidad semanal usuario-trabajador.
- `--sin-balanceo`: desactiva el balanceo semanal.

## Documentación de la API

La documentación HTTP está desactivada por defecto. Con `OPTIMIS_DOCS_ENABLED=true`,
`/docs`, `/redoc` y `/openapi.json` se habilitan y siguen requiriendo la credencial
en la cabecera. Un navegador que navegue a esas URL sin cabecera recibirá 401.
El esquema puede consultarse con un cliente autenticado:

```bash
curl -H "Authorization: Bearer $OPTIMIS_API_TOKEN" http://127.0.0.1:8000/openapi.json
```

## Endpoints principales

| Método | Ruta | Descripción |
|--------|------|-------------|
| `GET` | `/` | Health check |
| `POST` | `/proyectos/` | Crear proyecto |
| `GET` | `/proyectos/` | Listar proyectos |
| `GET` | `/proyectos/{id}` | Detalle de proyecto |
| `POST` | `/proyectos/{id}/trabajadores/bulk` | Carga masiva de trabajadores |
| `GET` | `/proyectos/{id}/trabajadores/` | Listar trabajadores |
| `POST` | `/proyectos/{id}/trabajadores/` | Añadir trabajador |
| `PUT` | `/proyectos/{id}/trabajadores/{tid}` | Modificar trabajador |
| `DELETE` | `/proyectos/{id}/trabajadores/{tid}` | Eliminar trabajador |
| `POST` | `/proyectos/{id}/usuarios/bulk` | Carga masiva de usuarios |
| `GET` | `/proyectos/{id}/usuarios/` | Listar usuarios |
| `POST` | `/proyectos/{id}/usuarios/` | Añadir usuario |
| `PUT` | `/proyectos/{id}/usuarios/{uid}` | Modificar usuario |
| `DELETE` | `/proyectos/{id}/usuarios/{uid}` | Eliminar usuario |
| `POST` | `/proyectos/{id}/optimizar` | **Lanzar optimización → PDF** |
| `GET` | `/proyectos/{id}/planificaciones` | Historial de planificaciones |

Los listados aceptan `limit` (50 por defecto, máximo 100) y `offset` (0 por defecto).
Las respuestas siguen siendo arrays; el cliente debe solicitar las páginas siguientes.

## Parámetros de optimización

El endpoint `POST /proyectos/{id}/optimizar` acepta:

```json
{
  "balancear_carga_semanal": true,
  "tiempo_espera_max_minutos": 120,
  "tiempo_extra_semanal_max_minutos": 30,
  "continuidad_activa": false,
  "modo_ruta": "walking",
  "modo_planificacion": "coordinador"
}
```

`modo_planificacion` acepta `coordinador` (simulación manual no óptima, valor por defecto
en esta rama) u `optimizador` (OR-Tools). Devuelve un fichero PDF con la planificación
semanal generada y almacena el resultado en la BD.

Los dos motores conservan las ventanas `hard`, los trabajadores fijos, la continuidad
activada y el presupuesto semanal de horas extra, también durante el rescate.
Los turnos de una persona comparten agenda y presupuesto; el desplazamiento entre
turnos cuenta para la factibilidad y las métricas. Una visita imposible queda pendiente.

La espera máxima se refiere al tiempo sin actividad entre visitas del mismo turno,
descontando el viaje. No limita la primera visita ni la pausa entre turnos.
El balanceo semanal se aplica a la asignación global de `optimizador` cuando
`continuidad_activa` es `true`; no convierte al coordinador en un optimizador.

## Migraciones (Alembic)

No hay revisiones en `alembic/versions`; `heads` no devuelve ninguna y `upgrade head`
no sustituye la creación de tablas actual. Para consultar la configuración desde
la raíz, o crear/aplicar futuras revisiones tras revisar el esquema:

```bash
# Generar migración automática
alembic -c app/alembic.ini heads
alembic -c app/alembic.ini revision --autogenerate -m "descripcion del cambio"

# Aplicar migraciones
alembic -c app/alembic.ini upgrade head
```

## Pruebas y diagnóstico aislado

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v
```

La batería incluye los casos originales y regresiones de restricciones, persistencia,
contratos de entrada, OSRM y PDF. Los cuatro defectos del diagnóstico inicial se
comprueban ahora como regresiones ordinarias, sin `expectedFailure`.

`scripts/validate_local.py` comprueba la API por HTTP con PostgreSQL real, los dos
planificadores y la generación de PDF usando direcciones sintéticas. Sus requisitos,
comandos, aislamiento y resultados están en el [informe del bloque 2](docs/CORRECCION_FUNCIONAL_BLOQUE_2.md).

## Principios de diseño

1. **Restricciones comprobables**: Las reglas de `app/core/` tienen regresiones con datos sintéticos y comparten contrato entre motores.
2. **Capas bien separadas**: API → Service → DB. Cada capa tiene una responsabilidad única.
3. **UUID como PK**: Evita colisiones en entornos multi-tenant futuros.
4. **JSON para datos flexibles**: Los modelos actuales utilizan `JSON`, no `JSONB`.
5. **Trabajos acotados**: Dos ejecuciones por proceso, sin cola de espera; una tercera
   recibe 429. Cada hilo crea y cierra su sesión. Cancelar HTTP no detiene un cálculo
   ni libera su plaza prematuramente. No equivale a una cola persistente multiproceso.

## Revisión de seguridad

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/check_repository_security.py --scope worktree
PYTHONDONTWRITEBYTECODE=1 python scripts/check_repository_security.py --scope history
```

Esta copia utiliza una historia nueva e independiente, con un único commit raíz
en `main`. El árbol y todo su historial pasan los patrones revisados. Los commits,
refs y datos antiguos se conservan únicamente en un respaldo local privado e ignorado.
Véase [Preparación de la historia limpia](docs/HISTORIA_LIMPIA.md).

GitHub conserva su estado anterior hasta el paso de publicación. Esta preparación
local no elimina copias o ramas que ya existan en el remoto.
