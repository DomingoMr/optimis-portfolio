# Arquitectura de Optimis

[Índice de documentación](README.md) · [Referencia técnica](REFERENCIA_TECNICA.md)

Optimis es un backend modular para planificar visitas de asistencia domiciliaria.
Combina una API privada de operador, persistencia relacional, modelos de planificación
en memoria y adaptadores geográficos/PDF. Los módulos se ejecutan en el mismo proceso;
no son microservicios. PostgreSQL y el servidor OSRM son servicios separados.

Este documento describe la implementación del repositorio. El contrato de consumo
está en [API y datos](API_Y_DATOS.md); el arranque en el [README](../README.es.md) y el
recorrido sintético en [Demostración](DEMOSTRACION.md).

## 1. Entradas: qué camino ejecuta cada una

| Entrada | Función y alcance |
| --- | --- |
| [server.py](../app/server.py) | Añade `app/` al path y exporta la instancia ASGI `api.app.app`; es la entrada documentada de Uvicorn. |
| [api.app.create_app](../app/api/app.py) | Construye FastAPI, middleware, routers, manejador de validación y lifespan. El módulo también ejecuta `app = create_app()`. |
| [run_csv.main](../app/run_csv.py) | CLI actual: exige CSV y sede explícitos, valida parámetros y llama a `ejecutar_optimizacion_desde_csv`. No persiste planes en PostgreSQL. |
| [main.main](../app/main.py) | Script legado con orquestación propia, rutas de datos fijas y lectura/escritura de preferencias en `app/data/asignaciones.json`. No es la entrada HTTP ni el CLI recomendado. |
| [run_demo.main](../scripts/run_demo.py) | Orquesta una ejecución temporal y un informe estático. No crea una interfaz de producto ni una API persistente. |
| [validate_local.diagnose](../scripts/validate_local.py) | Diagnóstico HTTP con base propia y adaptadores geográficos sintéticos; aplica migraciones y elimina sus recursos. |

La API y el CLI actual comparten
[`_ejecutar_pipeline_optimizacion`](../app/services/optimizacion_service.py).
El legado no llama a ese pipeline: conserva preferencias entre ejecuciones y fases
históricas propias. No debe inferirse que todos los comportamientos documentados
para la API existen también en `app/main.py`. Los datasets legados no se distribuyen.

`create_app` carga configuración y crea el runner en su lifespan. Importar la API
construye el engine configurado, pero no crea tablas. El esquema normal se aplica
con Alembic; `auto_create_schema` es una opción explícita de desarrollo, desactivada
por defecto. El factory no sustituye por sí solo la configuración global de BD.

## 2. Componentes y fronteras

```mermaid
flowchart TD
    Cliente["Cliente HTTP de operador"] --> API["FastAPI: middleware y routers"]
    API --> Servicio["Servicios: CRUD y planificación"]
    Servicio --> ORM["SQLAlchemy: sesiones y modelos"]
    ORM --> PG["PostgreSQL"]
    Servicio --> Core["Core: datos, asignación semanal y motores diarios"]
    Servicio --> Geo["Geocodificador: Nominatim y Google opcional"]
    Servicio --> OSRM["Adaptador OSRM: matriz de tiempos"]
    Servicio --> PDF["Generador PDF: fpdf2 y fuentes locales"]
    OSRM -.->|matriz entregada por el servicio| Core
    Core -.->|rutas y métricas| Servicio
```

Las flechas continuas representan llamadas; las punteadas, el flujo de datos
orquestado por el servicio. OSRM no llama al core: su matriz se entrega como datos.
El solver diario no necesita conocer HTTP, el token de operador ni una sesión
SQLAlchemy. La demo sustituye proveedores geográficos, no el motor de planificación,
PostgreSQL o el generador de PDF.

| Frontera | Responsabilidad concreta |
| --- | --- |
| [Routers](../app/api/routers/optimizacion.py) | Rutas, dependencias, códigos HTTP y respuesta binaria. `lanzar_optimizacion` entrega el trabajo al runner sin consultar previamente la BD. |
| [Schemas](../app/schemas/usuario.py) | Contratos Pydantic: tipos, tamaños, horas, días y relaciones entre campos. No son las tablas SQL. |
| [Servicios CRUD](../app/services/usuario_service.py) | Consultas por proyecto, validación del estado final, cuotas, reemplazos y commits. `actualizar_usuario` combina datos guardados y cambios antes de escribir. |
| [Servicio de planificación](../app/services/optimizacion_service.py) | Traduce ORM a dataclasses, coordina semana/días, agrupa resultados, genera PDF y persiste JSON. |
| [Modelo del core](../app/core/data_model.py) | `GestorDatos`, `Usuario`, `VisitaSemanal`, `TareaDiaria`, `TrabajadorReal` y `TrabajadorVirtual`. |
| [Motores diarios](../app/core/optimizer.py) | `OptimizadorRutas` usa OR-Tools Routing; [SimuladorCoordinador](../app/core/coordinator_simulator.py) aplica una heurística propia. |
| [Asignación semanal](../app/core/weekly_assignment.py) | `PlanificadorAsignacionSemanal` usa CP-SAT para una asignación aproximada previa, cuando procede. |
| [Adaptadores](../app/core/osrm_api.py) | `MotorOSRM` transforma HTTP en una matriz validada; [Geocodificador](../app/utils/geocoder.py) resuelve direcciones; [crear_pdf_horarios](../app/utils/pdf_generator.py) transforma resultados en documento. |

Los servicios sí combinan persistencia y coordinación del caso de uso. No existe
una capa adicional de repositorios, un bus de eventos ni un sistema de trabajos
distribuido. Esta separación permite probar el core con datos sintéticos sin BD.

## 3. Modelo relacional y modelo de planificación

El esquema operativo tiene cinco tablas. El siguiente ER muestra claves y campos;
las longitudes y la nulabilidad completas se detallan en [API y datos](API_Y_DATOS.md).
Los tipos `timestamptz` describen PostgreSQL, no una zona horaria del horario de visitas.

```mermaid
erDiagram
    proyectos ||--o{ trabajadores : contiene
    proyectos ||--o{ usuarios : contiene
    usuarios ||--o{ visitas_usuario : programa
    proyectos ||--o{ planificaciones : conserva
    proyectos {
        varchar id PK "36; UUID generado en Python"
        varchar nombre "255"
        varchar sede_central "500"
        timestamptz creado_en
        timestamptz actualizado_en
    }
    trabajadores {
        varchar id PK "36"
        varchar proyecto_id FK "36; indice"
        varchar nombre "255"
        varchar turno_1_inicio "5"
        varchar turno_1_fin "5"
        varchar turno_2_inicio "5; nullable"
        varchar turno_2_fin "5; nullable"
    }
    usuarios {
        varchar id PK "36"
        varchar proyecto_id FK "36; indice"
        varchar nombre "255"
        varchar direccion "500"
        varchar restriccion "10"
        JSON trabajadores_fijos "nullable; nombres"
        JSON trabajadores_preferidos "nullable; nombres"
    }
    visitas_usuario {
        varchar id PK "36"
        varchar usuario_id FK "36; indice"
        varchar dia_semana "15"
        varchar hora "5"
        integer duracion_minutos
        integer flexibilidad_minutos
    }
    planificaciones {
        varchar id PK "36"
        varchar proyecto_id FK "36; indice"
        timestamptz creada_en
        JSON parametros
        JSON calendario
        JSON resumen
    }
```

Las cuatro FK incluyen `ON DELETE CASCADE`. El ORM añade `all, delete-orphan` a
las colecciones de proyecto y a `Usuario.visitas`. No hay FK desde las listas JSON
de usuarios hacia trabajadores. Eliminar un trabajador no elimina esas referencias
por nombre ni los usuarios; una referencia ausente puede dejar visitas pendientes.

Los identificadores persistidos son cadenas `VARCHAR(36)` con UUID4 generado en
Python, no columnas PostgreSQL `UUID`. El core utiliza otras identidades:

- `TrabajadorReal.nombre` se convierte en `id_real`; cada turno aporta un vehículo
  virtual con disponibilidad propia. Jornada partida no significa dos personas.
- `GestorDatos.generar_usuario_id` combina nombre y dirección; la visita añade día,
  hora, duración e índice. Estos identificadores no son los UUID del API.
- `obtener_tareas_del_dia` convierte el plan semanal en visitas concretas para un
  día. El horizonte es una semana abstracta de lunes a viernes, sin fechas de cita.

No hay unicidad de nombres ni resolución completa de homónimos. Los UUID de la BD
no eliminan colisiones de identidad del core. Esta es una frontera a evolucionar
antes de afirmar que el modelo admite duplicados arbitrarios sin ambigüedad.

## 4. Recorrido de POST /optimizar

```mermaid
sequenceDiagram
    participant C as Cliente
    participant A as API y runner
    participant H as Hilo del servicio
    participant B as PostgreSQL
    participant G as Adaptadores geográficos
    C->>A: POST /proyectos/id/optimizar
    A->>A: Autenticar, limitar cuerpo y validar parámetros
    A->>A: Reservar plaza o responder 429/503
    A->>H: Ejecutar trabajo admitido
    H->>H: Crear SessionLocal propia
    H->>B: Leer proyecto, contar y cargar entidades
    B-->>H: Datos operativos
    H->>G: Geocodificar y consultar matrices
    G-->>H: Coordenadas y tiempos
    H->>H: Resolver semana y días y agrupar resultados
    H->>H: Generar PDF temporal, leer bytes y retirarlo
    H->>B: Insertar planificación, commit y refresh
    B-->>H: Resultado persistido
    H->>H: Cerrar sesión y liberar plaza al terminar
    H-->>A: Bytes PDF y nombre
    A-->>C: 200 application/pdf
```

El orden anterior es el del camino correcto; los fallos pueden detenerlo antes:

1. [`SecurityMiddleware.__call__`](../app/security/middleware.py) rechaza peticiones
   no autorizadas o cuerpos inválidos antes del parseo de negocio. Pydantic valida
   el objeto de parámetros; enviar `{}` utiliza los valores predeterminados.
2. [`PlanningJobRunner.run_planning_job`](../app/security/planning_jobs.py) comprueba
   capacidad bajo un lock y envía al executor. El endpoint no abre una sesión de
   request ni ejecuta SQL síncrono antes de admitir el trabajo.
3. [`_execute_job`](../app/security/planning_jobs.py) crea la sesión dentro del hilo
   y la cierra en `finally`. `ejecutar_optimizacion` comprueba existencia del proyecto
   y `_construir_gestor_desde_bd` verifica tamaños antes de cargar entidades.
4. El pipeline geocodifica las direcciones de la semana y exige coordenadas de la
   sede. Separa visitas sin coordenadas y omite OSRM cuando el día no tiene válidas.
5. Si se pide continuidad en modo optimizador, aplica la asignación semanal previa.
   En modo coordinador, conserva entre días el trabajador de las visitas asignadas.
6. Para cada día calcula la matriz y el presupuesto extra restante por persona.
   Resuelve una fase normal y, si hay omitidas, otra de rescate: OR-Tools cambia
   costes; el coordinador cambia la aceptación de ventanas blandas en su búsqueda.
7. [`_puntuacion_plan_diario`](../app/services/optimizacion_service.py) conserva la
   mejor fase: más visitas; en empate, menos extra, desviación absoluta y viaje.
   Después acumula continuidad, horas extra, estadísticas y pendientes arrastradas.
8. `crear_pdf_horarios` produce el archivo temporal. Solo tras leerlo correctamente
   se llama a `_persistir_planificacion`; un error previo de PDF no guarda un plan.
9. `_persistir_planificacion` transforma dataclasses, tuplas, conjuntos y fechas a
   JSON; hace commit y refresh. Ante SQLAlchemyError intenta rollback y propaga error.
10. El router crea `Content-Disposition` con nombre ASCII y alternativa UTF-8 saneada.
    No se devuelve un JSON con ID de trabajo: la petición espera al PDF.

## 5. Concurrencia, sesiones y errores

El runner admite dos trabajos por proceso y no acumula peticiones esperando plaza.
Saturación produce 429; cierre del runner, 503; ambos incluyen `Retry-After`.
Los CRUD sincrónicos usan la dependencia [`get_db`](../app/db/session.py), que cierra
su sesión al terminar el request. El cálculo usa exclusivamente la sesión de su hilo.

`asyncio.shield` evita que cancelar la espera HTTP cancele el Future envuelto.
La plaza se libera mediante callback del Future real; la sesión permanece hasta
terminar el cálculo. Puede persistirse un resultado aunque el cliente ya no espere.
El shutdown impide admisiones y espera al executor sin bloquear el event loop.

No hay estado de trabajo consultable, clave de idempotencia, cola durable, límite
global entre réplicas ni cancelación forzada del solver. Un reintento puede producir
otra planificación; una conexión fallida no demuestra que no haya habido commit.

El router distingue `ProyectoNoEncontrado` (404), entrada inválida (422) y fallos
internos (500 genérico). Las excepciones inesperadas también pasan por el middleware.
Los parámetros SQL están ocultos; el tratamiento de logs no anonimiza las respuestas
de negocio, que necesitan contener los datos de las personas atendidas.

## 6. Adaptadores y recursos

[`Geocodificador.obtener_coordenadas`](../app/utils/geocoder.py) usa Nominatim con
limitación de llamadas y reintentos; Google Maps puede actuar de respaldo si existe
clave. La ejecución normal transmite direcciones a esos servicios. No hay un cache
persistente de coordenadas ni una garantía de resolver siempre una dirección.

[`MotorOSRM.calcular_matriz_tiempos`](../app/core/osrm_api.py) recibe pares
`(longitud, latitud)` y valida una matriz cuadrada de segundos finitos no negativos.
Rechaza `null`, pero admite duraciones de cero; tampoco acepta redirecciones HTTP.
Los motores redondean los viajes a minutos hacia arriba. El perfil solicitado no prepara por sí mismo el dataset
del servidor; su configuración y accesibilidad son responsabilidad del despliegue.

[`crear_pdf_horarios`](../app/utils/pdf_generator.py) usa fpdf2 y las fuentes de
`app/assets/fonts/`, resueltas desde el archivo del módulo. El PDF se entrega al
cliente; la BD guarda calendario/resumen JSON, no el binario ni una ruta recuperable.

## 7. Decisiones y límites que afectan a la arquitectura

| Decisión existente | Consecuencia y límite |
| --- | --- |
| Restricciones duras y costes blandos | El rescate conserva ventanas `hard`, fijos, continuidad solicitada y presupuesto; una visita puede quedar pendiente. No prueba optimalidad global. |
| Depósito ficticio | El solver no cuenta el desplazamiento inicial/final; el viaje entre visitas y entre turnos utilizados sí interviene. |
| Planificación diaria con coordinación semanal | Se arrastran pendientes, pero la autorización operativa para mover una cita a otro día no está modelada como flujo de aprobación. |
| JSON para resultados | Facilita conservar estructuras variables; no equivale a guardar todos los inputs, matrices, versiones y eventos necesarios para reproducir una ejecución histórica completa. |
| Token único de operador | Protege la instancia, pero no implementa autorización por organización aunque las consultas filtren por proyecto. |
| Cuotas verificadas por sesión | Limitan datos y construcción del modelo; no sustituyen exclusión transaccional entre procesos concurrentes ni pruebas de capacidad. |
| Alembic inicial | [`0001_initial`](../alembic/versions/0001_initial_schema.py) crea cinco tablas en una BD vacía; las bases previas requieren comparación y respaldo antes de adoptar la historia. |

Para verificar la lectura, comenzar por las entradas y `ejecutar_optimizacion`;
seguir el pipeline; después inspeccionar un motor y sus pruebas. Los casos
[`test_planning_pipeline`](../tests/test_planning_pipeline.py),
[`test_planning_admission`](../tests/test_planning_admission.py) y
[`test_migrations`](../tests/test_migrations.py) ofrecen ejemplos aislados de esas
fronteras. No se debe deducir cobertura total o capacidad productiva de su número.
