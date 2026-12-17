# Optimis: arranque y diagnóstico — bloque 1

Fecha: 17 de diciembre de 2026. Alcance: establecer la versión de referencia,
arrancar la API y comprobar el flujo principal con datos sintéticos. No se han
corregido todavía los defectos del planificador ni publicado cambios en GitHub.

Este informe conserva el estado inicial. Las correcciones posteriores y su
validación están en [Corrección funcional — bloque 2](CORRECCION_FUNCIONAL_BLOQUE_2.md).
La configuración de arranque y acceso actual se describe en [Seguridad — bloque 3](SEGURIDAD_BLOQUE_3.md).

## Resultado

La copia local contiene trabajo posterior al repositorio remoto y es la base
correcta para continuar. La API arranca con PostgreSQL, permite gestionar proyectos,
trabajadores y visitas, y genera y persiste una planificación PDF con ambos modos.

Esto no acredita que cualquier planificación sea válida: se han reproducido cuatro
incumplimientos de restricciones del motor y un error HTTP 500 al guardar resultados
parciales. Son el punto de partida del bloque 2.

## 1. Qué versión se ha comprobado

| Referencia | Estado observado al comenzar |
| --- | --- |
| GitHub `main` | `0cdabf8`: versión antigua por línea de comandos |
| GitHub `from_chatgpt` | `e7ab023`: versión web con FastAPI, SQLAlchemy y Alembic |
| Original local, rama `desoptimis` | `0f30709`: tres commits posteriores a `from_chatgpt`, más cambios sin commit |
| Copia de trabajo de este diagnóstico | Rama local `optimis/arranque-local`, basada en `0f30709` y con los cambios locales originales incorporados |

Los tres commits pendientes eran `90d04ef`, `d333c07` y `0f30709`. El original tenía
siete archivos versionados modificados y dos nuevos: el simulador de coordinador
y sus pruebas. Entre sus novedades están el modo coordinador como valor por defecto,
la ejecución con CSV y las métricas comerciales.

Se han conservado los cambios en una copia separada. No se ha modificado la carpeta
original, leído ni copiado su `.env`, ni ejecutado el programa contra sus bases de
datos o sus CSV. Los hashes de los nueve archivos originales copiados se registraron
localmente para comprobar que la fuente permanece intacta. Las fuentes tipográficas
ignoradas en Git se copiaron como recursos locales para probar el PDF.

## 2. Entorno observado

| Componente | Versión comprobada |
| --- | --- |
| Plataforma | macOS arm64 |
| Python | 3.13.2, entorno virtual propio |
| PostgreSQL | 18.7, instancia local de validación |
| FastAPI / Uvicorn | 0.168.2 / 0.58.0 |
| SQLAlchemy / psycopg2-binary | 2.1.10 / 2.9.13 |
| Alembic | 1.20.1 |
| Pydantic | 2.14.4 |
| OR-Tools | 9.15.6755 |
| fpdf2 / pypdf | 2.9.0 / 7.4.1 |

La instalación de `requirements.txt` se completó y `pip check` no detectó
dependencias incompatibles declaradas. Los rangos abiertos permiten resolver versiones
distintas en otra fecha. `constraints-validated.txt` registra esta instalación;
no se ha probado aún una matriz de sistemas operativos o versiones de Python.

### Ajuste necesario para arrancar

Debe indicarse el driver instalado en `DATABASE_URL`:

```env
DATABASE_URL=postgresql+psycopg2://usuario:password@127.0.0.1:5432/optimis
```

Con las dependencias resueltas en este diagnóstico, la URL anterior `postgresql://`
fallaba con `ModuleNotFoundError: No module named 'psycopg'`. SQLAlchemy 2.1 cambió el
driver predeterminado a psycopg 3, mientras que el manifiesto declara psycopg2.
Se resolvió con configuración explícita, sin modificar el código de ejecución.
Referencia: [migración oficial de SQLAlchemy 2.1](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html#the-psycopg-dialect-is-now-the-default-for-postgresql).

## 3. Comprobaciones ejecutadas

### Pruebas unitarias

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```

| Grupo | Resultado |
| --- | --- |
| Pruebas existentes del simulador | 6 correctas |
| Pruebas existentes de métricas | 2 correctas |
| Casos factibles añadidos para el motor | 2 correctos |
| Invariantes añadidas para defectos conocidos | 4 fallos esperados |
| Total | 14 casos en 6,007 s: 10 correctos y 4 `expectedFailure` |

Los cuatro fallos esperados expresan el comportamiento deseado, no validan el
comportamiento defectuoso. El código de salida de unittest es cero por ese marcado;
no significa que se hayan resuelto. Cuando se arregle cada caso, debe retirarse su
decorador y conservar la prueba como regresión normal. Un `unexpected success`
obliga a revisar ese marcado.

### API, base de datos y PDF

`scripts/validate_local.py` ejecutó **18 comprobaciones satisfactorias** y registró
un defecto adicional reproducido (`partial-plan-persistence`). Resultado global:
`completed_with_findings`, código de salida 2, limpieza completada.

Se comprobaron:

- Arranque real de FastAPI, health, esquema OpenAPI y HTML de Swagger.
- Creación y lectura de proyectos, trabajadores, usuarios y visitas en PostgreSQL.
- Validación de modo de planificación no admitido (422) y proyecto inexistente (404).
- Ejecución explícita de `coordinador` y `optimizador`, generación de PDF legible
  por un lector de PDF y con los nombres sintéticos esperados, y cabeceras de descarga.
- Historial con dos planificaciones persistidas y sus modos respectivos.
- Dos visitas asignadas y 60 minutos de servicio persistidos en cada modo,
  contrastados en el resumen del historial; no solo nombres presentes en el PDF.
- Rechazo de una actualización cuando el ID pertenece a otro proyecto. Esto
  comprueba el filtro por proyecto, **no autenticación ni control de acceso de usuarios**.
- Modificación de trabajador y borrado de usuario con eliminación de sus visitas,
  contrastada también mediante SQL.
- Ausencia de una planificación persistida tras el error del caso parcial.

| Modo | PDF del caso sintético | Tiempo de petición observado |
| --- | --- | --- |
| Coordinador | 4 páginas | 0,08 s |
| Optimizador | 4 páginas | 60,07 s |

Duración total del diagnóstico HTTP: 62,13 s. OR-Tools utilizó el límite original
de 60 segundos de este caso. Las pruebas unitarias fijan un segundo por búsqueda
para mantener rápidos los casos pequeños; esa reducción no se aplicó al diagnóstico
HTTP. Estos tiempos describen estas entradas, no un benchmark de capacidad ni una
medición de ahorro frente a un coordinador humano.

El geocodificador se sustituyó por uno sintético. El adaptador HTTP real de OSRM
se conectó a un servidor local que devuelve matrices deterministas. La API,
PostgreSQL, los planificadores y el generador de PDF sí fueron reales. No se
realizaron peticiones a Nominatim, Google ni servicios públicos de rutas.

## 4. Defectos confirmados del planificador

Todos los casos siguientes se reprodujeron con objetos sintéticos, sin datasets,
geocodificación, base de datos ni red. Están en `tests/test_optimizer_diagnostic.py`.

| ID | Entrada mínima | Resultado observado | Comportamiento que debe asegurarse |
| --- | --- | --- | --- |
| OPT-01 | Un trabajador real con turnos 08–12 y 15–19; dos visitas del mismo usuario a las 09 y a las 16 | Con continuidad se omiten ambas; sin continuidad se asignan las dos al mismo trabajador | La continuidad debe distinguir identidad real de turno virtual |
| OPT-02 | Turno 08–09, servicio de 90 minutos y presupuesto extra de cero | En rescate se asigna y genera 30 minutos extra | Respetar el máximo solicitado o modelar una relajación explícita y visible |
| OPT-03 | Dos visitas con ventana `hard`, flexibilidad cero y horarios incompatibles | El coordinador normal asigna ambas retrasando una 30 minutos | Respetar la ventana o declarar la visita no asignada; no ocultar la infracción |
| OPT-04 | Dos turnos del mismo trabajador, servicio que prolonga el primer turno y visita en el segundo | Se asignan servicios con 30 minutos de solapamiento físico | Impedir que el trabajador real atienda simultáneamente dos servicios |

El rescate actual relaja algunas restricciones y dispone de hasta 240 minutos extra
por turno. Antes de corregirlo hay que definir su contrato: recuperar visitas no
puede presentarse como una planificación que respeta todos los límites cuando los
ha relajado. Del mismo modo, el simulador de coordinador es una heurística propia;
no acredita tiempos o resultados de un profesional humano.

## 5. Otros problemas confirmados y revisión pendiente

| ID | Evidencia y alcance | Siguiente acción |
| --- | --- | --- |
| API-01 | HTTP 500 real si una dirección no obtiene coordenadas. El resumen contiene `TareaDiaria`; el limpiador JSON no transforma dataclasses y el commit falla | Normalizar el resultado persistible y cubrir también las visitas omitidas; comprobar rollback y respuesta parcial |
| API-02 | Reproducción aislada: un nombre de proyecto válido con emoji produce `UnicodeEncodeError` al construir `Content-Disposition`; el endpoint construye la respuesta después del guardado | Nombre de descarga seguro y codificación de cabecera apropiada; comprobar qué recibe el cliente si la respuesta falla tras el commit |
| PDF-01 | PDF sintético con textos largos: la altura calculada para una línea no contempla todo el texto envuelto; el contenido puede superar la página | Paginación y medición real de bloques, con revisión visual de un caso largo |
| SETUP-01 | Las dos fuentes PDF están ignoradas y faltan en un clon limpio | Preparación reproducible de fuentes con licencia y procedencia claras |
| DB-01 | Alembic configurado sin revisiones; `heads` vacío. La API crea tablas al importarse | Crear y validar migración inicial; separar migración y arranque |

Observaciones de código todavía **no validadas de extremo a extremo**:

- Presupuesto extra compartido entre turnos y días, y restricciones de trabajador
  fijo en todos los pasos del pipeline, incluido el rescate.
- Validación de matrices OSRM: filas incompletas, valores nulos y rutas imposibles.
- Equilibrado semanal y diario: la asignación previa no garantiza que después
  exista una ruta que cumpla todas las restricciones.
- Uso de una sesión SQLAlchemy de la petición dentro del ejecutor, límites de cola,
  cancelación, concurrencia de ejecuciones y tiempos de espera.
- Casos de nombres repetidos e identidad estable de trabajadores y usuarios.

No se ha hecho una auditoría de seguridad completa. La API actual carece de
autenticación y tiene CORS abierto; su ejecución se ha limitado a loopback.
La rama remota `from_chatgpt` incluye 25 archivos `.pyc` que ya no están versionados
en el HEAD local. En esta versión siguen versionados 12 PDF y dos CSV históricos.
Sus datos no se han inspeccionado ni utilizado: inventario, privacidad y retirada
del historial si procede corresponden a los siguientes bloques antes de publicar
el portfolio.

## 6. Repetir las comprobaciones

Desde la raíz, con Python 3.13 y las fuentes PDF disponibles:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-validation.txt -c constraints-validated.txt
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```

Para el diagnóstico HTTP hace falta una instancia PostgreSQL **de desarrollo** en
loopback y un usuario que pueda crear y borrar bases de datos. El script crea una
base con nombre aleatorio `optimis_diagnostico_<id>` y la elimina al terminar; no
utiliza la base indicada en `.env`. Deben estar libres los puertos 18083 y 5001.

Ejemplo en Bash/zsh, sin escribir la contraseña en el historial:

```bash
export PGHOST=127.0.0.1
export PGPORT=5432
export PGUSER=optimis_validacion
printf 'Contraseña PostgreSQL de validación: '
read -rs PGPASSWORD
printf '\n'
export PGPASSWORD
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/validate_local.py --log-dir .local-validation/nueva-ejecucion
unset PGPASSWORD
```

Cada ejecución exige un directorio de resultados nuevo o vacío. Salidas: `api.log`,
los dos PDF sintéticos y `summary.json`. Códigos: 0 sin incidencias, 2 diagnóstico
completado con hallazgos, 1 fallo inesperado. Revisar siempre `cleanup` y los hallazgos,
no solo el código de salida. Una interrupción controlada ejecuta la limpieza;
una terminación forzada del sistema puede requerir retirar sus recursos manualmente.

## 7. Cambios realizados y siguiente bloque

Además de incorporar los cambios previos del original a la copia de trabajo:

- Se añadieron el ejecutor del diagnóstico HTTP y seis casos de regresión sintéticos.
- Se corrigieron las instrucciones de configuración, driver, arranque y Alembic.
- Se añadieron una plantilla `.env.example`, dependencias del diagnóstico e
  instantánea de versiones observadas.
- Se ignoraron los artefactos locales de validación.

No se han modificado por este diagnóstico los motores, modelos, servicios o rutas
de ejecución de la aplicación. Los cambios funcionales previos del usuario sí están
presentes en esta copia; no deben confundirse con correcciones nuevas del bloque 1.

Orden propuesto para el bloque 2: resolver primero las invariantes OPT-01 a OPT-04
y el contrato del rescate; después API-01, API-02 y PDF-01. Cada corrección debe
convertir su reproducción en una prueba ordinaria que pase. La preparación de
migraciones, empaquetado y servicios reproducibles podrá hacerse con el flujo
funcional estable; seguridad e higiene del repositorio requieren su bloque propio.

Evidencias locales ignoradas en Git:

- `.local-validation/logs/original-snapshot.json`
- `.local-validation/logs/original-vs-remote-source.json`
- `.local-validation/logs/unittest-complete.log`
- `.local-validation/core-baseline-reproduction.json`
- `.local-validation/http-baseline-verified/summary.json`
- `.local-validation/http-baseline-verified/api.log`
- `.local-validation/logs/original-integrity-final.json`
