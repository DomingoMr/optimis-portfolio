# Optimis — Backend de planificación de asistencia domiciliaria

[English](README.md) · **Español**

[![CI](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml?query=branch%3Amain)

Optimis organiza visitas semanales a partir de los turnos de los trabajadores,
las ventanas horarias de los usuarios y las restricciones de continuidad.
Calcula agendas y desplazamientos, identifica visitas pendientes, genera informes
PDF y conserva el historial de cada planificación.

**Python · FastAPI · PostgreSQL · SQLAlchemy · Alembic · OR-Tools · Docker**

[Demostración reproducible](docs/DEMOSTRACION.md) · [Arquitectura](docs/ARQUITECTURA.md) · [API y datos](docs/API_Y_DATOS.md) · [CI en GitHub Actions](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml)

El modo `optimizador` utiliza OR-Tools; el modo predeterminado, `coordinador`,
es un simulador determinista para comparar comportamientos con entradas controladas.
La selección se realiza mediante `modo_planificacion: "optimizador"` o `"coordinador"`.

## Documentación técnica detallada

El [índice de documentación](docs/README.es.md) permite consultar el funcionamiento
del sistema y seguir sus principales recorridos de ejecución. Incluye
arquitectura, API y datos, funcionamiento de los motores, operación, decisiones
técnicas y una [referencia técnica con casos prácticos y preguntas frecuentes](docs/REFERENCIA_TECNICA.md).

## Demostración reproducible

La [instalación desde cero](docs/DEMOSTRACION.md#1-preparación-desde-un-checkout-limpio)
prepara el entorno `.venv` y sus dependencias. Con Python 3.13 y Docker Compose
disponibles, ejecutar desde la raíz:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py
```

El comando inicia un PostgreSQL de prueba aislado, ejecuta la API y ambos motores
con datos sintéticos, y guarda un **informe HTML offline, cuatro PDF y los planes
leídos de la base de datos**. Después apaga la API y elimina los recursos que creó.
No lee `.env` ni utiliza geocodificadores externos. El HTML presenta los resultados
de esa ejecución; no es una interfaz de operación de la API.

La terminal indica dónde abrir `index.html`. La [guía de demostración](docs/DEMOSTRACION.md)
incluye instalación desde cero, alternativa con PostgreSQL local, un recorrido por
los resultados y referencias para comprobar cada etapa. El caso mínimo
comprueba el recorrido; no demuestra ahorros comerciales ni optimalidad global.

## Arranque rápido con Docker Compose

Desde la raíz, con Docker y Compose v2 disponibles:

```bash
python3 scripts/prepare_local_env.py
docker compose --project-name optimis-dev up --detach --wait db
docker compose --project-name optimis-dev --profile tools run --build --rm migrate
docker compose --project-name optimis-dev up --detach --no-build --wait api
curl http://127.0.0.1:8000/
```

El primer comando crea `.env` con secretos aleatorios y permisos `600`; no muestra
las credenciales ni reemplaza un archivo existente. Si ya hay configuración,
conservarla y contrastarla con [.env.example](.env.example). La contraseña PostgreSQL
debe conservarse entre arranques de su volumen: generar otra en el cliente no la
cambia dentro de una base ya inicializada.

La API se publica en loopback, puerto 8000, y PostgreSQL en 15432. La migración se
aplica como operación explícita antes de arrancar la API. El runtime de la API no
utiliza root y el contenedor tiene filesystem de solo lectura y `/tmp` temporal.

El servicio OSRM y su dataset geográfico se preparan por separado. Sin ellos se
puede gestionar la API, pero no calcular desplazamientos reales. El diagnóstico
sintético descrito abajo permite comprobar el flujo sin esos servicios externos.

Para detener este entorno sin borrar sus datos:

```bash
docker compose --project-name optimis-dev down
```

## Ejecución nativa y entorno de desarrollo

Objetivo de ejecución: **CPython 3.13**. Entorno local comprobado: macOS arm64 y
Python 3.13.2. La primera [ejecución de CI en Ubuntu 24.04/Python 3.13](https://github.com/DomingoMr/optimis-portfolio/actions/runs/50177288603)
superó sus cinco jobs, incluidos PostgreSQL y Docker Compose.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.2
.venv/bin/python -m pip install -r requirements-validation.txt
.venv/bin/python scripts/verify_dependency_snapshot.py
python3 scripts/prepare_local_env.py
```

`requirements.txt` aplica automáticamente [constraints-validated.txt](constraints-validated.txt)
para fijar también las dependencias transitivas. El entorno de validación añade
`pypdf`; la imagen instala solo las dependencias del runtime. Los pines son versiones,
no hashes de todos los artefactos distribuidos por PyPI. El snapshot actual exige
al menos Python 3.12 por sus dependencias; solo se declara Python 3.13 como objetivo
comprobado. No se afirma compatibilidad con Python 3.11.

Se puede usar PostgreSQL del servicio `db` de Compose o una instancia propia.
En ese último caso, adaptar `DATABASE_URL` y preparar el rol/base correspondientes.
La URL debe indicar `postgresql+psycopg2://`; el entrypoint de contenedores construye
la URL a partir de sus componentes, incluyendo contraseñas con caracteres reservados.

Sobre una **base vacía** de desarrollo:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini upgrade head
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini check
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m uvicorn app.server:app --host 127.0.0.1 --port 8000 --no-access-log
```

La revisión inicial es `0001_initial`. Las bases antiguas creadas con `create_all`
necesitan comparar su esquema y disponer de respaldo antes de decidir su adopción;
no se hace `stamp` automático. Mantener `OPTIMIS_AUTO_CREATE_SCHEMA=false`.

## Acceso a la API

`GET /` es salud pública. Las operaciones de datos requieren una credencial Bearer
que actúa como operador de **toda la instancia**, no como usuario de una organización.
No se debe incluir esa credencial en un frontend público.

Con el entorno de desarrollo instalado, se puede cargar la credencial local en la
terminal sin mostrarla y consultar la API:

```bash
read -r OPTIMIS_API_TOKEN < <(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values(".env")["OPTIMIS_API_TOKEN"])')
curl -H "Authorization: Bearer $OPTIMIS_API_TOKEN" http://127.0.0.1:8000/proyectos/
```

Los hosts y orígenes web se configuran explícitamente. La documentación HTTP está
desactivada por defecto; con `OPTIMIS_DOCS_ENABLED=true`, `/docs`, `/redoc` y
`/openapi.json` se habilitan y siguen requiriendo la cabecera de autenticación.
Un navegador que navegue sin ella recibe 401.

| Método | Ruta | Uso |
| --- | --- | --- |
| POST / GET | `/proyectos/` | Crear / listar proyectos |
| GET | `/proyectos/{id}` | Consultar proyecto |
| POST / GET | `/proyectos/{id}/trabajadores/` | Añadir / listar trabajadores |
| PUT / DELETE | `/proyectos/{id}/trabajadores/{tid}` | Actualizar / eliminar trabajador |
| POST | `/proyectos/{id}/trabajadores/bulk` | Carga masiva acotada |
| POST / GET | `/proyectos/{id}/usuarios/` | Añadir / listar usuarios con visitas |
| PUT / DELETE | `/proyectos/{id}/usuarios/{uid}` | Actualizar / eliminar usuario |
| POST | `/proyectos/{id}/usuarios/bulk` | Carga masiva acotada |
| POST | `/proyectos/{id}/optimizar` | Ejecutar el modo elegido y descargar PDF |
| GET | `/proyectos/{id}/planificaciones` | Consultar historial |

Los listados aceptan `limit` (50 por defecto, máximo 100) y `offset` (0 por defecto).
Las respuestas siguen siendo arrays; solicitar las páginas siguientes cuando proceda.

## Contrato de planificación

Ejemplo de parámetros para OR-Tools:

```json
{
  "balancear_carga_semanal": true,
  "tiempo_espera_max_minutos": 120,
  "tiempo_extra_semanal_max_minutos": 30,
  "continuidad_activa": true,
  "modo_ruta": "walking",
  "modo_planificacion": "optimizador"
}
```

Ambos motores conservan ventanas `hard`, trabajadores fijos, continuidad activada y
presupuesto semanal de horas extra, también durante el rescate. Los turnos de una
persona comparten agenda y presupuesto; el viaje entre turnos cuenta para la
factibilidad y las métricas. Las visitas imposibles permanecen identificadas.

La espera máxima se refiere al tiempo sin actividad entre visitas del mismo turno,
descontando el viaje. No limita la primera visita ni la pausa entre turnos. El balanceo
semanal pertenece a la asignación global de `optimizador` con continuidad activa.
El simulador sigue siendo una heurística propia, no una medición de coordinadores
humanos ni una garantía de optimalidad global.

`OSRM_BASE_URL` configura la raíz HTTP(S) del servidor nativo, por defecto
`http://127.0.0.1:5001`. `COMPOSE_OSRM_BASE_URL` configura la que recibe el contenedor;
su valor inicial es `http://host.docker.internal:5001`. En Linux, la configuración de
red del servicio externo debe permitir esa conexión; un OSRM enlazado exclusivamente
al loopback del host puede no ser alcanzable desde la red bridge. El perfil debe
estar preparado realmente para caminar o conducir: cambiar la URL no prepara un
dataset peatonal. El adaptador no sigue redirecciones.

## PDF y ejemplos

Las fuentes oficiales se incluyen en [app/assets/fonts](app/assets/fonts/PROVENANCE.md)
con licencia, procedencia fijada y hashes. No hay descargas de fuentes al ejecutar
el programa ni dependencia de las copias locales antiguas ignoradas.

[examples](examples/README.md) contiene formatos de CSV con personas y domicilios
inventados. Las direcciones no constituyen una demo de geocodificación real.
Para el CLI hay que indicar CSV autorizados y sede expresamente:

```bash
.venv/bin/python app/run_csv.py --trabajadores /ruta/de/prueba/trabajadores.csv --usuarios /ruta/de/prueba/usuarios.csv --sede "DIRECCION_DE_PRUEBA" --modo-planificacion optimizador
```

Este flujo normal consulta geocodificadores externos y OSRM. Para comprobar el
programa sin enviar domicilios fuera del equipo, utilizar el diagnóstico sintético.

## Pruebas y automatización

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/check_repository_security.py --scope all
```

Los diagnósticos de integración usan `PGHOST`, `PGPORT`, `PGUSER` y `PGPASSWORD` de
una instancia PostgreSQL de desarrollo en loopback. El rol necesita crear/borrar
bases de datos; cada script crea una base aleatoria propia y la elimina al terminar.
No se usan las bases existentes ni `.env` o CSV reales.

```bash
.venv/bin/python scripts/validate_migrations.py --log-dir .local-validation/migrations-run
.venv/bin/python scripts/validate_local.py --log-dir .local-validation/http-run
```

[CI](.github/workflows/ci.yml) define cinco jobs: unitarias, scanner del árbol y todo
el historial recuperado, auditoría de dependencias, integración PostgreSQL/Alembic/HTTP
y build/arranque Docker Compose con migración, PDF y acceso protegido. Usa acciones
fijadas a SHA, permisos de lectura y credenciales efímeras para los servicios.

La [guía de operación y validación](docs/OPERACION_Y_VALIDACION.md) detalla el
alcance de las pruebas locales, Linux y Docker.

## Seguridad y mantenimiento

[SECURITY.md](SECURITY.md) describe el acceso de operador, la gestión de datos y los
límites de despliegue. Las [decisiones técnicas](docs/DECISIONES_TECNICAS.md) relacionan
las elecciones del sistema con sus costes, alternativas y pruebas; la
[guía de operación](docs/OPERACION_Y_VALIDACION.md) recoge los procedimientos vigentes.

Este repositorio es una publicación independiente de Optimis. Su historial registra
la evolución de esta copia, no la cronología completa del desarrollo original.

## Derechos y avisos de terceros

El código propio se ofrece para evaluación técnica según [LICENSE](LICENSE).
Las dependencias y las fuentes DejaVu conservan sus licencias y avisos propios,
recogidos en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
