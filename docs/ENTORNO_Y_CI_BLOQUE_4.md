# Optimis: entorno reproducible y CI — bloque 4

## Resultado y alcance

Se prepara la rama local `ci/optimis-reproducible` sobre la historia limpia. Incluye
configuración privada de desarrollo, dependencias fijadas, fuentes PDF distribuidas
con licencia, migraciones Alembic y una CI de cinco jobs.

| Comprobación | Resultado observado |
| --- | --- |
| Instalación nueva | CPython 3.13.2/macOS arm64; coincide con los 44 pines revisados |
| Pruebas desde copia sin archivos ignorados | 171 correctas en 31,503 s; sin omisiones ni fallos esperados |
| Migraciones PostgreSQL 18.7 | 10 comprobaciones correctas en 0,28 s; limpieza completada |
| API HTTP/PostgreSQL/PDF | 35 comprobaciones correctas en 63,37 s; esquema creado con Alembic, sin auto-create |
| Wheels Linux | 44 compatibles con CPython 3.13/x86_64 y glibc 2.36; cierre transitivo consistente |
| Auditoría de versiones | 45 paquetes contando pip 26.2; sin vulnerabilidades conocidas |
| Workflow | actionlint 1.7.12 correcto; YAML, Bash y Python incrustado revisados |
| Docker Compose local | Configuración validada con Compose 2.39.2; el daemon no es accesible para esta sesión |
| Ejecución real en Ubuntu/Docker | Pendiente de la primera ejecución remota de CI |

La copia de validación se ha construido solo con archivos publicables. No contiene
`.env`, las fuentes antiguas ignoradas de `app/utils`, la cuarentena ni el respaldo.
Usa otro entorno virtual y proveedores geográficos sintéticos. No se ha tocado el
proyecto original, publicado una rama o cambiado GitHub.

## 1. Configuración y dependencias

`scripts/prepare_local_env.py` crea una `.env` local con token de operador y contraseña
PostgreSQL nuevos. Es stdlib, no imprime secretos y usa creación exclusiva con modo
600: no reemplaza un archivo ni sigue un enlace simbólico preexistente. Sus pruebas
comprueban independencia de secretos, validez, silencio y preservación de archivos.

La configuración generada sirve para el PostgreSQL de desarrollo de Compose en
loopback/15432. Una instalación con una base propia necesita adaptar sus datos.
Conservar la contraseña entre arranques de un volumen existente: regenerar `.env`
no rota automáticamente la contraseña guardada en PostgreSQL.

`requirements.txt` incluye constraints, por lo que también su instalación normal
utiliza los pines revisados. `requirements-validation.txt` añade pypdf. El verificador
`scripts/verify_dependency_snapshot.py` contrasta los 44 paquetes instalados, normaliza
nombres y rechaza versiones o dependencias adicionales sin revisar; pip, setuptools
y wheel se consideran herramientas bootstrap separadas.

El snapshot no es un lock de hashes ni una garantía universal entre plataformas.
NumPy exige al menos Python 3.12 y el objetivo probado es 3.13. Se han contrastado
las wheels Linux y sus dependencias, pero su disponibilidad no acredita ejecución
correcta en Linux: eso corresponde a la CI preparada.

## 2. Recursos PDF

`app/assets/fonts/` incorpora las dos fuentes oficiales DejaVu Sans, la licencia
íntegra, hashes y [procedencia fijada](../app/assets/fonts/PROVENANCE.md). El generador
resuelve la ruta desde `__file__`, sin descargas al ejecutar ni dependencia del cwd.

Las pruebas comprueban integridad/licencia y generan un PDF offline desde otro
directorio con una copia mínima sin las TTF antiguas. Esas copias locales se mantienen
intactas e ignoradas. La excepción de whitespace de la licencia vendorizada preserva
su texto upstream byte a byte; no se aplica al código propio.

## 3. Migraciones reales

La revisión inicial `0001_initial` crea proyectos, trabajadores, usuarios, visitas y
planificaciones con claves foráneas, índices, JSON y timestamps. `upgrade head` es
la creación normal del esquema; la API arranca con `OPTIMIS_AUTO_CREATE_SCHEMA=false`.

El entorno Alembic admite conexiones inyectadas y URLs sin interpolarlas por
ConfigParser, conserva porcentajes legítimos de contraseñas y oculta parámetros.
La validación detecta diferencias con los modelos y no utiliza `create_all`.

`scripts/validate_migrations.py` crea una base aleatoria propia en PostgreSQL local,
ejecuta upgrade, compara esquema, pasa `alembic check`, baja a base y vuelve a subir.
Una tabla sintética ajena demuestra que downgrade limita sus operaciones a sus
tablas. Se verificó limpieza tanto en éxito como después de un fallo provocado.

El diagnóstico HTTP aplica Alembic por CLI antes de arrancar la API. Sus 35 checks
conservan los del bloque 3 y añaden la creación real del esquema. Ambos modos generan
PDF de cuatro páginas en el caso base, con dos visitas y 60 minutos persistidos.

Las bases antiguas creadas por otros mecanismos necesitan comparación y respaldo
antes de adoptar la revisión. No se aplica `stamp` ni se altera una base existente
automáticamente. Un downgrade elimina los datos de las tablas que retira; solo se
ha probado sobre bases efímeras creadas para la validación.

## 4. Imagen y Compose

La imagen usa Python 3.13 slim Bookworm, dependencias fijadas y libstdc++6 para el
runtime C++ de las wheels; no instala compiladores. Se ejecuta con UID/GID 10001.
Una lista de inclusión en `.dockerignore` limita el contexto a código, migraciones,
manifiestos y fuentes necesarias; no incluye Git, `.env`, datasets o backups.

El entrypoint construye `DATABASE_URL` desde componentes con `URL.create`, de modo
que admite contraseñas con caracteres reservados y Unicode sin introducirlas en los
argumentos del proceso. Conserva una URL explícita si el operador la proporciona.

Compose define PostgreSQL 18, un servicio de migración explícito y la API. Los
puertos publicados son loopback, el filesystem de API/migración es de solo lectura,
`/tmp` es temporal y se eliminan capacidades y elevación de privilegios. El healthcheck
de la API respeta hosts personalizados. La secuencia documentada es:

```bash
python3 scripts/prepare_local_env.py
docker compose --project-name optimis-dev up --detach --wait db
docker compose --project-name optimis-dev --profile tools run --build --rm migrate
docker compose --project-name optimis-dev up --detach --no-build --wait api
```

No se han construido ni arrancado contenedores desde esta sesión: el socket del
daemon deniega acceso. Las comprobaciones locales de Compose y entrypoint no se
presentan como sustitutas de un build. El job de contenedores realizará esa prueba.

El servidor OSRM real y su dataset no están incluidos. `OSRM_BASE_URL` permite
configurar la raíz en ejecución nativa; Compose utiliza `COMPOSE_OSRM_BASE_URL`.
Su configuración no admite credenciales, rutas o queries y el adaptador no sigue
redirecciones. En Linux se debe comprobar la conectividad al servicio externo:
host-gateway no convierte por sí solo un servicio ligado al loopback en accesible
desde una red bridge. No se abre ningún servicio del host automáticamente.

## 5. CI preparada

| Job | Qué comprueba |
| --- | --- |
| Unit | Python 3.13, instalación, pip check, igualdad del snapshot y batería unittest |
| Repository security | Árbol y toda la historia recuperada, con fetch-depth 0 |
| Dependency audit | Los pines exactos y pip bootstrap frente al catálogo de vulnerabilidades |
| Integration | PostgreSQL 18.7, migraciones y HTTP/PDF con rutas sintéticas |
| Container | Build, UID no root, Compose aislado, migración, PDF en imagen, salud, 401 y CRUD |

Se dispara con push, pull request o ejecución manual. Usa `contents: read`, acciones
oficiales fijadas a SHA verificados y checkout sin credenciales persistidas. No usa
`pull_request_target`, secretos de producción ni publicación de artifacts privados.

El job de contenedores genera credenciales efímeras y las enmascara. Aísla los
recursos con un nombre de proyecto único por ejecución y su trap limpia solo ese
proyecto, incluidos sus volúmenes de prueba. La integración usa sus propias bases
aleatorias. No se realizan limpiezas globales del daemon ni del servidor PostgreSQL.

Las imágenes base se seleccionan por etiquetas de versión: no se afirma una
reproducción binaria idéntica de todo el sistema operativo ni una auditoría de sus
paquetes del sistema. La auditoría preparada cubre las versiones Python indicadas.

## 6. Evidencias y publicación

Evidencias locales ignoradas:

- `.local-validation/block4-fresh/install.log`
- `.local-validation/block4-fresh/unit-final.log`
- `.local-validation/block4-fresh/source/.local-validation/fresh-migrations/summary.json`
- `.local-validation/block4-fresh/source/.local-validation/fresh-http/summary.json`
- `.local-validation/logs/linux-py313-dependency-closure.json`
- `.local-validation/logs/linux-bookworm-py313-wheel-compatibility.json`
- `.local-validation/logs/block4-final-integrity.json`

La implementación queda preparada para revisión local. Ejecutar realmente GitHub
Actions necesita publicar la rama sobre un destino con la historia saneada. El
repositorio antiguo de GitHub conserva sus ramas y ancestros anteriores; un push de
la rama nueva no los elimina. Antes de esa publicación hay que elegir una sustitución
controlada del historial remoto con respaldo o un repositorio nuevo. No se ha
ejecutado ninguna de esas operaciones en este bloque.
