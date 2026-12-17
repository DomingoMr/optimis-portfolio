# Demostración de Optimis

[Documentación completa](README.md) · [Guía de estudio](GUIA_DE_ESTUDIO.md)

Esta demo ejecuta el backend con datos inventados y conserva un informe de lo que
ha ocurrido. Sirve para enseñar el proyecto en una entrevista y para repasar sus
decisiones técnicas. La presentación propuesta dura entre cinco y ocho minutos;
la instalación y la ejecución se preparan antes de compartir pantalla.

El resultado es un **informe HTML estático que puede abrirse sin conexión**, con
enlaces a PDF y JSON de la ejecución. No es una interfaz de producto ni mantiene
una API disponible para navegar: al finalizar se apaga FastAPI y se elimina la
base de datos temporal creada por la demo.

## 1. Preparación desde un checkout limpio

El repositorio es privado; el clon requiere acceso de lectura. Desde un checkout
que contenga este bloque:

```bash
git clone https://github.com/DomingoMr/optimis-portfolio.git
cd optimis-portfolio
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.2
.venv/bin/python -m pip install -r requirements-validation.txt
.venv/bin/python -m pip check
.venv/bin/python scripts/verify_dependency_snapshot.py
```

Se necesita CPython 3.13 y, para el modo predeterminado, Docker con Compose v2 y
su daemon accesible. No hay que crear una `.env`, iniciar la API de Compose ni
preparar Google Maps, Nominatim o un servidor OSRM real.

El modo predeterminado inicia **solo PostgreSQL en Docker**. FastAPI, el
planificador y el generador de PDF se ejecutan de forma nativa con el Python del
entorno virtual. El contenedor de la API no participa en este recorrido.

## 2. Ejecutar y abrir el informe

Para obtener una carpeta con nombre automático y único:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py
```

La salida se guarda bajo `.local-validation/demo-UUID/`; la terminal indica la
ruta concreta. Si se prefiere una ruta conocida para preparar la presentación:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py --output-dir .local-validation/demo-entrevista-01
open .local-validation/demo-entrevista-01/index.html
```

El segundo comando abre el informe en el navegador de macOS. Para repetir el
ejemplo hay que elegir otra carpeta, por ejemplo `demo-entrevista-02`: el script
rechaza una salida existente, las rutas fuera de `.local-validation/` y los enlaces
simbólicos. No sobrescribe ni elimina una demostración anterior.

Los puertos locales `18083` (API) y `5001` (servidor de rutas sintético) deben estar
libres. Si alguno está ocupado, el recorrido aborta: no detiene ni sustituye el
servicio que ya estuviera escuchando.

La ejecución utiliza un proyecto Compose propio, `optimis-demo-UUID`, un puerto
libre publicado exclusivamente en loopback y credenciales efímeras. No lee `.env`
ni utiliza el volumen de desarrollo habitual. Al terminar debe retirar su base de
datos, los procesos que inició y los recursos de su propio proyecto Compose,
incluido el volumen de prueba.

El informe debe revisarse junto con `summary.json` y `report.json`. Si la ejecución
informa de un fallo o de limpieza incompleta, conservar esos archivos para el
diagnóstico y no presentar el intento como una ejecución correcta. No hace falta
borrar otros proyectos Docker ni bases ajenas para repetir la demo.

En el modo Compose, `environment.json` conserva el nombre del proyecto temporal y
el resultado de su limpieza, sin credenciales. Un cierre forzado del proceso o la
desconexión del daemon puede impedir esa limpieza. Para retirar **solo el proyecto
registrado en ese archivo**, desde la raíz del repositorio:

```bash
POSTGRES_PASSWORD=unused_cleanup_value OPTIMIS_API_TOKEN=unused_cleanup_value docker compose --env-file /dev/null --project-name NOMBRE_DEL_PROYECTO_REGISTRADO -f compose.yaml down --volumes --remove-orphans
```

Los valores ficticios permiten evaluar el archivo Compose para `down`; no son las
credenciales originales, no abren una sesión PostgreSQL y no cambian su contraseña.

### Alternativa: PostgreSQL local ya disponible

Si Docker no está disponible, `--existing-db` utiliza una instancia PostgreSQL de
desarrollo en loopback. El nombre del flag se refiere al **servidor existente**:
no selecciona una base de datos de negocio. El script crea otra base aleatoria y
solo elimina la que ha creado.

El rol necesita permiso para crear bases. Sus credenciales se suministran por
entorno, sin escribirlas en la documentación ni mostrarlas en pantalla:

```bash
export PGHOST=127.0.0.1
export PGPORT=5432
# Introducir el nombre del rol de desarrollo y después su contraseña.
read -r PGUSER
read -rs PGPASSWORD
export PGUSER PGPASSWORD
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py --existing-db --output-dir .local-validation/demo-postgres-01
unset PGPASSWORD
open .local-validation/demo-postgres-01/index.html
```

Adaptar `PGPORT` al servicio propio. Tampoco en este modo se consulta `.env` ni se
acepta una base de datos existente como destino de la planificación.

## 3. Qué se ejecuta y qué se conserva

La demo reutiliza [validate_local.py](../scripts/validate_local.py) con
`--demo-evidence`: el diagnóstico realiza 35 comprobaciones sobre HTTP, PostgreSQL,
los dos motores y la generación de PDF. El esquema se crea mediante Alembic antes
de arrancar FastAPI, con `OPTIMIS_AUTO_CREATE_SCHEMA=false`.

El caso base contiene un trabajador y dos visitas de 30 minutos. Se ejecutan el
coordinador y OR-Tools con las mismas entradas. Se conservan los planes leídos
realmente de PostgreSQL **antes de las actualizaciones y borrados posteriores**
del diagnóstico. No se reconstruyen resultados para rellenar la presentación.

| Archivo | Uso durante la presentación |
| --- | --- |
| `index.html` | Informe de la ejecución y acceso a los resultados sin conexión. |
| `coordinador.pdf` | Agenda e informe producidos por la heurística del coordinador. |
| `optimizador.pdf` | Agenda e informe producidos por OR-Tools. |
| `parcial.pdf` | Caso con una visita atendible y otra dirección sin coordenadas. |
| `no_asignable.pdf` | Caso con trabajador fijo inexistente; la visita permanece pendiente. |
| `demo-evidence.json` | Entradas y planes capturados durante el recorrido; permite contrastar los PDF con los resultados persistidos. |
| `summary.json` | Resultado de las comprobaciones del diagnóstico y de su limpieza. |
| `report.json` | Resumen de la orquestación de la demo y de los recursos temporales utilizados. |

Los logs de diagnóstico quedan en `validation/` y `rehearsal.log`; el modo Compose
añade `database.log` y `environment.json`. Los enlaces del HTML apuntan únicamente
a los artefactos de la propia carpeta.

Los nombres y domicilios son etiquetas sintéticas. La API, PostgreSQL, Alembic,
OR-Tools y la generación de PDF son reales; la geocodificación y las rutas se
sustituyen por proveedores locales controlados. No se envían domicilios a terceros.

Antes de la entrevista, abrir el HTML y los PDF y localizar los planes dentro del
JSON. Conservar esa carpeta como respaldo si no se puede repetir la ejecución en
directo. Si se comparte material, revisar y copiar únicamente la carpeta de esa
demo: `.local-validation/` también puede contener respaldos privados del proyecto.

## 4. Guion de cinco a ocho minutos

Una introducción posible: «Optimis planifica visitas de asistencia domiciliaria
considerando disponibilidad, duración, continuidad y desplazamientos. Mi trabajo
combina modelado de restricciones, desarrollo de API y preparación de un entorno
comprobable. Voy a enseñar una ejecución sintética y cómo trata un caso imposible».

| Tiempo orientativo | Qué mostrar | Qué explicar |
| --- | --- | --- |
| 0:00–0:45 | Introducción del informe y entradas del caso base. | El problema operativo, el alcance backend y qué condiciones afectan a una visita. |
| 0:45–1:45 | Resultados del coordinador y de OR-Tools. | Son motores distintos con el mismo contrato de restricciones. Un turno se modela como un vehículo; varios turnos pueden pertenecer a una misma persona. |
| 1:45–2:45 | Un PDF y su plan en `demo-evidence.json`. | Relacionar las dos visitas y los 60 minutos previstos con lo que se asignó y guardó. Explicar parámetros y métricas sin atribuirles un ahorro comercial. |
| 2:45–4:00 | `parcial.pdf` y `no_asignable.pdf`. | Una dirección no resuelta queda identificada; un trabajador fijo inexistente no se sustituye silenciosamente. El resultado parcial puede persistirse. |
| 4:00–5:15 | Una prueba de restricciones y el servicio. | Mostrar un límite concreto: continuidad entre turnos, presupuesto semanal de horas extra o rescate que conserva las condiciones duras. |
| 5:15–6:15 | Workflow y evidencia de CI. | Instalación fijada, migraciones reales, pruebas del backend, revisión de seguridad y comprobación de la imagen. |
| 6:15–7:30 | Decisiones y evolución. | Explicar límites del modelo y qué se necesitaría para una operación real con varios clientes. Reservar tiempo para preguntas. |

Para una versión de cinco minutos, mostrar solo uno de los casos parciales y
reducir la navegación por código. Para una entrevista técnica, ampliar la prueba
elegida en lugar de recorrer muchos archivos sin explicar su función.

El caso mínimo no está diseñado para exhibir diferencias espectaculares entre
motores. Que ambos atiendan las dos visitas acredita ese recorrido; no demuestra
una mejora frente a una planificación humana. La duración del solver tampoco debe
presentarse como un benchmark de capacidad del producto.

## 5. Código y evidencia que conviene tener preparados

| Tema | Dónde mirar | Punto que permite defender |
| --- | --- | --- |
| Entrada y configuración | [schemas/optimizacion.py](../app/schemas/optimizacion.py) y [router](../app/api/routers/optimizacion.py) | Contrato HTTP, parámetros, validación y descarga del resultado. |
| Orquestación | [optimizacion_service.py](../app/services/optimizacion_service.py) | Adaptación desde BD, presupuesto entre días, fases, selección del mejor resultado y persistencia. |
| Entidades del planificador | [data_model.py](../app/core/data_model.py) | Usuario, visita, trabajador real y turno virtual. |
| Motores | [optimizer.py](../app/core/optimizer.py), [coordinator_simulator.py](../app/core/coordinator_simulator.py) y [weekly_assignment.py](../app/core/weekly_assignment.py) | Routing de OR-Tools, heurística propia y asignación semanal aproximada con CP-SAT. |
| Regresiones | [test_optimizer_constraints.py](../tests/test_optimizer_constraints.py), [test_coordinator_constraints.py](../tests/test_coordinator_constraints.py) y [test_planning_pipeline.py](../tests/test_planning_pipeline.py) | Ejemplos concretos de restricciones que deben mantenerse en rescate y a lo largo de la semana. |
| Trabajo concurrente | [planning_jobs.py](../app/security/planning_jobs.py) y [test_planning_admission.py](../tests/test_planning_admission.py) | Admisión acotada, sesiones propias y comportamiento ante cancelación HTTP. |
| Esquema | [0001_initial_schema.py](../alembic/versions/0001_initial_schema.py) y [validate_migrations.py](../scripts/validate_migrations.py) | Creación versionada, comparación con modelos y ciclo de migración en una BD efímera. |
| Automatización | [ci.yml](../.github/workflows/ci.yml) y [bloque 4](ENTORNO_Y_CI_BLOQUE_4.md) | Qué comprueba cada job y qué evidencia existe de la ejecución remota. |

Los cinco jobs de la primera CI del bloque 4 terminaron correctamente; su
[ejecución y alcance](https://github.com/DomingoMr/optimis-portfolio/actions/runs/50177288603)
están documentados en el informe correspondiente. Ese resultado pertenece al
commit allí indicado: no sustituye la comprobación de una nueva ejecución de la
demo ni acredita cambios posteriores automáticamente.

En el workflow actual, el job de integración está configurado para ejecutar
`scripts/run_demo.py` con su PostgreSQL de Compose aislado. Así se comprueban
también el comando de presentación, los artefactos y su limpieza. La batería
unitaria incluye las protecciones de salida, la recuperación tras fallos de
limpieza y el tratamiento de las métricas y del HTML. Los resultados recientes
se consultan en [GitHub Actions](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml).

## 6. Preguntas técnicas para ensayar

**¿Qué aporta OR-Tools y qué has desarrollado alrededor?**
OR-Tools aporta el motor de búsqueda. El proyecto traduce visitas, ventanas,
trabajadores y desplazamientos a su modelo, configura restricciones y costes y
convierte la solución en agendas y métricas. El servicio coordina los días, el
presupuesto semanal, la persistencia y el PDF. No se ha implementado un solver
matemático propio desde cero.

**¿Por qué separar trabajador real y turno virtual?**
El motor de rutas necesita una disponibilidad por vehículo. Cada turno proporciona
esa disponibilidad, pero la continuidad, las horas extra y la agenda física deben
seguir perteneciendo a la misma persona. Los dos motores comprueban también el
desplazamiento entre sus turnos utilizados consecutivos.

**¿Qué diferencia una restricción dura de una preferencia?**
Una condición dura no se compensa con una penalización más alta: si no puede
cumplirse, la visita puede quedar pendiente. Las preferencias blandas influyen en
el coste. El rescate cambia costes o preferencias, pero conserva ventanas `hard`,
trabajadores fijos, continuidad activada y presupuesto máximo de horas extra.

**¿La continuidad se resuelve igual en ambos modos?**
No. El modo optimizador puede usar una asignación semanal aproximada con CP-SAT
antes de resolver rutas diarias. El coordinador conserva el trabajador de las
visitas ya asignadas. Ambos deben mantener la continuidad solicitada; la asignación
semanal no garantiza por sí sola que todas las visitas encajen en una ruta.

**¿Cómo se limita el consumo de cálculo?**
`PlanningJobRunner` admite dos ejecuciones por proceso y rechaza otra con 429 y
`Retry-After`, sin acumular una cola de espera. Cada hilo crea y cierra su sesión.
Cancelar la espera HTTP no detiene el hilo ni libera la plaza antes de que termine
el trabajo. No es una cola persistente ni un límite distribuido entre réplicas.

**¿Por qué almacenar el resultado como JSON?**
Las entidades operativas se modelan con tablas y relaciones; parámetros, calendario
y resumen de cada planificación se guardan como estructuras JSON. Así se conserva
el resultado de la ejecución sin exigir una tabla para cada detalle del informe.
El modelo usa `JSON`, no `JSONB`, y no debe presentarse como un sistema completo de
auditoría o reproducción histórica de todos los datos de entrada.

**¿Cómo se trata una planificación parcial?**
Las visitas sin coordenadas y las omitidas quedan diferenciadas en el resumen.
El servicio transforma sus dataclasses y conjuntos a estructuras serializables
antes de persistir. Un error de escritura provoca rollback. La demo permite
contrastar esos resultados con un PDF generado y con el plan leído de la BD.

**¿Quién puede acceder a los proyectos?**
El token Bearer es una credencial de operador para toda la instancia. Hay límites
de entrada, autenticación y comprobaciones de pertenencia de recursos a proyectos,
pero no identidad multiusuario ni autorización por organización. El informe de
demo no contiene una sesión autenticada ni permite operar la API.

## 7. Límites que deben explicarse con claridad

- **Impacto y madurez:** esta demostración no prueba adopción comercial, ahorro
  porcentual ni capacidad de producción. No atribuirle métricas de negocio que
  no se hayan medido y conservado con una metodología defendible.
- **Calidad de la solución:** las pruebas comprueban sus casos; no acreditan
  optimalidad global ni cobertura de tests del 100 %. El coordinador es una
  heurística, no una medición del rendimiento de coordinadores humanos.
- **Geografía:** la demo usa rutas y coordenadas sintéticas. La integración con
  un OSRM externo y su dataset necesita configuración y validación propias. El
  modelo no contabiliza el desplazamiento inicial o final del trabajador.
- **Reglas operativas:** se conserva el arrastre de visitas pendientes a días
  posteriores. La autorización para mover una cita requiere una política de
  negocio antes de utilizar esa planificación de forma operativa.
- **Identidad de las personas:** las referencias por nombre y la identidad
  interna basada en nombre/dirección son simplificaciones. El manejo de homónimos
  y duplicados necesita evolución del modelo; no enseñarlo como un problema ya
  resuelto por los UUID de la API.
- **Operación del servicio:** dos plazas por proceso no equivalen a coordinación
  entre réplicas. No hay cancelación forzada del cálculo ni un plazo total de
  ejecución impuesto desde otro proceso. El token de operador tampoco sustituye
  una arquitectura de acceso para varios clientes.

La defensa más sólida consiste en mostrar un resultado verificable, explicar la
decisión que lo produce y reconocer dónde termina esa evidencia. Para preparar
respuestas con más detalle, utilizar el código y las regresiones enlazadas, junto
con los informes de [corrección funcional](CORRECCION_FUNCIONAL_BLOQUE_2.md) y
[seguridad](SEGURIDAD_BLOQUE_3.md).
