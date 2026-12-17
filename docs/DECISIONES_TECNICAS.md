# Decisiones técnicas y alternativas

[Índice de documentación](README.md) · [Guía de estudio](GUIA_DE_ESTUDIO.md)

Este documento explica cómo está construido el backend y las consecuencias de sus
elecciones. Describe la implementación actual y ofrece un razonamiento técnico para
defenderla; **no reconstruye motivaciones históricas que no estén registradas**.
Las alternativas son posibilidades de evolución, no funciones ya disponibles.

Para seguir una petición, comenzar por [Arquitectura](ARQUITECTURA.md). Para ensayar
respuestas, utilizar la [guía de estudio](GUIA_DE_ESTUDIO.md).

## 1. Separar el contrato HTTP del modelo del planificador

Los routers reciben DTO Pydantic; los servicios gestionan entidades SQLAlchemy.
`_construir_gestor_desde_bd` transforma esas entidades en `GestorDatos`. La entrada
CSV construye el mismo modelo del core y comparte `_ejecutar_pipeline_optimizacion`
con la API. El fichero legado `app/main.py` conserva otro recorrido.

La separación permite probar restricciones sin arrancar HTTP ni PostgreSQL y evita
acoplar el motor diario al formato de un request. Se trata de módulos con distintas
responsabilidades; el servicio todavía construye directamente sus adaptadores geográficos.

**Coste y alternativa.** Hay que mantener el mapeo. La identidad interna sigue basada
en nombres y direcciones, por lo que no resuelve homónimos. Una evolución sería
conservar UUID de extremo a extremo e inyectar los proveedores mediante interfaces.
Separar despliegues tendría sentido si aparecieran necesidades operativas independientes.

**Comprobar:** `_construir_gestor_desde_bd` y `ejecutar_optimizacion_desde_csv` en el
[servicio](../app/services/optimizacion_service.py), [modelo](../app/core/data_model.py)
y [pruebas del pipeline](../tests/test_planning_pipeline.py).

## 2. Combinar validación de DTO y reglas de servicio

Pydantic comprueba formas, longitudes, horas y relaciones dentro de una entrada.
Los servicios comprueban reglas que necesitan estado existente: pertenencia al
proyecto, crecimiento permitido o coherencia tras una actualización.

Cambiar solo el final de un turno exige contrastarlo con el inicio almacenado.
Validar únicamente el campo recibido no detectaría un turno invertido. Las
comprobaciones de sustitución masiva se realizan antes de retirar datos previos.

**Coste y alternativa.** Los esquemas no sustituyen restricciones de BD ni reservas
transaccionales. El contrato actual ignora campos extra y las actualizaciones
ignoran valores `null`: no se debe prometer rechazo de claves desconocidas ni la
posibilidad de borrar cualquier campo enviando `null`. Cambiarlo exigiría revisar
compatibilidad y pruebas del contrato.

**Comprobar:** [schemas](../app/schemas/), [trabajadores](../app/services/trabajador_service.py),
[usuarios](../app/services/usuario_service.py) y [límites](../tests/test_resource_limits.py).

## 3. Usar tablas para la operación y JSON para cada planificación

Proyectos, trabajadores, usuarios y visitas tienen tablas y relaciones. Una
planificación conserva `parametros`, `calendario` y `resumen` en columnas `JSON`.
Así se guardan agendas y estadísticas sin normalizar cada línea del informe.

La ventaja es recuperar el resultado que produjo una ejecución aunque después se
editen las visitas operativas. La API y el PDF pueden consumir ese mismo resultado.

**Coste y alternativa.** El JSON no impone por sí solo un esquema versionado a cada
resultado. Consultas analíticas frecuentes podrían justificar tablas adicionales
o una elección explícita de JSONB e índices. El sistema actual tampoco almacena
una copia completa de las entradas, la matriz, la versión del solver y el PDF:
**historial de resultados no equivale a reproducción histórica exacta**.

**Comprobar:** [Planificacion](../app/db/models/planificacion.py),
`_persistir_planificacion` en el [servicio](../app/services/optimizacion_service.py)
y [persistencia](../tests/test_planning_persistence.py).

## 4. Generar el PDF antes de confirmar la planificación

`ejecutar_optimizacion` crea un fichero temporal, genera el PDF, lee sus bytes y
elimina el fichero en `finally`. Después persiste la planificación y devuelve los
bytes al router. Un error de escritura del plan provoca rollback.

Con este orden, un fallo al generar el informe no deja una planificación confirmada
por ese recorrido. Si falla la BD, el cliente no recibe un PDF como respuesta de
éxito. La limpieza temporal cubre éxito y excepción durante generación o lectura.
Un fallo posterior al commit, por ejemplo durante `refresh`, no deshace lo ya
confirmado: ejecutar rollback después no elimina aquella planificación.

**Coste y alternativa.** Los bytes se mantienen en memoria y el PDF no queda guardado
para descargarlo después. Un corte de conexión tras el commit puede dejar un plan
persistido cuyo cliente no recibió el fichero. Un recurso de trabajo independiente,
idempotencia y almacenamiento de artefactos permitirían otra recuperación; esas
capacidades no están implementadas.

**Comprobar:** `ejecutar_optimizacion` y `_persistir_planificacion` en el
[servicio](../app/services/optimizacion_service.py), [router](../app/api/routers/optimizacion.py)
y [cabeceras de descarga](../tests/test_download_headers.py).

## 5. Mantener SQLAlchemy síncrono y aislar el cálculo en un pool

El proyecto utiliza `psycopg2` y sesiones síncronas. La ruta de planificación espera
un `Future` de `PlanningJobRunner`; no ejecuta todo el cálculo en el event loop.
Cada trabajo crea, utiliza y cierra su sesión dentro del mismo hilo.

Esto mantiene coherente el servicio síncrono y evita entregarle una sesión de una
dependencia HTTP que podría cerrarse mientras el trabajo continúa. `asyncio.shield`
separa la cancelación de la espera de la vida del trabajo.

**Coste y alternativa.** Un hilo no convierte la conexión en asíncrona ni garantiza
escalado de CPU. La sesión permanece abierta durante el trabajo. Un driver asíncrono
puede ayudar a otras cargas de I/O; una cola con procesos trabajadores encajaría si
hacen falta cancelación efectiva, trabajos duraderos o límites entre réplicas.
No se obtiene todo eso añadiendo `async def`.

**Comprobar:** `_execute_job`, `run_planning_job` y `shutdown` en el
[runner](../app/security/planning_jobs.py), [sesiones](../app/db/session.py) y
`test_cancelled_http_keeps_its_slot_and_session_until_worker_finishes` en
[admisión](../tests/test_planning_admission.py).

## 6. Rechazar al saturar en lugar de acumular una cola

La integración normal crea dos plazas por proceso. Comprueba capacidad y envía el
trabajo bajo el mismo lock. Una tercera petición recibe 429 con `Retry-After`;
durante el cierre, las nuevas admisiones reciben 503. La plaza se libera cuando
acaba el `Future` real, aunque el cliente ya haya dejado de esperar.

El propósito es acotar trabajo simultáneo y evitar una cola implícita de cálculos
costosos. El cierre espera al executor sin bloquear el event loop.

**Coste y alternativa.** No hay reparto justo por usuario, cola persistente ni límite
global entre procesos. Cuatro procesos pueden tener cuatro runners distintos.
`Retry-After: 1` no es una reserva ni una estimación del final del cálculo. El apagado
ordenado tampoco impone un plazo total al solver.

**Comprobar:** [lifespan](../app/api/app.py), [runner](../app/security/planning_jobs.py)
y `test_two_real_workers_admit_no_additional_queue_and_own_their_sessions` en
[admisión](../tests/test_planning_admission.py).

## 7. Separar asignación semanal y rutas diarias

Con modo `optimizador` y continuidad activa, CP-SAT propone un trabajador real por
usuario para la semana. Emplea cargas y desplazamientos aproximados. El Routing
diario trabaja después con turnos virtuales y una matriz OSRM para construir rutas.

La separación permite expresar continuidad semanal sin introducir toda la semana
y todos los detalles geográficos en un único modelo. El coordinador utiliza otra
estrategia: conserva asignaciones previas al avanzar días.

**Coste y alternativa.** La asignación aproximada puede condicionar una ruta diaria
que luego no encaje. Sus estimaciones de overtime no son el presupuesto real del
servicio y del motor diario. Un modelo conjunto o una revisión iterativa ampliaría
la búsqueda a cambio de más complejidad y coste. No se certifica optimalidad global.

**Comprobar:** [asignador semanal](../app/core/weekly_assignment.py),
`_ejecutar_pipeline_optimizacion` en el [servicio](../app/services/optimizacion_service.py)
y [guía del motor](MOTOR_DE_PLANIFICACION.md). La demo mínima desactiva continuidad;
no debe presentarse como una prueba específica del modelo semanal CP-SAT.

## 8. Mantener restricciones duras durante el rescate

El rescate busca recuperar visitas pendientes, pero conserva trabajadores fijos,
ventanas `hard`, continuidad solicitada, compatibilidad física entre turnos y
presupuesto de horas extra. Puede variar preferencias blandas y sus penalizaciones.

Atender más visitas no hace válida una agenda que incumple una condición obligatoria.
Las horas extra se descuentan por persona real y semana: tratar cada turno como una
persona independiente permitiría duplicarlas.

**Coste y alternativa.** Puede haber visitas pendientes aunque existan trabajadores
libres que no cumplen las condiciones. La salida debe conservar esa falta de
factibilidad. Relajar obligaciones exigiría una decisión de negocio explícita y
una representación distinta del resultado.

**Comprobar:** [Routing](../app/core/optimizer.py), [coordinador](../app/core/coordinator_simulator.py),
[regresiones](../tests/test_optimizer_constraints.py) y
`test_friday_does_not_assign_a_fixed_visit_to_another_worker` en
[pipeline](../tests/test_planning_pipeline.py).

## 9. Comparar fases con una puntuación común

Los costes internos cambian entre búsqueda normal y rescate; sus objetivos del
solver no son una comparación homogénea. `_puntuacion_plan_diario` ordena primero
más visitas atendidas; después menos overtime, menor desviación horaria absoluta y
menor desplazamiento registrado. El pipeline solo adopta el candidato si mejora.

Esto evita sustituir un plan normal por un rescate peor porque sus pesos internos
sean distintos. La puntuación no representa euros ni rentabilidad comercial.

**Coste y alternativa.** La prioridad de esos criterios es una política del producto.
Priorizar viaje antes que puntualidad exigiría revisarla y probar sus efectos.
La comparación evalúa soluciones encontradas, no todo el espacio posible.

**Comprobar:** `_puntuacion_plan_diario` y su uso en `_ejecutar_pipeline_optimizacion`,
en el [servicio](../app/services/optimizacion_service.py), y
`test_rescue_cannot_replace_a_better_normal_plan` en [pipeline](../tests/test_planning_pipeline.py).

## 10. Validar rutas y redondear hacia arriba

OSRM entrega segundos. Los motores trabajan con minutos enteros y convierten con
`ceil(segundos / 60)`: 121 segundos consumen tres minutos. El adaptador rechaza
formas incorrectas, valores nulos, negativos o no finitos y duraciones que no puede
representar el callback.

Así una ruta desconocida no se convierte en un viaje gratuito. El redondeo es
conservador respecto a esa unidad temporal. Una dirección no geocodificada se
conserva como incidencia; una matriz inválida impide ese cálculo.

**Coste y alternativa.** Un fallo de rutas puede impedir obtener el PDF. Se podría
crear un fallback identificado con una calidad distinta, pero no sustituirlo en
silencio. Geocodificar la sede no significa contar el viaje inicial/final: el
depósito del modelo es ficticio y su desplazamiento se fija a cero. El callback
mantiene el tiempo de servicio del nodo de origen, también al regresar al depósito.

**Comprobar:** [MotorOSRM](../app/core/osrm_api.py), `_tiempo_base_arco` en
[Routing](../app/core/optimizer.py) y [contratos OSRM](../tests/test_osrm_contract.py).

## 11. Combinar autenticación temprana y límites de recursos

El middleware valida la credencial antes de consumir el cuerpo autenticado y limita
bytes y tiempo total de lectura. Pydantic, servicios y runner añaden cotas distintas:
entrada, crecimiento de datos y cálculos simultáneos.

Un token aleatorio de operador es un mecanismo sencillo para una instancia privada.
Las allowlists de hosts y orígenes complementan esa autenticación. No hay un token
predeterminado y no debe exponerse la credencial en un frontend público.

**Coste y alternativa.** El operador accede a todos los proyectos de la instancia.
CORS no proporciona autorización y las cuotas de crecimiento no reservan capacidad
atómicamente entre escrituras concurrentes. Identidades individuales, roles,
aislamiento por organización y cuotas transaccionales exigirían ampliar el diseño.

**Comprobar:** [configuración](../app/config.py), [middleware](../app/security/middleware.py),
[límites](../app/security/limits.py), [seguridad HTTP](../tests/test_api_security.py)
y [crecimiento/paginación](../tests/test_resource_limits.py).

## 12. Versionar el esquema con una migración explícita

La configuración normal mantiene `OPTIMIS_AUTO_CREATE_SCHEMA=false`; Alembic crea
el esquema mediante `0001_initial`. La validación comprueba upgrade, diferencias
frente al ORM, downgrade y un segundo upgrade sobre una base efímera propia.

La revisión hace visible qué estructura se espera instalar. El runtime no depende
de crear tablas automáticamente al arrancar.

**Coste y alternativa.** Un downgrade elimina los datos de las tablas retiradas.
Una base antigua necesita respaldo y comparación antes de adoptar la revisión.
`stamp` sin comprobar el esquema solo cambia la versión registrada. `create_all`
permanece como opción local explícita, no como migración de producción.

**Comprobar:** [revisión](../alembic/versions/0001_initial_schema.py),
[validación PostgreSQL](../scripts/validate_migrations.py), [pruebas](../tests/test_migrations.py)
y [operación](OPERACION_Y_VALIDACION.md).

## 13. Fijar dependencias y empaquetar los recursos PDF

`requirements.txt` aplica `constraints-validated.txt`; la validación contrasta el
snapshot instalado. Las fuentes DejaVu Sans se distribuyen con licencia, procedencia
y hashes, y se localizan desde `__file__` al generar el informe.

Esto evita descargar fuentes durante una petición o depender de ficheros ignorados
que solo existieran en el portátil del autor. La imagen ejecuta el runtime sin root;
Compose añade filesystem de solo lectura y un `/tmp` temporal.

**Coste y alternativa.** Los pines son versiones, no un lock de hashes. Las imágenes
se eligen por etiquetas y la auditoría Python no cubre todos los paquetes del sistema
operativo. Actualizar versiones exige contrastar compatibilidad y vulnerabilidades;
el resultado de una auditoría es una observación temporal.

**Comprobar:** [manifiesto](../requirements.txt), [verificador](../scripts/verify_dependency_snapshot.py),
[fuentes](../app/assets/fonts/PROVENANCE.md), [Dockerfile](../Dockerfile)
y [PDF](../tests/test_pdf_functional.py).

## 14. Separar la demostración sintética de los proveedores reales

La demo ejecuta API, PostgreSQL, migración, motores y PDF reales. Sustituye la
geocodificación y las duraciones de rutas, captura los planes antes del CRUD de
comprobación y solo publica éxito tras confirmar la limpieza.

Permite repetir el recorrido sin datos de personas ni llamadas geográficas externas.
El HTML es una evidencia offline de esa ejecución; la API de prueba no queda abierta.

**Coste y alternativa.** El caso mínimo comprueba integración, no escala, calidad
geográfica o ahorro comercial. Evaluar capacidad requeriría entradas autorizadas,
una referencia y un protocolo de medición. La demo no habilita esas afirmaciones.

**Comprobar:** [orquestador](../scripts/run_demo.py), [diagnóstico](../scripts/validate_local.py),
[renderer](../scripts/demo_report.py), [pruebas](../tests/test_demo_report.py)
y [guion](DEMOSTRACION.md).

## Cómo defender una decisión

Elegir una entrada, seguir su función hasta el efecto observable y localizar la
prueba que fallaría si se eliminara la decisión. Después explicar su coste y el
requisito que justificaría cambiarla. Si no consta quién tomó originalmente una
decisión o por qué, explicar el comportamiento actual y este razonamiento técnico
en lugar de inventar la historia del proyecto.
