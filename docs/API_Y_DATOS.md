# API HTTP y modelo de datos

[Índice de documentación](README.md) · [Referencia técnica](REFERENCIA_TECNICA.md)

Referencia del contrato implementado por los [routers](../app/api/routers/proyectos.py),
[schemas Pydantic](../app/schemas/usuario.py) y servicios del repositorio.
El recorrido interno está en [Arquitectura](ARQUITECTURA.md); instalación y secretos
se preparan siguiendo el [README](../README.es.md), sin copiar credenciales a ejemplos.

## 1. Acceso, formatos y protecciones comunes

La API utiliza JSON para las operaciones de datos y PDF como respuesta de
planificación. Solo `GET /` es salud pública: devuelve `status: "ok"` y el nombre
del servicio, sin comprobar PostgreSQL, tablas o proveedores externos.

Las demás rutas requieren `Authorization: Bearer $OPTIMIS_API_TOKEN`, incluidas
`/docs`, `/redoc` y `/openapi.json` si `OPTIMIS_DOCS_ENABLED=true`. La documentación
está desactivada por defecto. El mismo token opera sobre **todos los proyectos**;
no identifica un usuario ni concede permisos específicos por organización.

[`authorized`](../app/security/auth.py) exige una sola cabecera Authorization y
compara la credencial con `hmac.compare_digest`. No acepta cookies, Basic ni token
en query string. La configuración requiere token y `DATABASE_URL` explícitos.
El token configurado es URL-safe de 43–128 caracteres y al menos ocho distintos.

| Control transversal | Comportamiento |
| --- | --- |
| Cuerpo JSON | POST/PUT requieren `application/json` o un tipo con sufijo `+json`; no se admite compresión distinta de `identity`. |
| Tamaño | 1 MiB por defecto; `OPTIMIS_MAX_BODY_BYTES` permite 1 byte–16 MiB. Se comprueba Content-Length y también los bytes fragmentados. |
| Plazo de recepción | 15 segundos para recibir el cuerpo completo; no es un timeout total del cálculo. |
| Hosts | Por defecto `localhost,127.0.0.1`; `OPTIMIS_ALLOWED_HOSTS` exige nombres explícitos. |
| CORS | Sin orígenes por defecto. Lista explícita, sin cookies; GET/POST/PUT/DELETE y cabeceras Authorization/Content-Type. El preflight permitido no consulta datos ni necesita token. |
| Respuesta | El middleware añade `Cache-Control: no-store`, `nosniff`, `X-Frame-Options: DENY` y `Referrer-Policy: no-referrer` a las respuestas que lo atraviesan. |
| Validación | Hasta 20 errores con `loc`, `type` y mensaje genérico, sin devolver el valor de entrada ni contexto Pydantic. |

Fuente: [`SecurityMiddleware.__call__`](../app/security/middleware.py),
[`Settings`](../app/config.py) y [`create_app`](../app/api/app.py).
Los campos extra se ignoran: no se ha configurado `extra="forbid"`. Tampoco se
activa modo `strict`; los límites se aplican tras la conversión que admita Pydantic.
No hay PATCH HTTP publicado; la actualización parcial existente utiliza PUT.
HEAD tampoco tiene ruta de salud propia. Los middlewares exteriores de Host/CORS
pueden responder con texto; no todos los errores transversales son objetos JSON.

## 2. Rutas disponibles

`{p}`, `{t}` y `{u}` son identificadores de proyecto, trabajador y usuario. Se
reciben como `str`: aunque los IDs generados son UUID4, no se valida su formato
UUID en el path. Un trabajador/usuario se busca por su ID y el proyecto indicado.

| Método y ruta | Entrada | Éxito | Errores de negocio relevantes |
| --- | --- | --- | --- |
| `POST /proyectos/` | `ProyectoCreate` | 201 `ProyectoRead` | 422 |
| `GET /proyectos/` | Paginación | 200 array `ProyectoRead` | 422 |
| `GET /proyectos/{p}` | ID | 200 `ProyectoRead` | 404 |
| `POST /proyectos/{p}/trabajadores/` | `TrabajadorCreate` | 201 `TrabajadorRead` | 404, 422 |
| `POST /proyectos/{p}/trabajadores/bulk` | Array de creación; `reemplazar=false` | 201 array `TrabajadorRead` | 404, 422 |
| `GET /proyectos/{p}/trabajadores/` | Paginación | 200 array `TrabajadorRead` | 404, 422 |
| `PUT /proyectos/{p}/trabajadores/{t}` | `TrabajadorUpdate` | 200 `TrabajadorRead` | 404, 422 |
| `DELETE /proyectos/{p}/trabajadores/{t}` | IDs | 204 sin cuerpo | 404 |
| `POST /proyectos/{p}/usuarios/` | `UsuarioCreate`, con visitas | 201 `UsuarioRead` | 404, 422 |
| `POST /proyectos/{p}/usuarios/bulk` | Array de creación; `reemplazar=false` | 201 array `UsuarioRead` | 404, 422 |
| `GET /proyectos/{p}/usuarios/` | Paginación | 200 array `UsuarioRead` | 404, 422 |
| `PUT /proyectos/{p}/usuarios/{u}` | `UsuarioUpdate` | 200 `UsuarioRead` | 404, 422 |
| `DELETE /proyectos/{p}/usuarios/{u}` | IDs | 204 sin cuerpo; elimina sus visitas | 404 |
| `POST /proyectos/{p}/optimizar` | Objeto `ParametrosOptimizacionRequest` | 200 `application/pdf` | 404, 422, 429, 500, 503 |
| `GET /proyectos/{p}/planificaciones` | Paginación | 200 array `PlanificacionRead` | 404, 422 |

Todas las rutas de negocio pueden además recibir los errores transversales del
apartado 7. Usar las barras finales mostradas: FastAPI puede responder con 307 para
redirigir a la forma canónica. No hay rutas para modificar/eliminar proyectos,
consultar individualmente un trabajador/usuario por GET, gestionar visitas por
separado, consultar un job o descargar un PDF histórico por ID.

### Paginación y cargas masivas

Los cuatro listados aceptan `limit=50` (1–100) y `offset=0` (entero ≥0). Devuelven
arrays, sin envoltorio `total`, cursor ni enlaces a páginas. Los usuarios incluyen
sus visitas completas, no otra página de visitas. Orden:

- Proyectos: `creado_en` descendente y `id` ascendente.
- Trabajadores y usuarios: nombre e ID ascendentes.
- Planificaciones: `creada_en` e ID descendentes.

El desempate es estable, pero cambios concurrentes pueden desplazar una página
con offset. Los bulk reciben un **array JSON**, no `{ "lista": [...] }`, con hasta
100 elementos. `reemplazar` es booleano de query: añade por defecto y, si es true,
sustituye todo el recurso del proyecto. `[]` es válido y con `reemplazar=true`
lo vacía; el bulk de usuarios retira también sus visitas anteriores.

## 3. Campos de entrada y actualización

### Proyecto

[`ProyectoCreate`](../app/schemas/proyecto.py): `nombre` obligatorio de 1–255
caracteres y `sede_central` obligatoria de 1–500. La sede se geocodifica al
planificar; crear el proyecto no comprueba que la dirección pueda resolverse.
`ProyectoRead` añade `id`, `creado_en` y `actualizado_en`.

### Trabajador

| Campo | Creación | Regla |
| --- | --- | --- |
| `nombre` | Obligatorio | 1–255 caracteres. |
| `turno_1_inicio` | Obligatorio | `HH:MM`, 00:00–23:59. |
| `turno_1_fin` | Obligatorio | `HH:MM`, hasta 24:00 inclusive. |
| `turno_2_inicio`, `turno_2_fin` | Opcionales, null por defecto | Ambos o ninguno; mismos formatos. |

[`TrabajadorCreate.validar_turnos`](../app/schemas/trabajador.py) exige duración
positiva, mismo día y segundo turno posterior o adyacente al primero. No admite
turnos nocturnos que crucen medianoche. `TrabajadorRead` añade `id` y `proyecto_id`.
No tiene timestamps. No se garantiza unicidad del nombre.

### Usuario y visitas

| Campo | Creación | Regla |
| --- | --- | --- |
| `nombre` | Obligatorio | 1–255 caracteres. |
| `direccion` | Obligatorio | 1–500 caracteres. |
| `restriccion` | `none` | `hard`, `medium` o `none`; entrada de hasta 10 caracteres; normaliza mayúsculas y espacios exteriores. |
| `trabajadores_fijos` | null | Hasta 50 nombres, cada uno de 1–255 caracteres. |
| `trabajadores_preferidos` | null | Hasta 50 nombres, cada uno de 1–255 caracteres. |
| `visitas` | Obligatorio | Array de 1–50 objetos `VisitaCreate`. |

`hard` exige lista no vacía de fijos. Una lista de fijos siempre restringe la
asignación, incluso con otro valor de `restriccion`. Ese campo también afecta a
las ventanas temporales y costes del motor; no describe únicamente preferencias
de trabajador. Las referencias son **nombres**, no UUID ni FK; el schema no
comprueba su existencia. Un nombre fijo inexistente puede dejar la visita pendiente.

| Campo de `VisitaCreate` | Regla |
| --- | --- |
| `dia_semana` | `lunes`, `martes`, `miercoles`, `jueves`, `viernes`; normaliza espacios exteriores y mayúsculas; máximo 15 caracteres de entrada. |
| `hora` | `HH:MM`, 00:00–23:59. |
| `duracion_minutos` | Entero de 1–1440. |
| `flexibilidad_minutos` | Entero de 0–1440; 30 por defecto. |

La validación exige que el inicio más temprano permitido más la duración quepa
en el día. No prueba que haya un trabajador disponible. No hay fecha de visita,
zona horaria, calendario festivo ni fines de semana en este contrato.
`UsuarioRead` añade `id`, `proyecto_id` y visitas con `id`/`usuario_id`.

### Semántica de PUT

Todos los campos de `TrabajadorUpdate` y `UsuarioUpdate` son opcionales. Un campo
omitido o `null` conserva su valor (`exclude_none=True`); `{}` no cambia datos.
El servicio combina cambios y estado guardado y valida el resultado antes de mutar.
No se puede quitar un segundo turno enviando null. Las listas de trabajadores
pueden vaciarse con `[]` si la restricción final sigue siendo válida; null no las borra.

Si se envía `visitas`, sustituye todo el plan semanal y genera nuevos IDs de visita.
No es una modificación por ID ni admite `visitas: []`. Se comprueba el total final
del proyecto antes de borrar las visitas anteriores. Eliminar un trabajador no
actualiza automáticamente los nombres guardados en las listas JSON de usuarios.

Fuente: [`actualizar_trabajador`](../app/services/trabajador_service.py) y
[`actualizar_usuario`](../app/services/usuario_service.py).

## 4. Parámetros de planificación y cuotas

El objeto JSON es obligatorio; `{}` usa estos valores:

| Campo | Predeterminado | Contrato |
| --- | --- | --- |
| `modo_planificacion` | `coordinador` | `coordinador` u `optimizador`, sin normalización de mayúsculas. |
| `modo_ruta` | `walking` | `walking` o `driving`. |
| `continuidad_activa` | false | Mismo trabajador real para las visitas atendidas del usuario durante la semana. |
| `balancear_carga_semanal` | true | Se aplica a la asignación global de optimizador con continuidad activa. |
| `tiempo_espera_max_minutos` | 120 | Entero 0–1440; espera entre visitas del mismo turno tras descontar viaje. No limita primera visita ni pausa entre turnos. |
| `tiempo_extra_semanal_max_minutos` | 30 | Entero 0–1440 por trabajador real; presupuesto compartido entre días y turnos. |

No se expone el tiempo de búsqueda del solver como parámetro HTTP. El rescate
conserva restricciones duras y presupuesto; no garantiza atender todas las visitas.
Proyecto inexistente produce 404; ausencia de trabajadores/usuarios o exceso de
cuotas, 422. Los fallos de proveedores o persistencia producen un 500 genérico.

| Cota | Máximo |
| --- | --- |
| Trabajadores por proyecto | 50 |
| Usuarios por proyecto | 500 |
| Visitas por proyecto | 2000 |
| Visitas por usuario / referencias por lista | 50 / 50 |
| Elementos de bulk / página de listado | 100 / 100 |
| Planificaciones simultáneas | 2 por proceso, sin cola de espera |

Fuente: [`limits.py`](../app/security/limits.py). Las cuotas se comprueban antes de
crear/reemplazar y nuevamente antes de construir el modelo desde BD. No son cuotas
transaccionales multiproceso. Una petición puede encontrar primero el límite de
bytes (413), antes que el de elementos o datos (422).

## 5. Respuestas: documento frente a historial

`POST /optimizar` espera al trabajo y devuelve bytes PDF con `Content-Disposition:
attachment`, nombre ASCII saneado y alternativa UTF-8 mediante `filename*`. El
nombre conserva la extensión `.pdf`, elimina controles y separadores peligrosos
y se limita a 180 bytes. Las [pruebas de descarga](../tests/test_download_headers.py)
cubren Unicode y nombres largos.

La respuesta no devuelve JSON, ID de job ni `Location`. El servicio genera el PDF,
lee sus bytes, retira el temporal y después persiste el resultado. No hay un archivo
PDF guardado en la tabla de planes.

Cada elemento de `GET /planificaciones` tiene `id`, `proyecto_id`, `creada_en` y:

| Campo JSON | Contenido implementado |
| --- | --- |
| `parametros` | Los seis parámetros de la petición, incluidos sus valores predeterminados. |
| `calendario` | Objeto por nombre de trabajador y día; cada valor es texto de agenda o «Día Libre / Sin asignaciones». |
| `resumen` | Datos agregados y detalle parcial que también alimentan el PDF. Su schema de salida es `Dict[str, Any]`. |

Claves principales del resumen producido por
[`_ejecutar_pipeline_optimizacion`](../app/services/optimizacion_service.py):

| Claves | Significado |
| --- | --- |
| `fecha`, `modo_planificacion`, `descripcion_modo` | Fecha del proceso como texto `dd/MM/YYYY` y modo usado. |
| `total_usuarios`, `total_trabajadores` | Entidades cargadas en el core. |
| `resumen_dias` | Por día: `total`, `asignadas`, `sin_coord`, `omitidas`, `geo_fallos`, `rescatadas`. |
| `arrastres`, `rescate_info` | Registro de arrastres y pendientes al finalizar. |
| `horas_extra` | Minutos por trabajador y día. |
| `sin_coord`, `usuarios_sin_visita` | Usuarios con dirección no resuelta o sin visitas realizadas. |
| `stats_usuarios`, `stats_trabajadores` | Visitas, tiempos, desviaciones, trabajadores, días y turnos utilizados. |
| `visitas_planificadas_usuario`, `minutos_planificados_usuario`, `restricciones_usuarios` | Referencias al plan solicitado y sus restricciones. |
| `metricas_comerciales` | `totales`, `medias`, `detalle_trabajadores`, `nota`; cocientes de tiempos del modelo, no ahorro comercial medido. |

Dataclasses, tuplas y conjuntos se serializan a objetos/arrays; objetos date/datetime
a ISO. El texto `resumen.fecha` mantiene el formato indicado arriba.
Los días pueden incluir visitas arrastradas: no sumar sus totales como si fueran
visitas únicas distintas. El resumen no conserva todos los inputs y matrices para
reproducir históricamente el cálculo. Borrar usuarios no anonimiza planes previos.

## 6. Persistencia relacional

El [ER](ARQUITECTURA.md) y los [modelos](../app/db/models/__init__.py) definen:

| Tabla | Columnas y tipos SQL; todas no nulas salvo indicación |
| --- | --- |
| `proyectos` | `id VARCHAR(36)` PK; `nombre VARCHAR(255)`; `sede_central VARCHAR(500)`; `creado_en`, `actualizado_en TIMESTAMP WITH TIME ZONE`. |
| `trabajadores` | `id VARCHAR(36)` PK; `proyecto_id VARCHAR(36)` FK; `nombre VARCHAR(255)`; cuatro horas `VARCHAR(5)`, segundo inicio/fin nullable. |
| `usuarios` | `id VARCHAR(36)` PK; `proyecto_id VARCHAR(36)` FK; `nombre VARCHAR(255)`; `direccion VARCHAR(500)`; `restriccion VARCHAR(10)`; `trabajadores_fijos`, `trabajadores_preferidos JSON` nullable. |
| `visitas_usuario` | `id VARCHAR(36)` PK; `usuario_id VARCHAR(36)` FK; `dia_semana VARCHAR(15)`; `hora VARCHAR(5)`; duración y flexibilidad `INTEGER`. |
| `planificaciones` | `id VARCHAR(36)` PK; `proyecto_id VARCHAR(36)` FK; `creada_en TIMESTAMP WITH TIME ZONE`; `parametros`, `calendario`, `resumen JSON`. |
| `alembic_version` | Tabla técnica de Alembic; revisión instalada, no entidad expuesta por la API. |

Las cuatro FK están indexadas y usan `ON DELETE CASCADE`; las listas JSON no tienen
FK. UUID4 se genera en Python; no hay tipo UUID nativo ni unicidad de nombres.
Los timestamps tienen default SQL `now()`. `actualizado_en` incorpora `onupdate`
de SQLAlchemy, no un trigger ni un reloj agregado de los cambios en hijos.
Los valores de negocio `none`/flexibilidad 30 son defaults Python, no defaults SQL.
Rangos y horarios se validan en aplicación; no hay CHECK SQL equivalentes para ellos.

## 7. Estados de error y efectos de reintentar

| Estado | Situación |
| --- | --- |
| 400 | Host no permitido o Content-Length inválido; preflight CORS rechazado. |
| 401 | Credencial ausente, incorrecta o duplicada; incluye `WWW-Authenticate: Bearer`. |
| 404 | Recurso inexistente o trabajador/usuario fuera del proyecto indicado. |
| 405 | Método sin ruta publicada. |
| 408 | Plazo de recepción del cuerpo superado. |
| 413 | Bytes de petición por encima del máximo. |
| 415 | Tipo de contenido o compresión no admitidos. |
| 422 | Schema, query, estado final o cuota inválidos. |
| 429 | Dos planificaciones activas; `Retry-After: 1`. |
| 500 | Error interno/proveedor/persistencia; respuesta y logs tratados sin detalles sensibles. |
| 503 | Runner cerrándose; `Retry-After: 1`. |

El orden de middleware, parseo y negocio determina qué error aparece primero.
No hay idempotencia: repetir POST crea otra entidad o planificación. Desconectar
HTTP no cancela el cálculo ni impide su commit; ante una respuesta perdida conviene
consultar el historial antes de repetir. No se ofrece descarga histórica del PDF.

## 8. Ejemplos sintéticos de formato

Estos ejemplos documentan el contrato; no son la demo aislada. Usar una instancia
de desarrollo propia, un token ya cargado en el entorno y los IDs de las respuestas.
Las etiquetas de sede/dirección son ficticias: no ejecutar su planificación contra
geocodificadores externos. Para ejecutar todo el recorrido, usar [la demo](DEMOSTRACION.md).

```bash
OPTIMIS_BASE_URL=http://127.0.0.1:8000
curl --fail-with-body -X POST "$OPTIMIS_BASE_URL/proyectos/" \
  -H "Authorization: Bearer $OPTIMIS_API_TOKEN" -H 'Content-Type: application/json' \
  --data '{"nombre":"PROYECTO_DEMO","sede_central":"SEDE_DEMO"}'
# Asignar PROYECTO_ID al id devuelto; no es el nombre del proyecto.
curl --fail-with-body -X POST "$OPTIMIS_BASE_URL/proyectos/$PROYECTO_ID/trabajadores/" \
  -H "Authorization: Bearer $OPTIMIS_API_TOKEN" -H 'Content-Type: application/json' \
  --data '{"nombre":"TRABAJADOR_DEMO","turno_1_inicio":"08:00","turno_1_fin":"14:00"}'
curl --fail-with-body -X POST "$OPTIMIS_BASE_URL/proyectos/$PROYECTO_ID/usuarios/" \
  -H "Authorization: Bearer $OPTIMIS_API_TOKEN" -H 'Content-Type: application/json' \
  --data '{"nombre":"USUARIO_DEMO","direccion":"DIRECCION_DEMO","restriccion":"hard","trabajadores_fijos":["TRABAJADOR_DEMO"],"visitas":[{"dia_semana":"lunes","hora":"09:00","duracion_minutos":30,"flexibilidad_minutos":0}]}'
curl --fail-with-body "$OPTIMIS_BASE_URL/proyectos/$PROYECTO_ID/usuarios/?limit=10&offset=0" \
  -H "Authorization: Bearer $OPTIMIS_API_TOKEN"
```

Ejemplo de cuerpo de planificación para un proyecto preparado con proveedores
geográficos controlados; el endpoint es `POST /proyectos/{p}/optimizar`:

```json
{"modo_planificacion":"optimizador","modo_ruta":"walking","continuidad_activa":true,"balancear_carga_semanal":true,"tiempo_espera_max_minutos":120,"tiempo_extra_semanal_max_minutos":30}
```

Para consultar un resultado ya generado:

```bash
curl --fail-with-body "$OPTIMIS_BASE_URL/proyectos/$PROYECTO_ID/planificaciones?limit=10&offset=0" \
  -H "Authorization: Bearer $OPTIMIS_API_TOKEN"
```

Las pruebas [`test_input_contracts`](../tests/test_input_contracts.py),
[`test_resource_limits`](../tests/test_resource_limits.py),
[`test_api_security`](../tests/test_api_security.py) y
[`test_planning_persistence`](../tests/test_planning_persistence.py) permiten
contrastar estos contratos con casos sintéticos sin recurrir a datos históricos.
