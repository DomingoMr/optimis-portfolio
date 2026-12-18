# Operación y validación de Optimis

[Índice de documentación](README.md) · [Referencia técnica](REFERENCIA_TECNICA.md)

Guía de arranque, diagnóstico y funcionamiento del backend; referencia: `main` en `b2e9196`.
Ejecutar los comandos desde la raíz. Se describen controles y pruebas existentes;
no se certifica producción, disponibilidad continua ni aislamiento multiusuario.

Para el recorrido del producto, comenzar por el [README](../README.md).
El modelo de confianza está en [SECURITY.md](../SECURITY.md); la presentación con
datos sintéticos y su guion están en [DEMOSTRACION.md](DEMOSTRACION.md).

## 1. Elegir el recorrido adecuado

| Recorrido | PostgreSQL | API y motores | Servicios geográficos |
| --- | --- | --- | --- |
| Compose de desarrollo | Servicio `db`, con volumen persistente | Imagen de la API | Se preparan aparte |
| Ejecución nativa | Instancia propia o `db` de Compose | Entorno virtual local | Se preparan aparte |
| `run_demo.py` | Por defecto, Compose temporal propio | Procesos Python locales | Proveedores sintéticos locales |
| Demo con `--existing-db` | Servidor de desarrollo en loopback | Procesos Python locales | Proveedores sintéticos locales |

La demo crea y retira una base aleatoria propia; no usa como destino la de negocio.
Su HTML presenta una ejecución, no una interfaz para operar la API.

## 2. Instalar el entorno Python

El objetivo comprobado es **CPython 3.13**. El entorno local de referencia es macOS
arm64/Python 3.13.2; la CI utiliza Ubuntu 24.04/Python 3.13. No se afirma soporte
de Python 3.11: el snapshot actual exige al menos 3.12 por sus dependencias.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.2
.venv/bin/python -m pip install -r requirements-validation.txt
.venv/bin/python -m pip check
.venv/bin/python scripts/verify_dependency_snapshot.py
```

[requirements.txt](../requirements.txt) incluye `-c constraints-validated.txt`;
por tanto, también fija transitivas al instalar el runtime normalmente.
[requirements-validation.txt](../requirements-validation.txt) añade `pypdf` para
comprobar los PDF. El snapshot de validación contiene **44 paquetes**; la imagen
instala el runtime y no necesita esa herramienta adicional de lectura de PDF.

[verify_dependency_snapshot.py](../scripts/verify_dependency_snapshot.py), función
`main()`, comprueba presencia y versión de esos 44 paquetes, normaliza sus nombres
y rechaza extras no revisados. Permite `pip`, `setuptools` y `wheel` como bootstrap.
Ejecutarlo en un entorno dedicado evita confundir paquetes de otros proyectos.

Los pines fijan versiones, no hashes de todas las wheels. Se comprobaron wheels
CPython 3.13/Linux x86_64 compatibles con glibc 2.36 y su cierre transitivo; las
pruebas de CI añaden ejecución real, sin convertir el snapshot en un lock universal.

## 3. Crear y conservar configuración privada

```bash
.venv/bin/python scripts/prepare_local_env.py
```

`prepare_local_env()` crea `.env` con contraseña PostgreSQL y token de operador
aleatorios independientes. Usa creación exclusiva, permisos `600` y protección
frente a enlaces simbólicos; no imprime secretos ni reemplaza un archivo existente.
Véase [test_local_env.py](../tests/test_local_env.py), `LocalEnvironmentTests`.

El archivo generado enlaza la ejecución nativa al PostgreSQL de Compose en 15432.
Si ya existe configuración, conservarla y revisar [.env.example](../.env.example)
en un editor local. No pegar su contenido en issues, chats, capturas o logs.
Regenerar una contraseña en el cliente no la cambia en una base inicializada.
[config.py](../app/config.py), `load_environment()`, busca solo la `.env` de la
raíz. Las variables ya presentes en el proceso tienen prioridad. Los diagnósticos
establecen `PYTHON_DOTENV_DISABLED=1` para no cargar configuración privada ambiental.

### Variables que consume la API

| Variable | Predeterminado | Semántica |
| --- | --- | --- |
| `DATABASE_URL` | Ninguno; obligatoria | URL explícita. Usar el driver declarado, `postgresql+psycopg2://` |
| `OPTIMIS_API_TOKEN` | Ninguno; obligatorio | Credencial aleatoria URL-safe, entre 43 y 128 caracteres |
| `OPTIMIS_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Hosts separados por comas, sin comodines ni puertos |
| `OPTIMIS_CORS_ORIGINS` | Vacío | Orígenes web explícitos; vacío no habilita orígenes para un frontend |
| `OPTIMIS_DOCS_ENABLED` | `false` | Habilita `/docs`, `/redoc` y `/openapi.json`; siguen autenticados |
| `OPTIMIS_AUTO_CREATE_SCHEMA` | `false` | Opción local de desarrollo; no sustituye migraciones |
| `OPTIMIS_MAX_BODY_BYTES` | `1048576` | Máximo de cuerpo HTTP; acepta entre 1 y 16777216 bytes |
| `GOOGLE_MAPS_API_KEY` | Sin clave | Respaldo opcional del geocodificador normal |
| `OSRM_BASE_URL` | `http://127.0.0.1:5001` | Raíz HTTP(S), sin perfil, rutas, credenciales, query o fragmento |

Las opciones booleanas aceptan `true`/`false` o `1`/`0`. `Settings` valida formatos;
rechazar valores repetidos de ejemplo no demuestra por sí solo entropía aleatoria.
El plazo de recepción de cuerpo es el atributo `body_timeout_seconds` de `Settings`,
15 segundos por defecto; no hay una variable de entorno implementada para cambiarlo.

### Variables de Compose y de los validadores

| Variable | Predeterminado | Semántica |
| --- | --- | --- |
| `POSTGRES_USER`, `POSTGRES_DB` | `optimis`, `optimis` | Rol/base de desarrollo en Compose |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `db`, `5432` | Defaults del entrypoint; Compose los fija para la comunicación interna |
| `POSTGRES_PASSWORD` | Ninguna | Obligatoria para inicializar `db` y construir la URL de la API |
| `COMPOSE_DB_PORT` | `15432` | Puerto de PostgreSQL publicado solo en loopback |
| `COMPOSE_API_PORT` | `8000` | Puerto de la API publicado solo en loopback |
| `COMPOSE_OSRM_BASE_URL` | `http://host.docker.internal:5001` | Raíz de OSRM vista desde la API en contenedor |
| `PGHOST`, `PGPORT` | `127.0.0.1`, `5432` | Servidor de desarrollo para validadores; solo loopback |
| `PGUSER`, `PGPASSWORD` | Sin valores | Credenciales explícitas del servidor de validación |

El [entrypoint](../scripts/container_entrypoint.py), `container_environment()`,
construye la URL con `URL.create` a partir de `POSTGRES_*` y codifica caracteres
reservados. Conserva una `DATABASE_URL` explícita si se proporciona.
La contraseña no se introduce como argumento del comando de arranque.

## 4. Arrancar con Docker Compose

Requiere Docker y Compose v2. Usar el mismo nombre de proyecto en todo el recorrido:

```bash
docker compose --project-name optimis-dev up --detach --wait db
docker compose --project-name optimis-dev --profile tools run --build --rm migrate
docker compose --project-name optimis-dev up --detach --no-build --wait api
curl http://127.0.0.1:8000/
```

[compose.yaml](../compose.yaml) separa `db`, `migrate` y `api`: primero disponibilidad
del servidor, después esquema y finalmente aplicación.

El [Dockerfile](../Dockerfile) usa Python 3.13 slim Bookworm, libstdc++6 y wheels
fijadas; no instala compiladores. La API y la migración ejecutan UID/GID 10001,
con filesystem de solo lectura, `/tmp` temporal, capacidades eliminadas y sin
elevación de privilegios. PostgreSQL utiliza su usuario `postgres` en Compose.

[.dockerignore](../.dockerignore) limita el contexto al código, migraciones,
manifiestos y fuentes necesarios. No copia `.env`, Git, entornos locales,
cuarentenas, CSV ni informes. El volumen `postgres_data` conserva la base al parar.

```bash
docker compose --project-name optimis-dev down
```

Esta parada conserva el volumen. No añadir `--volumes` para reiniciar un entorno
de desarrollo con datos que se desean mantener. Las etiquetas de imagen pueden
recibir actualizaciones: el entorno no se presenta como idéntico por digest.

## 5. Arranque nativo y esquema versionado

Preparar PostgreSQL: puede ser `db` del apartado anterior o una instancia propia.
En una instancia propia, crear de forma controlada el rol y la base y adaptar
`DATABASE_URL`; no hay usuario ni contraseña implícitos en la configuración.

Sobre una **base vacía** de desarrollo, con la configuración privada preparada:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini upgrade head
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini current
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini check
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m uvicorn app.server:app --host 127.0.0.1 --port 8000 --no-access-log
```

La revisión [0001_initial_schema.py](../alembic/versions/0001_initial_schema.py)
tiene identificador `0001_initial`. Crea cinco tablas de aplicación y sus relaciones;
Alembic mantiene además `alembic_version`. No ejecuta un `stamp` implícito.
Mantener `OPTIMIS_AUTO_CREATE_SCHEMA=false` en el recorrido normal.

Una base antigua creada con `create_all` requiere respaldo y comparación de
columnas, tipos, índices, claves foráneas y defaults antes de decidir su adopción.
No resolver un error de «tabla existente» con `stamp head`, borrado de tablas o
`downgrade base` a ciegas: marcar una revisión no ejecuta ni corrige su DDL.
El downgrade retira las tablas propias y sus datos; su prueba usa bases efímeras.

[alembic/env.py](../alembic/env.py) admite conexión inyectada y URL explícita sin
interpolarla por ConfigParser. [db/session.py](../app/db/session.py) configura `pool_pre_ping`, oculta
parámetros SQL y proporciona sesiones síncronas; no es un sistema de reintentos
automáticos de las operaciones de negocio.

## 6. Geocodificación y rutas: operación normal frente a demo

[Geocodificador](../app/utils/geocoder.py) consulta Nominatim y, si hay clave,
usa Google Maps como respaldo. En el recorrido normal las direcciones salen del
equipo: trabajar únicamente con datos cuyo envío a esos servicios esté autorizado.
El limitador de Nominatim introduce pausa y reintentos; no constituye un plazo
global de ejecución de una planificación.

[MotorOSRM](../app/core/osrm_api.py) utiliza segundos y coordenadas `(longitud,
latitud)`. Valida respuesta `Ok`, matriz cuadrada y duraciones finitas no negativas,
sin nulos; no inventa tiempos cero para trayectos imposibles ni sigue redirecciones.
El timeout de la petición de rutas es 20 segundos por defecto.

`walking` selecciona el perfil `foot` y `driving` el perfil `driving`. La URL no
prepara el dataset geográfico ni convierte un servidor de conducción en peatonal.
Compose no incluye OSRM. Dentro de un contenedor, `127.0.0.1` es ese contenedor;
`host.docker.internal`/host-gateway tampoco hace accesible automáticamente un
servidor ligado solo al loopback del host Linux. Comprobar la red y el perfil real.

Para comprobar el recorrido sin servicios geográficos externos:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py
```

[run_demo.py](../scripts/run_demo.py), `rehearse()`, levanta por defecto solo un
PostgreSQL Compose propio, en un puerto libre; la API y los motores son nativos.
`diagnose()` aplica Alembic y ejecuta 35 comprobaciones con direcciones ficticias y
una matriz local de 120 segundos entre puntos distintos. No lee `.env` ni CSV
históricos. Crea y retira sus procesos, bases y proyecto Compose con nombre único.

Con un servidor de desarrollo existente se puede usar `--existing-db`; requiere
`PG*` explícitas y permiso de crear bases. No acepta un host remoto. La
[guía de demostración](DEMOSTRACION.md) contiene el procedimiento y sus salidas.

## 7. Acceso HTTP, límites y privacidad

El token de **operador global** accede a todos los proyectos, sin cuentas ni roles.
Un filtro por `proyecto_id` no es aislamiento entre clientes. No distribuir esta
credencial en un frontend público.

[auth.py](../app/security/auth.py), `authorized()`, exige una sola cabecera
Authorization con esquema Bearer y compara el valor con `hmac.compare_digest`.
No acepta token en query ni cookies. `GET /` es salud pública y no prueba la BD.
Las rutas de documentación están apagadas por defecto y, al habilitarlas,
también requieren token. Un navegador sin él no abre Swagger automáticamente.

El orden ASGI es TrustedHost → CORS → SecurityMiddleware → aplicación. Un
preflight CORS permitido puede responder sin token; no concede acceso a datos.
Los orígenes y hosts se permiten explícitamente; CORS no usa cookies.

[SecurityMiddleware](../app/security/middleware.py) autentica antes de leer el
cuerpo. Para POST/PUT/PATCH exige JSON, rechaza compresión y cuenta los bytes
reales de todos los fragmentos. Aplica un plazo total de recepción de 15 segundos;
no es un timeout del solver. Rechaza Content-Length inválido o duplicado.

| Control de tamaño | Cota actual |
| --- | --- |
| Trabajadores / usuarios / visitas por proyecto | 50 / 500 / 2000 |
| Visitas de un usuario / referencias a trabajadores | 50 / 50 |
| Elementos de una carga masiva | 100 |
| Página de listados | 50 por defecto; máximo 100, con offset no negativo |
| Espera entre visitas y presupuesto extra solicitado | 0–1440 minutos |

Estas cotas están en [limits.py](../app/security/limits.py) y se comprueban antes
de escribir o construir el modelo. No son cuotas transaccionales entre procesos
concurrentes. El 429 del planificador tampoco es un limitador general por IP.

Las respuestas que atraviesan el middleware añaden `no-store`, `nosniff`,
protección frente a framing y política de referrer. Los errores internos registran
el tipo, sin el mensaje del proveedor ni su traceback; la validación HTTP evita
devolver los datos de entrada. El filtro geográfico restringe logs de geopy y
urllib3 durante sus consultas, sin silenciar sus usos ajenos al adaptador.
No activar debug SQL ni access logs con queries o cabeceras sensibles; el proxy y
los recolectores necesitan su propia configuración. Véase [SECURITY.md](../SECURITY.md).

## 8. Dos plazas de cálculo, sesiones y cancelación

[PlanningJobRunner](../app/security/planning_jobs.py) nace en el lifespan de
`create_app()`. Sus dos plazas son **por proceso**; añadir workers Uvicorn o réplicas
multiplica la capacidad admitida y no crea un límite distribuido.

`run_planning_job()` comprueba capacidad y envía el trabajo bajo el mismo lock.
Si está lleno responde 429 con `Retry-After: 1`, antes de abrir una sesión del
planificador. Durante el cierre responde 503 con Retry-After. No acumula solicitudes
esperando plaza; el cliente debe decidir cuándo reintentar.

`_execute_job()` crea, utiliza y cierra su sesión en el hilo de trabajo. No recibe
la sesión de la petición HTTP, que podría cerrarse mientras el cálculo continúa.
La plaza se libera cuando termina el Future real, también ante una excepción.

Si se cancela la tarea que espera el resultado HTTP, `asyncio.shield` mantiene el
trabajo: cancelar la espera no cancela un hilo ni permite reutilizar su plaza.
El cálculo puede terminar y persistir después de que el cliente deje de esperarlo.
No reintentar inmediatamente una planificación larga suponiendo que se abortó.
`shutdown()` cierra admisiones y espera hilos/sesiones sin bloquear el event loop.
No proporciona cancelación forzada, plazo global del cálculo, cola persistente,
identificador de trabajo recuperable ni reanudación tras caída del proceso.
Un apagado forzado puede interrumpirlo; la gracia de Compose no garantiza cubrir
cualquier duración posible. Para consultar estas decisiones, revisar
[test_planning_admission.py](../tests/test_planning_admission.py), especialmente
los casos de cancelación HTTP, fallo del worker y cancelación del shutdown.

## 9. Qué valida cada herramienta

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```

La referencia contiene **185 pruebas** de restricciones, regresiones, HTTP, cuotas,
privacidad, migraciones, concurrencia, PDF y demo. Muchas usan SQLite, ASGI sin
sockets o colaboradores sintéticos; su número no mide cobertura de líneas,
capacidad ni ausencia de fallos.

Para validar PostgreSQL con credenciales de un servidor de desarrollo en loopback,
establecer `PGHOST`, `PGPORT`, `PGUSER` y `PGPASSWORD` sin escribir el secreto en
comandos compartidos. El rol necesita crear y retirar bases propias. Después:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/validate_migrations.py --log-dir .local-validation/migrations-nueva
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/validate_local.py --log-dir .local-validation/http-nueva
```

Usar carpetas nuevas o vacías; el diagnóstico HTTP requiere libres los puertos
18083 y 5001. No detener un servicio ajeno para liberarlos sin identificarlo.
La API del diagnóstico es un proceso hijo y las rutas se simulan en el puerto 5001.

| Evidencia | Qué acredita | Qué no acredita |
| --- | --- | --- |
| 10 checks de migraciones | Upgrade, tipos/índices/FK/defaults, check, downgrade y segundo upgrade en PG efímero; preservación de una tabla ajena | Adopción automática de una base antigua o restauración de sus datos |
| 35 checks HTTP | API real, autenticación, CRUD, ambos motores, PDF, historial, resultados parciales y limpieza | Distancias geográficas reales, óptimo global o carga de producción |
| Demo HTML/JSON | Captura de entradas y planes persistidos, cuatro PDF y procedencia de la ejecución | Interfaz multiusuario o ahorro económico frente a una empresa |

Revisar tanto `status: passed` como `cleanup: true` en el resumen. No confundir un
PDF existente o un health 200 con una validación terminada. Los fallos dejan
evidencias locales y no deben producir una portada verde de demostración.

## 10. CI: cinco jobs con responsabilidades distintas

El [workflow](../.github/workflows/ci.yml) se activa con push, pull request o
ejecución manual. Usa Ubuntu 24.04/Python 3.13, permisos `contents: read`, acciones
oficiales fijadas a SHA y checkout sin credenciales persistidas.

| Job | Recorrido actual |
| --- | --- |
| `unit` | Instala dependencias, ejecuta pip check, verifica snapshot y pasa unittest |
| `repository-security` | Recupera historia con fetch-depth 0 y escanea árbol/historial |
| `dependency-audit` | Revisa pines y pip bootstrap contra vulnerabilidades conocidas |
| `integration` | PG 18.7 para las 10 comprobaciones de migración; luego `run_demo.py` con otro PostgreSQL Compose propio |
| `container` | Build, UID 10001, Compose aislado, migración, PDF dentro de la imagen, salud, 401 y creación/consulta sintéticas |

La validación de integración ejecuta API y motores nativamente; el job `container`
comprueba el empaquetado. No confundir ambas pruebas ni presentar el smoke del
contenedor como una prueba completa de todos los endpoints.
No hay secretos de producción ni artifacts publicados. El job `container` genera
credenciales efímeras y las enmascara en GitHub. La demo genera las suyas en memoria
y no las imprime; su orquestador no registra máscaras de GitHub. Las limpiezas
actúan solo sobre los recursos propios de cada recorrido.

## 11. Scanner, dependencias y alcance del historial

```bash
.venv/bin/python scripts/check_repository_security.py --scope worktree
.venv/bin/python scripts/check_repository_security.py --scope history
```

El scanner emite ruta, regla, commit y línea, nunca el valor. Códigos: 0 sin
hallazgos del alcance elegido, 1 con hallazgos, 2 si el análisis falla. `history`
recorre commits accesibles desde refs locales; no audita copias externas, cachés,
reflogs ni commits no recuperados de un servidor. Worktree limpio no implica
historial limpio. Los CSV sintéticos permitidos requieren ruta y hash revisados.

La auditoría se instala aparte mediante [requirements-security.txt](../requirements-security.txt).
En CI, pip-audit 2.10.1 revisa los 44 pines y pip 26.2: 45 paquetes. Un resultado
sin avisos significa «sin vulnerabilidades conocidas en ese catálogo y momento»;
no es un pentest ni una auditoría de las bibliotecas del sistema operativo.
Al actualizar, resolver en un entorno nuevo, revisar pines/cierre transitivo y
repetir pruebas y auditoría; no silenciar una discrepancia del snapshot.

## 12. Recuperación ante incidencias comunes

| Síntoma | Acción segura |
| --- | --- |
| Falta token o URL al arrancar | Revisar configuración local y nombres de variables; no imprimir el entorno completo |
| 401 | Comprobar una sola cabecera Bearer desde un cliente de confianza; nunca poner el token en la URL |
| 400 por Host / fallo CORS | Revisar host y origen exactos; no abrir comodines para ocultar el problema |
| 408 / 413 / 415 | Revisar plazo y tamaño real, JSON y compresión; fraccionar bulk antes de elevar límites |
| 422 | Revisar el contrato y estado combinado del recurso; no repetir la misma entrada sin corregirla |
| 429 / 503 | Respetar Retry-After y comprobar trabajos/cierre; no crear un bucle agresivo de reintentos |
| Error de BD tras regenerar `.env` | Conservar el volumen; comprobar si se cambió solo la contraseña del cliente y restaurar/rotar de forma coordinada |
| Tabla existente / revisión desconocida | Parar el cambio, respaldar y comparar esquema; no hacer stamp, downgrade o borrado a ciegas |
| Sin coordenadas o rutas | Confirmar proveedor/perfil/red y distinguir visita pendiente de fallo de infraestructura; reproducir primero con la demo |
| Demo sin portada o limpieza fallida | Revisar `failure.json`, `environment.json`, `rehearsal.log` y `validation/summary.json`; usar un destino nuevo al repetir |

Si falló la retirada de un proyecto temporal, su nombre queda en `environment.json`.
Contrastar ese nombre y las etiquetas `com.docker.compose.project` de contenedores,
red y volumen antes de retirar recursos concretos. No usar `docker system prune`,
`docker volume prune`, borrados masivos de bases ni `down --volumes` sobre otro
proyecto. No reiniciar un entorno con datos descartando su volumen como diagnóstico.

Para rotar el token, generar una nueva credencial privadamente y actualizar solo
ese secreto. En nativo, volver a iniciar el proceso. En Compose, un `restart` no
recarga la configuración del contenedor: recrear únicamente la API, sin tocar DB:

```bash
docker compose --project-name optimis-dev up --detach --no-deps --force-recreate --no-build api
```

No regenerar toda `.env` sobre una base persistente.
Ante un error interno, conservar la reproducción sintética y el tipo de error;
no añadir tokens, domicilios o respuestas de proveedores a un issue público.

## 13. Archivos de referencia y recorridos de código

[app/assets/fonts/](../app/assets/fonts/PROVENANCE.md) incluye DejaVu Sans Book y
Bold 2.35, procedencia fijada, SHA256SUMS y LICENSE_DEJAVU. El generador resuelve las
rutas desde `__file__` y no descarga fuentes al ejecutar. Conservar los avisos de
licencia al distribuirlas; una actualización exige revisar procedencia y hashes.

`.local-validation/` puede contener demos sintéticas **y** respaldos privados del
proyecto original/cuarentenas. Estar ignorado no equivale a ser publicable: no subir
la carpeta completa. Compartir solo una ejecución revisada de la demo. Los datos
retirados y el respaldo del historial anterior permanecen fuera del repositorio
publicado; véase [HISTORIA_LIMPIA.md](HISTORIA_LIMPIA.md).

| Pregunta técnica | Función y pruebas de referencia |
| --- | --- |
| ¿Por qué no se comparte sesión con la petición? | `PlanningJobRunner._execute_job()` y [test_planning_admission.py](../tests/test_planning_admission.py) |
| ¿Cómo se evita leer un cuerpo no autorizado? | `SecurityMiddleware.__call__()` y [test_api_security.py](../tests/test_api_security.py) |
| ¿Cómo se protegen logs y errores? | Filtro de `Geocodificador` y [test_sensitive_logging.py](../tests/test_sensitive_logging.py) |
| ¿Cómo se valida una actualización sin modificar antes la entidad? | Servicios de usuario/trabajador y [test_input_contracts.py](../tests/test_input_contracts.py) |
| ¿Qué significa migración comprobada? | `validate_schema()` y [test_migrations.py](../tests/test_migrations.py) |
| ¿Cómo se demuestra limpieza y evidencia fiel? | `database_environment()`/`render_report()` y [test_demo_runner.py](../tests/test_demo_runner.py), [test_demo_report.py](../tests/test_demo_report.py) |
| ¿Por qué los límites no son una cuota distribuida? | [limits.py](../app/security/limits.py) y [test_resource_limits.py](../tests/test_resource_limits.py) |
