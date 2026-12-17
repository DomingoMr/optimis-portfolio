# Optimis: seguridad — bloque 3

Fecha: 17 de diciembre de 2026. Alcance: acceso, recepción de datos, admisión de
trabajos, privacidad de salidas, higiene del repositorio y dependencias de la copia
de trabajo. El original local y los remotos no se modifican.

Este informe conserva la auditoría previa al saneamiento. La preparación posterior
de la copia con historia independiente se describe en [Historia limpia](HISTORIA_LIMPIA.md).

## Resultado comprobado

| Comprobación | Resultado |
| --- | --- |
| Batería consolidada | 153 pruebas correctas en 31,044 s, sin fallos esperados ni omisiones |
| API por HTTP con PostgreSQL 18.7 | 34 comprobaciones correctas en 62,34 s; limpieza completada |
| Escaneo del árbol de trabajo | Cero hallazgos de los patrones y artefactos revisados |
| Escaneo del historial local | 58 hallazgos en 28 commits accesibles; no saneado |
| Dependencias observadas | 45 paquetes revisados con pip-audit 2.10.1; cero vulnerabilidades conocidas tras actualizar pip a 26.2 |
| Datos apartados | 15 archivos copiados exactamente, con hashes y permisos privados en cuarentena local |

Las pruebas HTTP conservan todos los casos funcionales del bloque 2. También
verifican autenticación, acceso al esquema, CORS, Host, errores sin eco de entradas,
cuerpos grandes, límites de parámetros y paginación. Los motores, PostgreSQL y PDF
son reales; las direcciones y los servicios geográficos son sintéticos.

## 1. Acceso y configuración

Se sustituyó la API abierta por una **credencial de operador** en cabecera Bearer,
comparada mediante `hmac.compare_digest`. El middleware la comprueba antes de
recibir cuerpos o llamar a los servicios. Se rechazan cabeceras duplicadas, tokens
inválidos, Basic, cookies y credenciales de query string. La dependencia de FastAPI
incluye el esquema en OpenAPI; los cuatro routers quedan protegidos.

La credencial corresponde a toda la instancia. No se ha inventado una capa de
usuarios o permisos por empresa: esa arquitectura no existía en el proyecto y no
se presenta este control como autorización multiusuario.

`app/config.py` centraliza el entorno y la ubicación de `.env`. Token y URL de BD
son obligatorios. Se retiraron los fallbacks de contraseña del runtime y Alembic.
Los secretos no se incluyen en la representación de Settings. SQLAlchemy utiliza
`hide_parameters=True`, con `echo=False`.

La documentación HTTP está desactivada por defecto. Si se habilita, sigue necesitando
una cabecera de autenticación; navegar directamente desde un navegador sin ella
devuelve 401. El README muestra la consulta del esquema con un cliente autenticado.

Los hosts se configuran en `OPTIMIS_ALLOWED_HOSTS` y CORS en `OPTIMIS_CORS_ORIGINS`.
Se rechazan comodines y orígenes con rutas o credenciales. CORS no permite cookies.
Los preflight autorizados no necesitan el token porque no acceden a datos.

## 2. Recepción y tamaño de datos

El middleware ASGI comprueba Content-Length y cuenta los bytes recibidos incluso
sin esa cabecera. Acumula un `bytearray`, evitando mantener una lista por fragmento.
El máximo predeterminado es 1 MiB, configurable hasta un máximo de 16 MiB. La lectura
tiene un plazo total de 15 segundos; se devuelve 408 al superarlo, 413 al exceder
bytes y 415 para formatos o compresión no admitidos.

El cuerpo completo debe cumplir el límite antes de pasar a la operación. Los errores
de validación devuelven ubicación y tipo sin `input`, contextos o copias de los datos.
Las actualizaciones inválidas conservan su 422 sin volcar el estado Pydantic completo.

| Recurso | Cota |
| --- | --- |
| Trabajadores por proyecto | 50 |
| Usuarios por proyecto | 500 |
| Visitas por proyecto | 2.000 |
| Visitas por usuario | 50 |
| Elementos de una operación masiva | 100 |
| Referencias de trabajadores en una lista | 50 |
| Espera u horas extra configuradas | 0–1.440 minutos |
| Página de resultados | 50 por defecto; máximo 100; offset no negativo |

Los servicios validan antes de modificar o reemplazar datos. El constructor del
modelo comprueba además los tamaños reales en BD antes de cargar datos personales
o crear matrices. Esto impide modelar un proyecto sobredimensionado aunque proceda
de una BD antigua o de una carrera entre escrituras. Las cuotas de escritura siguen
siendo comprobaciones por sesión, no una exclusión transaccional multiproceso.

Los listados de proyectos, trabajadores, usuarios y planificaciones están paginados
con orden estable. El cliente debe solicitar las páginas siguientes; no se presenta
una página como si fuera el listado completo.

## 3. Concurrencia y sesiones

El ejecutor anterior admitía una cola sin límite y recibía la sesión de la petición.
`PlanningJobRunner` admite como máximo dos trabajos por proceso y rechaza el siguiente
con 429 y `Retry-After`. La creación, uso y cierre de cada sesión ocurren en su hilo.

El endpoint no ejecuta SQL síncrono antes de la admisión. La existencia del proyecto
se comprueba dentro del trabajo; `ProyectoNoEncontrado` permite conservar el 404,
distinguiéndolo de otros errores de entrada que son 422.

Cancelar la espera HTTP no detiene el hilo: la plaza se libera al finalizar su
Future real. El cierre impide nuevas admisiones y espera a los trabajos sin bloquear
el event loop. Las pruebas usan hilos, barreras y eventos para comprobar saturación,
cancelación, errores, sesiones y cierre.

No se añadió un timeout HTTP presentado como cancelación real. Un plazo total
estricto de ejecución requerirá aislamiento de procesos o una cancelación cooperativa
completa. Tampoco se ha creado una cola persistente o coordinación entre réplicas.

## 4. Privacidad de consola y errores

Se retiraron nombres, domicilios y horarios personales de los mensajes de carga y
del CLI legado. El geocodificador muestra agregados; ya no abre `.env` manualmente.
Los logs de geopy/urllib3 se filtran solo durante las llamadas de ese adaptador,
incluidos sus reintentos. El contexto se restablece al salir de la consulta.

Los errores de proveedor y las excepciones inesperadas se convierten en respuestas
genéricas. Se registra el tipo de fallo sin `str(error)`, trazas o parámetros SQL.
Los mensajes internos de continuidad y errores OSRM tampoco contienen valores de
personas, URLs con coordenadas o códigos remotos sin filtrar.

Uvicorn se documenta con `--no-access-log`. Los proxies y herramientas externas de
observabilidad quedan fuera del filtro del adaptador y necesitan su configuración.
No debe habilitarse logging DEBUG de filas SQL. Los resultados autorizados siguen
conteniendo los datos necesarios de la planificación; no se han anonimizado las
respuestas de negocio ni la base operativa.

## 5. Datos y secretos en Git

Se apartaron dos CSV, doce PDF y `app/data/asignaciones.json` sin leer sus filas o
páginas. Cada archivo se copió exactamente y se verificó mediante SHA256 antes de
retirarlo del árbol. La cuarentena está ignorada y se protege con permisos locales.
El original conserva sus archivos.

`examples/` contiene dos CSV inventados desde el formato del loader, con direcciones
ficticias. El CLI actual exige indicar explícitamente CSV y sede. Se retiró la sede
histórica predeterminada del código de ejecución.

`scripts/check_repository_security.py` revisa fuentes, commits y metadatos con salida
redactada. Clasifica los datos históricos sin abrir su contenido, limita tamaños de
fuente y marca binarios desconocidos, archivos de entorno, claves y comprimidos.
Los dos CSV sintéticos solo se permiten por ruta y hash exactos. Las pruebas cubren
los patrones y que los valores detectados no se imprimen.

El resultado histórico se desglosa así:

| Regla o artefacto | Hallazgos históricos |
| --- | --- |
| URI con credenciales predeterminadas antiguas | 2 |
| Versiones del estado de asignaciones | 11 |
| Versiones de CSV/PDF | 19 |
| Artefactos compilados | 26 |

No son 58 claves filtradas ni 58 vulnerabilidades independientes. Son coincidencias
de patrones y versiones de artefactos accesibles desde refs locales. No se detectaron
claves de proveedor mediante esos patrones, lo que no garantiza ausencia absoluta.

**El historial continúa pendiente de saneamiento antes de una publicación pública.**
No se cambiaron refs, se forzó ningún push ni se reescribieron commits. El árbol limpio
no basta para publicar una rama que conserva esos ancestros. Las alternativas son
una historia saneada con respaldo o una publicación limpia separada; esa decisión
debe aplicarse en el paso de publicación.

## 6. Dependencias y reproducción

pip-audit detectó avisos en pip 25.0 del entorno de validación. Se actualizó a pip
26.2 y se verificaron tanto su ejecución como `pip check`. El análisis final de
45 paquetes no devuelve vulnerabilidades conocidas. El resto de versiones del
runtime sigue siendo el validado en los bloques anteriores.

Herramientas de revisión: `requirements-security.txt`. Ejecución de pruebas:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/check_repository_security.py --scope worktree
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/check_repository_security.py --scope history
```

El último comando devuelve hallazgos mientras no se sanee el historial. El diagnóstico
HTTP utiliza el mismo comando de `scripts/validate_local.py` documentado en el bloque
2: genera un token efímero propio, no lo imprime y habilita explícitamente la creación
de esquema y documentación solo en su proceso aislado. No lee `.env` ni los CSV.

Evidencias locales ignoradas:

- `.local-validation/logs/block3-unittest-final.log`
- `.local-validation/block3-http-security/summary.json`
- `.local-validation/block3-http-security/api.log`
- `.local-validation/security-worktree-final.json`
- `.local-validation/security-history-block3.json`
- `.local-validation/quarantine-block3/manifest.json`
- `.local-validation/logs/dependency-security-audit-final.json`
- `.local-validation/logs/block3-final-integrity.json`

## 7. Límites del cierre

El bloque deja controles y pruebas concretas, no una certificación de seguridad.
No incluye identidad multiusuario, autorización por organización, un pentest externo,
rate limiting distribuido, cifrado o backups de la infraestructura, cancelación
forzada del solver o pruebas de carga a gran escala. Las fuentes PDF y migraciones
siguen necesitando empaquetado y preparación reproducible en el siguiente bloque.

Los cambios son locales y revisables. No se han creado commits, publicado ramas ni
cambiado la visibilidad del repositorio. La guía operativa actual es [SECURITY.md](../SECURITY.md).
