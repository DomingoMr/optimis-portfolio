# Referencia técnica detallada de Optimis

[Índice de documentación](README.md) · [Demostración reproducible](DEMOSTRACION.md)

Esta referencia conecta el comportamiento del backend con las funciones que lo
implementan, las pruebas que lo verifican y sus límites. Incluye recorridos de
ejecución, casos prácticos, preguntas frecuentes y pautas de diagnóstico.

Describe el estado actual del repositorio. La historia de desarrollo incluye trabajo
original y mejoras posteriores de corrección, seguridad, entorno y demostración.
Las explicaciones describen el estado actual y sus consecuencias técnicas; no
reconstruyen motivaciones históricas que no estén registradas.

La referencia se complementa con [Arquitectura](ARQUITECTURA.md), [API y datos](API_Y_DATOS.md),
[Motor de planificación](MOTOR_DE_PLANIFICACION.md), [Operación y validación](OPERACION_Y_VALIDACION.md)
y la [demostración reproducible](DEMOSTRACION.md). El código y las pruebas enlazados
permiten contrastar las explicaciones.

## 1. Alcance de la referencia

- Recorrido de una petición desde la cabecera Bearer hasta el PDF y el plan guardado.
- Diferencias entre contrato HTTP, entidades persistidas y modelo del motor.
- Casos prácticos de ventanas, turnos y desplazamientos.
- Restricciones conservadas durante el rescate y comparación de sus resultados.
- Cancelación HTTP y ciclo de vida de una ejecución admitida.
- Alcance de las comprobaciones del backend frente a hipótesis de impacto comercial.
- Requisitos de una posible evolución de producción, diferenciados de las funciones existentes.

Los pesos del solver se interpretan junto a su definición, el comportamiento que
incentivan y las restricciones que no pueden compensar.

## 2. Correspondencia con conceptos de Java y Spring

| Concepto Java/Spring | Mecanismo en este proyecto | Responsabilidad |
| --- | --- | --- |
| Controller | `APIRouter` en `app/api/routers/` | Traduce HTTP a llamadas al servicio y prepara la respuesta. |
| DTO validado | `BaseModel` de Pydantic en `app/schemas/` | Valida tipos y reglas declaradas al construir el modelo. |
| Entidad JPA | Modelos SQLAlchemy de `app/db/models/` | Describe tablas, relaciones y tipos de persistencia. |
| Objeto de dominio | Dataclasses de `app/core/data_model.py` | Representa turnos, visitas y tareas para el cálculo. |
| Servicio de aplicación | Funciones de `app/services/` | Coordina datos, reglas, proveedores, cálculo e informe. |
| Inyección por contenedor | `Depends`, fábricas y parámetros explícitos | La sesión CRUD se obtiene con `get_db`; el runner recibe una fábrica. |
| Contexto de persistencia | `Session` SQLAlchemy | Su ciclo de vida importa; no compartir una sesión entre hilos. |
| Migración de esquema | Alembic | Aplica una revisión versionada antes de arrancar la API. |
| Future y executor | `Future`, `ThreadPoolExecutor`, `asyncio.wrap_future` | Permiten esperar trabajo síncrono desde el endpoint asíncrono. |
| Configuración de arranque | `Settings.from_env` y `database_url` | La API normal puede cargar la `.env` de raíz; la demo la deshabilita. |

Las anotaciones Python ayudan a leer y analizar el programa, pero una dataclass
no valida automáticamente todos sus tipos al instanciarse. Pydantic sí ejecuta
las validaciones declaradas. El código del dominio necesita seguir conservando
sus invariantes aunque su entrada habitual proceda de un DTO ya validado.

`async def` define una corrutina. No convierte una consulta SQLAlchemy síncrona o
un solver en una operación no bloqueante. En Optimis el trabajo largo se envía
expresamente al executor de [PlanningJobRunner](../app/security/planning_jobs.py).

## 3. Siete recorridos técnicos

Cada recorrido reúne funciones de referencia, un caso práctico y los aspectos
que deben verificarse. Los casos usan datos fabricados y las pruebas existentes.
Los comandos se ejecutan desde la raíz con el entorno de validación instalado;
no requieren abrir datasets históricos.

### Recorrido 1. Seguir una petición entre capas

**Referencias:** [server.py](../app/server.py), `create_app` en [api/app.py](../app/api/app.py),
`lanzar_optimizacion` en el [router](../app/api/routers/optimizacion.py) y
`ejecutar_optimizacion` en el [servicio](../app/services/optimizacion_service.py).

**Caso práctico:** una petición atraviesa tres fronteras: HTTP, ejecución del trabajo
y persistencia. La autenticación y el DTO pertenecen a la entrada HTTP; la admisión
precede a la apertura de sesión del trabajo; el servicio coordina solver, PDF y commit.
La sección 4 describe este recorrido completo.

**Comprobación:** `POST /optimizar` devuelve un PDF; `GET /planificaciones`, un historial
JSON. Un fallo de escritura en `_persistir_planificacion` provoca rollback y evita
que el cálculo se responda como éxito.

### Recorrido 2. Separar las representaciones del mismo dato

**Referencias:** [schemas de usuario](../app/schemas/usuario.py), [schemas de trabajador](../app/schemas/trabajador.py),
[modelos ORM](../app/db/models/usuario.py) y `GestorDatos` en [data_model.py](../app/core/data_model.py).

**Caso práctico:** una visita pasa por `VisitaCreate`, `VisitaUsuario`, `VisitaSemanal`
y `TareaDiaria`. Cada capa utiliza su representación e identificadores; una hora
`09:00` se transforma en 540 minutos. Un trabajador con dos turnos conserva una
identidad personal y genera dos disponibilidades para el motor de rutas.

**Comprobación:** los UUID de la API identifican recursos persistidos, pero no eliminan
las referencias por nombre y dirección utilizadas dentro del motor.

### Recorrido 3. Validación, actualización y transacciones

**Referencias:** `actualizar_usuario` y `actualizar_trabajador` en sus
[servicios](../app/services/usuario_service.py), [sesiones](../app/db/session.py),
`_persistir_planificacion` y [pruebas de persistencia](../tests/test_planning_persistence.py).

**Caso práctico:** al actualizar solo el final de un turno `08:00–12:00` a `07:00`,
el servicio valida el estado final combinado y rechaza la operación antes de mutar
la entidad. Si se actualizan visitas, se reemplaza su colección y se valida la
cota final del proyecto.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -p test_input_contracts.py -v
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -p test_planning_persistence.py -v
```

**Comprobación:** `commit`, `refresh` y `rollback` delimitan la escritura y la
recuperación del estado. Los JSON de parámetros, calendario y resumen conservan el
resultado, pero no todos los datos de entrada necesarios para reproducirlo.

### Recorrido 4. Relacionar restricciones y pesos del motor

**Referencias:** `_ejecutar_pipeline_optimizacion`, `_puntuacion_plan_diario`,
[OptimizadorRutas](../app/core/optimizer.py), [SimuladorCoordinador](../app/core/coordinator_simulator.py)
y [PlanificadorAsignacionSemanal](../app/core/weekly_assignment.py).

**Caso práctico:** una visita termina a las `10:00` y la siguiente debe empezar a las
`10:01`; el viaje tarda 120 segundos. Las ventanas individuales pueden ser válidas,
pero la secuencia es incompatible para el mismo trabajador. El desplazamiento
también debe caber cuando las visitas pertenecen a turnos distintos de esa persona.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -p test_optimizer_constraints.py -v
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -p test_planning_pipeline.py -v
```

**Comprobación:** CP-SAT asigna usuarios a trabajadores a escala semanal; Routing
resuelve las rutas diarias. El rescate conserva ventanas `hard`, trabajadores fijos,
continuidad activada y presupuesto de horas extra. `_puntuacion_plan_diario` permite
comparar candidatos y conservar el mejor resultado disponible.

### Recorrido 5. Seguridad y concurrencia ante un fallo

**Referencias:** [SecurityMiddleware](../app/security/middleware.py), [autenticación](../app/security/auth.py),
[límites](../app/security/limits.py) y `PlanningJobRunner`.

**Caso práctico:** dos trabajos ocupan las dos plazas del runner. Si el primer cliente
cancela su espera, el cálculo sigue ocupando su plaza y un tercero recibe 429.
`_release_slot` libera la plaza cuando termina el trabajo real. El cierre de la
aplicación espera al executor sin bloquear el event loop.

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -p test_planning_admission.py -v
```

**Comprobación:** el token protege el acceso de operador a la instancia; CORS regula
orígenes web y no identifica usuarios. Las plazas pertenecen a un proceso, por lo
que varias réplicas no comparten un límite global.

### Recorrido 6. Reconstruir el entorno y el esquema

**Referencias:** [Dockerfile](../Dockerfile), [Compose](../compose.yaml),
[migración inicial](../alembic/versions/0001_initial_schema.py),
[workflow](../.github/workflows/ci.yml) y [operación](OPERACION_Y_VALIDACION.md).

**Caso práctico:** el arranque normal sigue el orden base de datos → migración → API.
La demo crea recursos propios y los retira al terminar. La tabla de diagnóstico de
la sección 7 relaciona los fallos con sus primeras comprobaciones; la recuperación
se limita a los recursos identificados, sin borrar volúmenes ajenos.

**Comprobación:** las pruebas distinguen PostgreSQL real, SQLite y proveedores
sintéticos. `constraints-validated.txt` fija versiones de dependencias Python;
la imagen base y los paquetes del sistema conservan sus propios ciclos de actualización. Una instalación
correcta y una auditoría de versiones aportan evidencias distintas.

### Recorrido 7. Contrastar la ejecución con sus artefactos

**Ejecución:** la [demostración](DEMOSTRACION.md) genera cuatro PDF y conserva los
planes en `demo-evidence.json`, dentro de una carpeta nueva. El script inicia
recursos temporales con los requisitos y el alcance descritos en su guía.

**Caso práctico:** la documentación relaciona continuidad, sesión, rescate, migración
y admisión de trabajos con sus archivos de implementación y con una prueba o
resultado verificable.

**Comprobación:** una visita pendiente conserva su causa y el plan guardado permite
contrastar PDF y JSON. La carpeta de esa ejecución funciona como respaldo offline;
`.local-validation/` completa no es material distribuible, porque puede contener
copias privadas ajenas a la demo.

## 4. Un POST de principio a fin

El recorrido enlaza las funciones que intervienen en una ejecución:

1. Uvicorn importa `app.server:app`; `create_app` configura routers, seguridad y lifespan.
2. `TrustedHostMiddleware` comprueba el host. CORS procesa los orígenes y los
   preflight permitidos. `SecurityMiddleware` autentica los accesos protegidos
   antes de leer sus cuerpos y limita tamaño, formato y plazo de recepción.
3. FastAPI obtiene `ParametrosOptimizacionRequest`; Pydantic valida el contrato.
   La dependencia `require_operator` expresa y vuelve a comprobar la autenticación.
4. `lanzar_optimizacion` solicita una plaza a `run_planning_job`. Si no hay capacidad,
   recibe 429 sin iniciar el servicio de cálculo; el cierre del runner produce 503.
5. `_execute_job` crea una sesión mediante la fábrica recibida, dentro del propio hilo.
   El `finally` cerrará esa sesión cuando termine el trabajo, incluso si falla.
6. `ejecutar_optimizacion` obtiene el proyecto y `_construir_gestor_desde_bd` adapta
   los registros al modelo del core, comprobando sus cotas antes de cargar el modelo.
7. El pipeline geocodifica, puede realizar asignación semanal y recorre los días;
   consulta la matriz de rutas, ejecuta el motor y evalúa un rescate cuando corresponde.
8. Se preparan calendario y resumen. `crear_pdf_horarios` genera un archivo temporal;
   sus bytes se leen y el archivo se elimina con `finally`.
9. `_persistir_planificacion` transforma dataclasses, conjuntos y fechas a valores
   serializables, guarda parámetros/calendario/resumen y confirma la transacción.
10. Solo después se devuelven los bytes. El router crea una respuesta PDF con un
    nombre de descarga saneado. El historial posterior se consulta como JSON.

Dos consecuencias para razonar sobre fallos: si la persistencia falla, el servicio
revierte y no devuelve el PDF como éxito; si el cliente deja de esperar, el trabajo
puede seguir calculando y llegar a guardar el plan. El historial permite consultar
resultados, pero no existe un identificador de job entregado antes del cálculo.

## 5. Preguntas frecuentes sobre la implementación

Las respuestas describen la implementación y enlazan las funciones que permiten
contrastarla. Las alternativas futuras se distinguen de las decisiones ya
implementadas.

### 1. ¿Qué problema resuelve y qué comprueba la demostración?

Transforma trabajadores, usuarios y visitas en agendas semanales considerando
condiciones horarias y desplazamientos. Se puede demostrar el recorrido API → BD
→ planificación → PDF y el tratamiento de visitas pendientes. La demo conserva
sus resultados sintéticos; no acredita adopción comercial ni ahorros de una empresa.
Fuente: [demostración](DEMOSTRACION.md) y [servicio](../app/services/optimizacion_service.py).

### 2. ¿Qué aporta la separación de capas?

El router atiende el contrato HTTP, el servicio coordina el caso de uso y el core
recibe estructuras de planificación. Esto permite compartir el pipeline entre API
y entrada CSV y probar reglas sin iniciar un servidor. Es una ventaja observable
de la estructura actual; no es necesario inventar por qué se eligió originalmente.
Fuente: `ejecutar_optimizacion` y `ejecutar_optimizacion_desde_csv` en el [servicio](../app/services/optimizacion_service.py).

### 3. ¿Por qué Pydantic y SQLAlchemy son representaciones separadas?

Pydantic define lo que acepta y devuelve HTTP; SQLAlchemy describe la persistencia.
Una entrada válida todavía debe superar reglas dependientes del estado guardado,
como la compatibilidad de una actualización parcial con el turno anterior.
Fuente: [schemas](../app/schemas/trabajador.py) y `actualizar_trabajador` en su [servicio](../app/services/trabajador_service.py).

### 4. ¿Por qué autenticar en middleware si ya existe una dependencia?

El middleware puede rechazar antes de acumular y parsear un cuerpo. La dependencia
`require_operator` también representa el esquema Bearer en OpenAPI y protege las
rutas si se montan sin ese middleware. Las dos capas cumplen funciones relacionadas
pero distintas. Fuente: [middleware](../app/security/middleware.py) y [auth.py](../app/security/auth.py).

### 5. ¿CORS impide acceder a otro proyecto?

CORS regula el uso de respuestas desde navegadores con otros orígenes. La identidad
de acceso de Optimis es un token de operador para toda la instancia. Los filtros
de pertenencia impiden modificar un recurso mediante el ID de otro proyecto, pero
no implementan organizaciones con permisos distintos. Fuente: [seguridad](../SECURITY.md).

### 6. ¿Qué aporta `async` si el cálculo es síncrono?

Permite esperar el Future sin ejecutar el solver directamente en el event loop.
El cálculo y su sesión viven en un pool dedicado. Esto preserva la capacidad de
atender otras operaciones durante esa espera; no demuestra una aceleración de CPU
ni escalado lineal. Fuente: `run_planning_job` en [planning_jobs.py](../app/security/planning_jobs.py).

### 7. ¿Por qué el trabajo abre su propia sesión?

La dependencia de una petición puede finalizar antes que el cálculo si se cancela
la espera HTTP. Crear, usar y cerrar la sesión en el hilo del trabajo evita depender
de ese ciclo de vida y compartir una sesión entre hilos. Se prueba con hilos reales
y sesiones sintéticas en [test_planning_admission.py](../tests/test_planning_admission.py).

### 8. ¿Qué pasa cuando el cliente cancela?

`asyncio.shield` evita propagar esa cancelación al Future que representa el trabajo.
El hilo continúa y la plaza se libera al terminar su Future real. Puede llegar a
persistir un plan aunque el cliente ya no reciba el PDF. La prueba
`test_cancelled_http_keeps_its_slot_and_session_until_worker_finishes` lo comprueba
en [admisión](../tests/test_planning_admission.py).

### 9. ¿El límite de dos trabajos protege una instalación con cuatro réplicas?

Cada `PlanningJobRunner` limita su propio proceso. Cuatro procesos pueden admitir
hasta ocho trabajos por esa configuración. El control es útil para una instancia,
pero una cuota global exigiría coordinación compartida. Tampoco hay una cola durable
que conserve tareas tras reinicios. Fuente: [PlanningJobRunner](../app/security/planning_jobs.py).
Las plazas cuentan trabajos admitidos, no todos los hilos internos del solver;
CP-SAT configura sus propios trabajadores de búsqueda en la fase semanal.

### 10. ¿Por qué distinguir trabajador real y turno virtual?

Cada turno se representa como un vehículo con disponibilidad propia. La persona
puede tener dos turnos; su continuidad, agenda física y presupuesto de horas extra
deben seguir compartidos. El modelo comprueba el viaje entre turnos utilizados de
la misma persona. Fuente: [modelo](../app/core/data_model.py) y [restricciones](../tests/test_optimizer_constraints.py).

### 11. ¿CP-SAT y Routing están resolviendo lo mismo?

CP-SAT asigna usuarios a trabajadores a escala semanal con aproximaciones de carga
y geografía. Routing organiza visitas y tiempos diarios. La fase semanal se usa
con `optimizador` y continuidad activa; no certifica que todas las rutas diarias
sean factibles. Fuente: [asignación semanal](../app/core/weekly_assignment.py) y [pipeline](../app/services/optimizacion_service.py).
Una asignación semanal imposible también puede detener la ejecución antes de
producir un plan parcial; no todos los problemas de factibilidad llegan al rescate.

### 12. ¿El objetivo es minimizar únicamente los desplazamientos?

El modelo incorpora costes de desplazamiento/servicio y penalizaciones de omisión,
preferencias, desviaciones y horas extra, además de reglas duras. Los pesos expresan
prioridades y requieren validación de negocio. Su valor no equivale automáticamente
a euros o a beneficio operativo. Fuente: `ParametrosOptimizacion` en [optimizer.py](../app/core/optimizer.py).

### 13. ¿Qué significa una restricción `hard`?

La ventana temporal se mantiene obligatoria dentro de su flexibilidad declarada.
Las referencias a trabajadores fijos delimitan los candidatos admitidos; una visita
puede omitirse si es imposible atenderla. Una preferencia blanda añade coste en vez
de volver imposible un candidato. Fuente: `_configurar_ventana_temporal` y
`_configurar_restriccion_trabajador` en [optimizer.py](../app/core/optimizer.py).

### 14. ¿Qué puede cambiar durante el rescate?

Puede modificar costes blandos para intentar atender más visitas. Conserva ventanas
obligatorias, trabajadores fijos, continuidad solicitada y presupuesto de extra.
El servicio compara candidatos por visitas atendidas y, en empate, menos extra,
desviación y viaje. No compara los objetivos internos de fases con pesos distintos.
Fuente: `_puntuacion_plan_diario` y [pruebas del pipeline](../tests/test_planning_pipeline.py).

### 15. ¿El balanceo semanal garantiza una carga equilibrada y todas las visitas?

El balanceo influye en el objetivo de la asignación semanal aproximada, activada
en ese recorrido de continuidad del optimizador. Las rutas posteriores pueden
encontrar incompatibilidades que la aproximación no modelaba. No es una garantía
global de equilibrio o de cobertura. Fuente: [weekly_assignment.py](../app/core/weekly_assignment.py).

### 16. ¿Cómo se evita gastar dos veces el presupuesto de horas extra?

El pipeline conserva extra consumida por trabajador real entre días y pasa el
presupuesto restante al motor diario. Dentro del día, los turnos de esa persona
comparten el límite. El servicio comprueba de nuevo el consumo devuelto. Fuente:
[pipeline semanal](../tests/test_planning_pipeline.py) y [regresiones de turnos](../tests/test_optimizer_constraints.py).

### 17. ¿Qué limita la espera máxima?

El hueco sin actividad entre visitas del mismo turno, descontando el viaje. No
limita cuánto tarda en comenzar la primera visita ni la pausa entre turnos. Por
eso dos visitas separadas por más de 120 minutos de reloj no bastan para afirmar
que se incumple. Fuente: [schema de parámetros](../app/schemas/optimizacion.py) y [motor](MOTOR_DE_PLANIFICACION.md).

### 18. ¿Cómo se usan los tiempos de OSRM?

El adaptador recibe coordenadas `(longitud, latitud)` y valida una matriz cuadrada
de duraciones finitas, no negativas y representables. Los motores redondean los
segundos hacia arriba a minutos. Los arcos del depósito ficticio no contabilizan
el desplazamiento inicial/final; cambiar `walking` tampoco prepara un dataset
peatonal del servidor. Fuente: [osrm_api.py](../app/core/osrm_api.py) y `_tiempo_base_arco` en [optimizer.py](../app/core/optimizer.py).

### 19. ¿Una dirección sin coordenadas es lo mismo que una caída del proveedor?

El pipeline conserva visitas sin coordenadas como incidencias y puede devolver
un plan parcial. Si no resuelve la sede, no puede continuar ese recorrido. Un fallo
al obtener una matriz válida se trata como error de servicio, no como una ruta
de duración cero. Fuente: [pipeline](../app/services/optimizacion_service.py) y [contrato OSRM](../tests/test_osrm_contract.py).

### 20. ¿Los UUID de la API resuelven los homónimos del planificador?

La BD utiliza identificadores generados como UUID y almacenados en `String(36)`;
el adaptador actual construye identidades del core con
nombres de trabajadores y nombre/dirección de usuarios; las referencias de fijos
también son nombres. Hay un límite real frente a duplicados y homónimos. Una
evolución sería conservar IDs estables de extremo a extremo. Fuente: [GestorDatos](../app/core/data_model.py).

### 21. ¿Qué guarda el historial y por qué JSON?

Guarda parámetros, calendario y resumen de cada ejecución, con una forma flexible
para informes. El código normaliza dataclasses, conjuntos y fechas antes de usar
columnas `JSON`. El PDF se devuelve en bytes y no queda almacenado como binario en
esa tabla. El historial tampoco captura todos los datos de entrada y versiones de
proveedores para reproducir cualquier ejecución. Fuente: [_persistir_planificacion](../app/services/optimizacion_service.py) y [modelo](../app/db/models/planificacion.py).

### 22. ¿Qué protege una actualización parcial válida a nivel de campos?

El servicio reconstruye y valida el estado final antes de escribir. Esto detecta
una hora final incompatible con la inicial guardada o una restricción dura que se
queda sin fijos. Si llegan visitas, se reemplaza su colección completa y se cuenta
la cota resultante. Fuente: [actualización de usuario](../app/services/usuario_service.py) y [contratos](../tests/test_input_contracts.py).

### 23. ¿Reintentar `POST /optimizar` es idempotente?

No hay una clave de idempotencia ni un bloqueo por proyecto. Otro POST admitido
puede volver a calcular y crear otro registro. Ante una desconexión conviene revisar
el historial; para un sistema operativo con reintentos haría falta definir una
identidad de solicitud y su política de duplicados. Fuente: [router](../app/api/routers/optimizacion.py) y [persistencia](../app/services/optimizacion_service.py).

### 24. ¿Qué garantiza el control de secretos del repositorio?

Detecta patrones y artefactos en el árbol y la historia recuperada. La historia
limpia de publicación excluye los objetos anteriores y conserva el respaldo en
privado. Esto reduce exposición conocida; un scanner de patrones no demuestra
ausencia absoluta de secretos. Fuente: [SECURITY.md](../SECURITY.md) y [scanner](../scripts/check_repository_security.py).

### 25. ¿Las cotas de crecimiento son una garantía bajo concurrencia?

Las comprobaciones de servicio cuentan el estado actual antes de escribir; protegen
operaciones secuenciales y rechazan entradas grandes. Dos transacciones concurrentes
pueden competir tras comprobar la misma capacidad. Una cuota estricta necesitaría
coordinación transaccional adicional. Fuente: [limits.py](../app/security/limits.py) y [pruebas de cotas](../tests/test_resource_limits.py).

### 26. ¿Qué acreditan las pruebas y qué queda fuera de su alcance?

Las regresiones comprueban casos concretos de restricciones, persistencia, seguridad
y concurrencia; algunas usan SQLite o sustitutos. La integración usa PostgreSQL y
HTTP reales con geografía sintética. La CI comprueba también la imagen. Esa evidencia
no mide por sí sola cobertura del 100 %, rendimiento con carga empresarial o
correctitud de un dataset OSRM real. Fuente: [validación](OPERACION_Y_VALIDACION.md).

### 27. ¿Cómo se interpretan las métricas de la demo?

Se relacionan visitas solicitadas, planes persistidos y PDF, distinguiendo cada
minuto de servicio, viaje e incidencia. El caso base tiene dos visitas de 30 minutos
y usa 120 segundos entre puntos distintos. Eso demuestra el recorrido probado;
no permite deducir ahorro porcentual ni productividad de coordinadores humanos.
Fuente: [run_demo.py](../scripts/run_demo.py) y [demo_report.py](../scripts/demo_report.py).

### 28. ¿Qué prioridades tendría una operación real con varios clientes?

Primero deben acordarse reglas de negocio, identidad estable y autorización por cliente.
Después pueden evaluarse jobs durables con estado/idempotencia, límites coordinados,
observabilidad y pruebas de capacidad. La geografía y el consentimiento para mover
citas también necesitan validación. Son propuestas de evolución, no capacidades
del sistema actual. Fuente: [límites del modelo](MOTOR_DE_PLANIFICACION.md) y [operación](OPERACION_Y_VALIDACION.md).

## 6. Visión funcional y mapa de responsabilidades

### Resumen del sistema

Optimis es un backend para planificar visitas de asistencia domiciliaria. Combina
una API con PostgreSQL, un modelo de restricciones y un motor OR-Tools para producir
agendas y un informe PDF. La demostración permite repetir una ejecución con datos
sintéticos y observar qué ocurre cuando una visita no se puede atender.

### Problema y procesamiento

El problema tiene dos partes: gestionar trabajadores y visitas, y transformar esa
información en una agenda factible. Una visita necesita duración, horario y, en
algunos casos, un trabajador fijo; además hay que dejar tiempo para desplazarse.
La implementación separa el contrato HTTP, la persistencia y el modelo del cálculo.

La API adapta los datos al core, obtiene coordenadas y tiempos de viaje y ejecuta
uno de dos motores. El modo optimizador utiliza Routing; con continuidad activa
puede realizar antes una asignación semanal aproximada con CP-SAT. El resultado
incluye visitas atendidas, pendientes y métricas. Se genera un PDF y se guarda el
plan antes de responder.

La validación incluye evidencias de restricciones, seguridad, migraciones y una
demo reproducible con un caso completo y otro imposible, sin relajar silenciosamente
las reglas. Las rutas de la demo son sintéticas y no representan una medición de
ahorro de un cliente. Una evolución con varios clientes requeriría evaluar identidad,
permisos y ejecución durable.

### Mapa de responsabilidades y evidencias

La siguiente tabla relaciona las responsabilidades con sus puntos de entrada y
los artefactos que permiten comprobarlas.

| Orden | Contenido | Archivo o evidencia de referencia |
| --- | --- | --- |
| 1 | Problema, datos de entrada y alcance del caso mostrado. | Informe de demo y `dataset` en `demo-evidence.json`. |
| 2 | Una petición, la plaza del runner y su sesión hasta el commit. | `lanzar_optimizacion`, `_execute_job`, `ejecutar_optimizacion`. |
| 3 | Una regla difícil: continuidad entre turnos o presupuesto entre días. | Una prueba elegida y la función que implementa la regla. |
| 4 | Resultado parcial, PDF e historial; qué representa cada métrica. | `parcial.pdf`, plan JSON y `_persistir_planificacion`. |
| 5 | Verificación, límites y evolución razonada. | CI correspondiente al commit y una propuesta de la pregunta 28. |

Los cambios realizados con asistencia de IA deben revisarse siguiendo el flujo
afectado, sus decisiones y los casos cubiertos por pruebas. Una ejecución correcta
de un test acredita su condición concreta, no una revisión completa del sistema.

## 7. Diagnóstico: qué mirar antes de cambiar código

| Síntoma | Primera comprobación | Dónde seguir |
| --- | --- | --- |
| La API no arranca. | Variables obligatorias y esquema migrado; no imprimir la URL con credenciales. | [config.py](../app/config.py), [operación](OPERACION_Y_VALIDACION.md). |
| Un navegador obtiene 401 al abrir Swagger. | Documentación habilitada y cabecera Bearer; navegar sin ella sigue protegido. | [auth.py](../app/security/auth.py), [app.py](../app/api/app.py). |
| Un tercer cálculo devuelve 429. | Plazas reales ocupadas, incluso si otro cliente canceló. | [runner](../app/security/planning_jobs.py), [admisión](../tests/test_planning_admission.py). |
| Un cambio de horario produce 422. | Estado final combinado con los valores guardados. | [trabajador_service.py](../app/services/trabajador_service.py). |
| Falta una visita en el PDF. | `sin_coord`, `omitidas`, arrastres y último día del resumen. | [pipeline](../app/services/optimizacion_service.py), [motor](MOTOR_DE_PLANIFICACION.md). |
| OSRM devuelve una respuesta extraña. | Código, dimensiones, `null`, valores y perfil/dataset. | [adaptador](../app/core/osrm_api.py), [contrato](../tests/test_osrm_contract.py). |
| El rescate atiende menos visitas que la primera fase. | Orden de comparación de candidatos y preservación del mejor. | `_puntuacion_plan_diario`, [regresión](../tests/test_planning_pipeline.py). |
| La continuidad cambia de persona. | Mapa global, bloqueo y correspondencia turno virtual → persona real. | [servicio](../app/services/optimizacion_service.py), [modelo](../app/core/data_model.py). |
| Falla guardar un plan parcial. | Conversión de dataclasses/conjuntos y rollback ante SQLAlchemyError. | [persistencia](../tests/test_planning_persistence.py). |
| Las agendas de homónimos parecen mezcladas. | Identidades del core y referencias por nombre; no solo UUID ORM. | [GestorDatos](../app/core/data_model.py). |
| No aparece un informe de demo correcto. | `summary.json`, limpieza y logs del intento; usar otra carpeta al repetir. | [demostración](DEMOSTRACION.md), [driver](../scripts/run_demo.py). |

## 8. Comprobaciones de coherencia técnica

- [ ] El recorrido de la sección 4 coincide con los puntos de entrada y llamadas del código.
- [ ] Las mejoras de corrección, seguridad, entorno y demostración están diferenciadas en el historial.
- [ ] Cada prueba de restricciones identifica entrada, resultado y regla protegida.
- [ ] La cancelación de la espera HTTP se distingue de la finalización del trabajo y su persistencia.
- [ ] UUID de API, identidad del core, trabajador real y turno virtual se interpretan por separado.
- [ ] Se identifica cuándo se usa CP-SAT y cuándo Routing, con sus límites de optimalidad.
- [ ] Espera, extra, rescate y arrastres entre días mantienen su alcance documentado.
- [ ] Los datos reales y los sustitutos sintéticos de la demostración están identificados.
- [ ] HTML, PDF y JSON de una ejecución son coherentes entre sí y están localizables.
- [ ] Las pruebas con sustitutos se distinguen de las validaciones con PostgreSQL o Docker reales.
- [ ] Las limitaciones actuales y las propuestas de evolución están diferenciadas.
- [ ] Las afirmaciones de producción, varios usuarios, auditoría o ahorro tienen evidencias acordes a su alcance.

Si una comprobación no se cumple, consultar el recorrido correspondiente y
contrastar su caso práctico con el código y las pruebas enlazadas.
