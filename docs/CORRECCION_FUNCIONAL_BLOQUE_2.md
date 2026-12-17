# Optimis: corrección funcional — bloque 2

Fecha: 17 de diciembre de 2026. Base: copia de trabajo `optimis/arranque-local`,
con los commits y cambios originales conservados durante el bloque 1.

Este informe conserva el resultado de esa etapa. Los controles de acceso y la
configuración actual están en [Seguridad — bloque 3](SEGURIDAD_BLOQUE_3.md).

## Resultado

Se han corregido las cuatro reproducciones iniciales del planificador, el error
al persistir planes parciales, las cabeceras de descarga Unicode y el desbordamiento
de la agenda PDF. Las pruebas del diagnóstico son ahora regresiones ordinarias.

La batería consolidada tiene **89 pruebas correctas**, sin errores, omisiones ni
fallos esperados. La validación por HTTP y PostgreSQL tiene **27 comprobaciones
correctas**, sin incidencias y con limpieza completada. No se utilizaron los
datasets históricos ni la configuración de la carpeta original.

## 1. Contrato de planificación

Ambos motores conservan estas reglas durante la fase normal y el rescate:

| Regla | Comportamiento |
| --- | --- |
| Ventana `hard` | El inicio debe estar dentro de la hora deseada ± flexibilidad |
| Trabajadores fijos | La visita se asigna a una persona de esa lista o queda pendiente |
| Continuidad activa | Las visitas atendidas del usuario comparten trabajador real; pueden usar sus distintos turnos |
| Fijos y bloqueo de continuidad | Se intersectan; una incompatibilidad no autoriza a saltarse una de las condiciones |
| Horas extra | Los turnos comparten el presupuesto restante de su trabajador; el servicio descuenta lo utilizado cada día del máximo semanal |
| Agenda real | No se solapan servicios; entre turnos usados consecutivos debe caber el desplazamiento |
| Espera máxima | Tiempo sin actividad tras el viaje entre visitas del mismo turno; no limita la primera visita ni la pausa entre turnos |
| Horizonte diario | Los servicios deben terminar dentro del día; el coordinador también respeta el horizonte configurado |

El rescate conserva los límites duros y cambia costes o preferencias blandas. Ya
no concede automáticamente 240 minutos extra ni elimina los fijos el viernes.
Una visita que sigue sin encajar permanece identificada como pendiente.

El motor admite, por compatibilidad, `ignorar_quien`, pero ese parámetro no elimina
listas de trabajadores fijos. El bloqueo individual se exige cuando la continuidad
está activada. Cuando se invoca directamente un motor sin presupuesto explícito,
se mantiene el valor previo de 30 minutos; la API siempre entrega el presupuesto
semanal restante calculado para cada trabajador.

Se conserva el arrastre de visitas pendientes a otros días previsto por el proyecto,
con su día original indicado. No se ha añadido una política nueva de citas o de
autorización del cambio de día: esa regla de negocio deberá acordarse antes de
utilizar la planificación operativamente.

## 2. Cambios del motor y del pipeline

| Incidencia | Corrección y regresión |
| --- | --- |
| OPT-01: continuidad ligada al turno virtual | OR-Tools vincula las visitas activas al trabajador real. Una visita imposible puede omitirse sin perder otra factible del mismo usuario |
| OPT-02: rescate excedía el presupuesto | Ambos motores comparten el límite entre turnos; el pipeline lo descuenta entre días y comprueba que el resultado no lo supere |
| OPT-03: coordinador retrasaba ventanas `hard` | Se conserva su límite incluso en la segunda búsqueda y en rescate |
| OPT-04: servicios simultáneos de una persona | Se enlazan las agendas de sus turnos, incluyendo el tiempo entre el último domicilio y el primero del siguiente turno utilizado |
| Rescate que empeora una solución | El pipeline conserva la mejor fase: más visitas; en empate, menos extra, desviación absoluta y desplazamiento, en ese orden |
| Todas las direcciones del día sin coordenadas | El resumen conserva el día, sus visitas y su estado no asignado, sin consultar OSRM con una lista vacía |

Los desplazamientos entre turnos se incluyen en las métricas con el mismo formato
que los demás tramos y `entre_turnos=True`. La pausa puede absorber el trayecto;
no se convierte automáticamente todo ese tiempo en horas extra.

El objetivo de OR-Tools conserva los costes por ruta anteriores. La transición
entre turnos condiciona la factibilidad y se contabiliza, pero todavía no tiene un
coste propio dentro del objetivo de búsqueda. Las pruebas acreditan las restricciones
de sus casos, no optimalidad global ni un porcentaje de ahorro comercial.

El balanceo semanal pertenece a la fase de asignación global de `optimizador` con
continuidad activa. Esa fase es aproximada: no garantiza por sí sola que todas sus
visitas puedan encajar en una ruta. El simulador de coordinador continúa siendo una
heurística determinista, con el mismo contrato duro, y no una medición de rendimiento
de coordinadores humanos. Se han aclarado estas condiciones en OpenAPI y README.

## 3. Persistencia y contratos de entrada

El resumen persistible transforma recursivamente dataclasses de visitas pendientes,
listas, tuplas y conjuntos a estructuras JSON. Conserva los objetos originales en
memoria. Si la escritura falla, se ejecuta rollback y se devuelve un error controlado;
una prueba de integridad real en SQLite comprueba que la sesión puede guardar otra
planificación después de ese fallo.

Se probaron por HTTP tres resultados que antes eran problemáticos:

- Una visita asignada y otra dirección sin coordenadas.
- Todas las visitas sin coordenadas.
- Una visita con un trabajador fijo inexistente, que permanece pendiente hasta el
  final de la semana sin reasignarse a otra persona.

Los tres devuelven un PDF y pueden consultarse en el historial de PostgreSQL.

Las entradas de la API rechazan horas imposibles, turnos invertidos, incompletos o
solapados y visitas cuya duración no puede caber en el día considerando su
flexibilidad. `24:00` se admite únicamente como final de turno. Días y restricciones
se normalizan antes de guardarse.

Las actualizaciones parciales se validan contra el estado guardado antes de
modificarlo. Un cambio inválido devuelve 422; un recurso inexistente conserva su
404. Se mantiene la semántica anterior de `None = no cambiar`. También se corrigió
el reemplazo de visitas: el constructor recibe los modelos adecuados en lugar de
diccionarios y la lectura posterior devuelve el nuevo plan.

## 4. OSRM y PDF

El adaptador OSRM valida coordenadas, respuesta JSON, `code=Ok`, matriz cuadrada y
duraciones numéricas finitas no negativas. Rechaza nulos, booleanos, filas incompletas
y valores que no caben de forma segura en el cálculo temporal int64. Una ruta
imposible no se sustituye por un desplazamiento de cero minutos. Estas pruebas
sustituyen HTTP; no se ha consultado un servidor público de rutas.

La descarga utiliza un nombre ASCII de respaldo y `filename*` UTF-8. Elimina
controles y separadores peligrosos, conserva `.pdf` y limita el nombre a 180 bytes.
El nombre de proyecto con emoji se comprobó también en la petición HTTP real.

La agenda mide las líneas envueltas con la fuente real y continúa en nuevas páginas,
repitiendo nombre y días. Sus regresiones comprueban texto completo, nombres largos,
acentos, 95 líneas, una palabra de 1.200 caracteres y límites físicos de cajas y texto.
Se corrigió además una leyenda de asistencia con cifras fijas: ahora usa el porcentaje
y los minutos calculados de esa planificación.

Se conservan las abreviaciones preexistentes de nombres/direcciones en tablas del
resumen. La corrección de conservación completa corresponde a la agenda; no se ha
rediseñado el resto de las tablas.

## 5. Evidencias y repetición

Entorno: macOS arm64, Python 3.13.2 y dependencias de `constraints-validated.txt`;
PostgreSQL 18.7 para la validación HTTP. No se ha comprobado otra plataforma.

| Comprobación | Resultado observado |
| --- | --- |
| Batería consolidada `unittest` | 89 correctas en 30,349 s; sin `expectedFailure`, skips ni errores |
| API HTTP + PostgreSQL | 27 comprobaciones correctas en 61,86 s; cinco planes persistidos |
| PDF de cada modo, caso base | Cuatro páginas; dos visitas y 60 minutos de servicio persistidos por modo |
| Duración de petición del caso base | Coordinador 0,07 s; optimizador 60,08 s con el límite de búsqueda original |
| Aislamiento HTTP | Geocoder sintético y servidor OSRM local; FastAPI, motores, PostgreSQL y PDF reales |

Desde la raíz, con el entorno y las fuentes tipográficas preparados según README:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -v
```

Para repetir HTTP, utilizar una instancia PostgreSQL de desarrollo en loopback,
un usuario con permisos para crear/borrar bases y los puertos 18083 y 5001 libres:

```bash
export PGHOST=127.0.0.1
export PGPORT=5432
export PGUSER=optimis_validacion
printf 'Contraseña PostgreSQL de validación: '
read -rs PGPASSWORD
printf '\n'
export PGPASSWORD
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/validate_local.py --log-dir .local-validation/nueva-validacion
unset PGPASSWORD
```

El script no lee `.env` ni CSV. Crea y borra su propia base con nombre aleatorio,
detiene sus servicios y exige un directorio de resultados nuevo o vacío. Cualquier
regresión de los casos comprobados produce un resultado fallido; revisar siempre
`summary.json` y `cleanup`.

Evidencias locales ignoradas en Git:

- `.local-validation/logs/block2-unittest-final.log`
- `.local-validation/block2-http-functional/summary.json`
- `.local-validation/block2-http-functional/api.log`
- `.local-validation/block2-http-functional/coordinador.pdf`
- `.local-validation/block2-http-functional/optimizador.pdf`
- `.local-validation/logs/block2-final-integrity.json`

## 6. Límites y siguiente bloque

Este bloque corrige el comportamiento comprobado; todavía no acredita un despliegue
operativo. Quedan la autenticación y CORS, la revisión de los datos históricos y
secretos, migraciones reales, distribución reproducible de fuentes, gestión de
trabajos/concurrencia y pruebas de capacidad con cargas sintéticas mayores. Las
referencias a trabajadores y la identidad de usuarios aún dependen de nombres y
direcciones en el modelo del optimizador; no se ha migrado esa identidad a UUID.

La carpeta original no se modifica. Los cambios permanecen en la copia de trabajo
local; no se han creado commits ni publicado en GitHub. El siguiente paso es el
bloque 3 de seguridad, antes de preparar automatización, publicación y documentación
completa del proyecto.
