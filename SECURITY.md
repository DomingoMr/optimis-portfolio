# Seguridad de Optimis

## Modelo de acceso

Esta versión es una API privada de operador para una instancia de confianza.
`OPTIMIS_API_TOKEN` permite leer y modificar **todos** los proyectos de esa instancia.
No hay cuentas de usuario, roles, aislamiento entre organizaciones ni autenticación
OIDC. No debe entregarse esta credencial a usuarios finales ni incluirse en un
frontend público. Una aplicación multiusuario necesitará su propia identidad y
autorización por recurso.

Las operaciones de datos requieren `Authorization: Bearer <credencial>`. No se
aceptan credenciales en query strings o cookies. Solo `GET /` es una ruta pública
de salud; no comprueba disponibilidad de tablas o dependencias externas.

La aplicación no arranca sin token válido y `DATABASE_URL` explícita. Generar el
token con `secrets.token_urlsafe(32)`; no reutilizar ejemplos. Los secretos proceden
del entorno o de `.env` local, que debe tener permisos 600 y no versionarse.
Rotar el token requiere actualizar la configuración y reiniciar la instancia.

## Controles implementados

- Autenticación antes de leer cuerpos o consultar la base de datos.
- Hosts y orígenes CORS explícitos; sin comodines ni cookies CORS.
- Documentación HTTP desactivada por defecto y autenticada si se habilita.
- Cuerpos JSON de hasta 1 MiB por defecto, contando también la transferencia
  fragmentada; plazo total de recepción de 15 segundos y rechazo de compresión.
- Límites de listas, datos por proyecto, parámetros y paginación. Véase
  `app/security/limits.py`; no son cuotas transaccionales multiproceso.
- Dos planificaciones simultáneas por proceso sin cola de espera. Saturación: 429
  con `Retry-After`. Cada trabajo crea, utiliza y cierra su sesión en el mismo hilo.
- Cancelar HTTP no cancela un hilo ni libera una plaza mientras sigue calculando.
- Respuestas de error genéricas, validación sin eco de los datos recibidos y logs
  del adaptador geográfico sin nombres, domicilios, claves o trazas de proveedor.
- Parámetros SQL ocultos y SQL debug desactivado. No habilitar logs de filas SQL.
- Respuestas de API con `Cache-Control: no-store`, `nosniff` y protección de framing.

Para una exposición remota se necesita HTTPS mediante infraestructura de confianza,
configurar el host público y los orígenes exactos, y gestionar secretos fuera del
código. Uvicorn se documenta con `--no-access-log`; el proxy y el recolector de logs
necesitan su propia política para no registrar queries o cabeceras sensibles.

El geocodificador normal envía direcciones a Nominatim y, si se configura la clave,
a Google Maps. El diagnóstico usa proveedores sintéticos y no realiza ese envío.
La matriz OSRM se consulta al servicio local configurado en el adaptador.

## Repositorio e historial

Los CSV, PDF y el estado de asignaciones históricos se retiraron del árbol de
trabajo y se guardaron con hashes en una cuarentena local ignorada. `examples/`
contiene dos CSV fabricados; sus domicilios no son direcciones geocodificables.

La copia de publicación parte de una **historia independiente con un único commit raíz**;
las mejoras posteriores añaden commits sobre esa base limpia.
No incorpora los commits, refs, reflogs u objetos antiguos. El repositorio anterior,
sus cambios pendientes y la cuarentena se conservan en un respaldo privado local
fuera de lo versionado. Véase [Historia limpia](docs/HISTORIA_LIMPIA.md).

La historia limpia se mantiene en
[DomingoMr/optimis-portfolio](https://github.com/DomingoMr/optimis-portfolio),
repositorio creado inicialmente en privado para preparar y revisar la copia de
portfolio destinada a consulta pública. La publicación del código no cambia el
modelo de acceso de la API ni distribuye sus credenciales de operador.
No se ha sustituido el repositorio original `DomingoMr/optimis`, que permanece
privado y sin modificaciones. El respaldo y la cuarentena están ignorados y no
se han subido al repositorio nuevo. Esta publicación independiente no elimina
ramas, tags, cachés o copias del repositorio anterior.

```bash
python scripts/check_repository_security.py --scope worktree
python scripts/check_repository_security.py --scope history
```

El scanner devuelve solo regla, ruta, commit y línea; no muestra los valores.
Detecta patrones y artefactos, no garantiza ausencia de todo secreto o dato personal.
Una salida 0 en `worktree` no acredita por sí sola que `history` esté limpio; ambas
comprobaciones se ejecutan sobre esta copia y deben seguir pasando.

## Dependencias

La instalación comprobada está en `constraints-validated.txt`. Las herramientas de
auditoría se instalan aparte:

```bash
python3.13 -m venv .local-validation/audit-venv
.local-validation/audit-venv/bin/python -m pip install -r requirements-security.txt
.local-validation/audit-venv/bin/python -m pip_audit \
  --cache-dir .local-validation/audit-cache \
  --path .venv/lib/python3.13/site-packages
```

El 17 de diciembre de 2026, el análisis del entorno observado (45 paquetes,
incluido pip 26.2) no devolvió vulnerabilidades conocidas. Ese resultado depende
del catálogo y las versiones revisadas; no acredita ausencia de defectos nuevos.

## Límites y comunicación de incidencias

No se ha realizado un pentest externo ni una prueba de capacidad de producción.
El pool es local a cada proceso: más procesos multiplican sus plazas; no existe
un límite global distribuido. Los trabajos no tienen cancelación forzada ni un
presupuesto de ejecución completo impuesto por otro proceso. La creación automática
de tablas solo es una opción explícita de desarrollo. El arranque normal aplica las
[migraciones Alembic versionadas](docs/ENTORNO_Y_CI_BLOQUE_4.md) antes de iniciar la API.

Comunicar incidencias por un canal privado acordado con el mantenedor, usando
reproducciones sintéticas. No adjuntar credenciales, domicilios, bases de datos o
informes reales en issues públicas.
