# Optimis — Home-care scheduling backend

**English** · [Español](README.es.md)

[![CI](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml?query=branch%3Amain)

Optimis plans weekly home-care visits around worker shifts, service users' time
windows and continuity-of-care constraints. It calculates schedules and travel,
identifies unassigned visits, generates PDF reports and stores planning history.

**Python · FastAPI · PostgreSQL · SQLAlchemy · Alembic · OR-Tools · Docker**

[Technical overview](docs/OVERVIEW.md) · [Reproducible demonstration (Spanish)](docs/DEMOSTRACION.md) · [Architecture (Spanish)](docs/ARQUITECTURA.md) · [API and data (Spanish)](docs/API_Y_DATOS.md) · [CI on GitHub Actions](https://github.com/DomingoMr/optimis-portfolio/actions/workflows/ci.yml)

The `optimizador` mode uses OR-Tools. The default mode, `coordinador`, is a
deterministic simulator for comparing behavior with controlled inputs. Select a
mode with `modo_planificacion: "optimizador"` or `"coordinador"`.

## Technical documentation

Start with the [technical overview](docs/OVERVIEW.md) for the architecture, request
flow and planning constraints. The [documentation index](docs/README.md) maps the
Spanish technical guides and their execution walkthroughs. They cover architecture,
API and data, planning engines, operation, technical decisions and a
[technical reference with worked cases and frequently asked questions (Spanish)](docs/REFERENCIA_TECNICA.md).

## Reproducible demonstration

The [clean-checkout setup (Spanish)](docs/DEMOSTRACION.md#1-preparación-desde-un-checkout-limpio)
prepares `.venv` and its dependencies. With Python 3.13 and Docker Compose
available, run from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python scripts/run_demo.py
```

The command starts an isolated test PostgreSQL instance, runs the API and both
planning engines with synthetic data, and saves an **offline HTML report, four
PDFs and the plans read back from the database**. It then stops the API and removes
the resources it created. It does not read `.env` or use external geocoders. The
HTML presents the results of that run; it is not an API management interface.

The terminal prints the location of `index.html`. The
[demonstration guide (Spanish)](docs/DEMOSTRACION.md) includes setup from scratch,
an alternative using local PostgreSQL, a results walkthrough and references for
checking each step. This minimal case verifies the workflow; it does not demonstrate
commercial savings or global optimality.

## Quick start with Docker Compose

From the repository root, with Docker and Compose v2 available:

```bash
python3 scripts/prepare_local_env.py
docker compose --project-name optimis-dev up --detach --wait db
docker compose --project-name optimis-dev --profile tools run --build --rm migrate
docker compose --project-name optimis-dev up --detach --no-build --wait api
curl http://127.0.0.1:8000/
```

The first command creates `.env` with random secrets and `600` permissions. It
neither displays credentials nor replaces an existing file. If configuration
already exists, retain it and compare it with [.env.example](.env.example). Keep
the PostgreSQL password unchanged while reusing its volume: generating a different
client password does not update an initialized database.

The API binds to loopback on port 8000, and PostgreSQL on port 15432. Migration is
an explicit operation before API startup. The API container runs as a non-root
user with a read-only filesystem and a temporary `/tmp`.

Prepare OSRM and its geographic dataset separately. Without them, the API can be
managed, but it cannot calculate real travel times. The synthetic diagnostic below
checks the workflow without those external services.

To stop this environment while retaining its data:

```bash
docker compose --project-name optimis-dev down
```

## Native execution and development environment

Execution target: **CPython 3.13**. The verified local environment was macOS arm64
with Python 3.13.2. The first
[Ubuntu 24.04/Python 3.13 CI run](https://github.com/DomingoMr/optimis-portfolio/actions/runs/50177288603)
passed all five jobs, including PostgreSQL and Docker Compose.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.2
.venv/bin/python -m pip install -r requirements-validation.txt
.venv/bin/python scripts/verify_dependency_snapshot.py
python3 scripts/prepare_local_env.py
```

`requirements.txt` automatically applies
[constraints-validated.txt](constraints-validated.txt) to pin transitive
dependencies as well. The validation environment adds `pypdf`; the image installs
only runtime dependencies. The pins identify versions, not hashes for every
artifact distributed by PyPI. The current snapshot requires at least Python 3.12
because of its dependencies; Python 3.13 is the verified target. Compatibility with
Python 3.11 is not claimed.

Use PostgreSQL from the Compose `db` service or your own instance. For a separate
instance, adapt `DATABASE_URL` and prepare its role and database. The URL must use
`postgresql+psycopg2://`. The container entrypoint builds the URL from its individual
components, including passwords containing reserved characters.

Against an **empty development database**:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini upgrade head
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m alembic -c app/alembic.ini check
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m uvicorn app.server:app --host 127.0.0.1 --port 8000 --no-access-log
```

The initial revision is `0001_initial`. Older databases created with `create_all`
need a schema comparison and backup before deciding how to adopt migrations; no
`stamp` is applied automatically. Keep `OPTIMIS_AUTO_CREATE_SCHEMA=false`.

## API access

`GET /` is a public health endpoint. Data operations require a Bearer credential
that acts as an operator of the **entire instance**, rather than a user within an
organization. Do not embed that credential in a public frontend.

With the development environment installed, load the local credential into the
terminal without displaying it, then query the API:

```bash
read -r OPTIMIS_API_TOKEN < <(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values(".env")["OPTIMIS_API_TOKEN"])')
curl -H "Authorization: Bearer $OPTIMIS_API_TOKEN" http://127.0.0.1:8000/proyectos/
```

Configure hosts and web origins explicitly. HTTP documentation is disabled by
default. Setting `OPTIMIS_DOCS_ENABLED=true` enables `/docs`, `/redoc` and
`/openapi.json`; they still require the authentication header. A browser request
without it receives 401.

| Method | Route | Purpose |
| --- | --- | --- |
| POST / GET | `/proyectos/` | Create / list projects |
| GET | `/proyectos/{id}` | Retrieve a project |
| POST / GET | `/proyectos/{id}/trabajadores/` | Add / list workers |
| PUT / DELETE | `/proyectos/{id}/trabajadores/{tid}` | Update / delete a worker |
| POST | `/proyectos/{id}/trabajadores/bulk` | Bounded bulk upload |
| POST / GET | `/proyectos/{id}/usuarios/` | Add / list service users with visits |
| PUT / DELETE | `/proyectos/{id}/usuarios/{uid}` | Update / delete a service user |
| POST | `/proyectos/{id}/usuarios/bulk` | Bounded bulk upload |
| POST | `/proyectos/{id}/optimizar` | Run the selected mode and download a PDF |
| GET | `/proyectos/{id}/planificaciones` | Retrieve planning history |

List endpoints accept `limit` (default 50, maximum 100) and `offset` (default 0).
Responses remain arrays; request subsequent pages when needed.

## Planning contract

Example parameters for OR-Tools:

```json
{
  "balancear_carga_semanal": true,
  "tiempo_espera_max_minutos": 120,
  "tiempo_extra_semanal_max_minutos": 30,
  "continuidad_activa": true,
  "modo_ruta": "walking",
  "modo_planificacion": "optimizador"
}
```

Both engines preserve hard time windows, fixed-worker assignments, enabled
continuity constraints and the weekly overtime budget, including during recovery
of unassigned visits. A worker's shifts share a schedule and budget; travel between
shifts counts toward feasibility and metrics. Infeasible visits remain identified.

Maximum waiting time means inactivity between visits in the same shift, excluding
travel. It does not limit the first visit or the break between shifts. Weekly load
balancing belongs to the global assignment in `optimizador` with continuity enabled.
The simulator remains a project-specific heuristic, not a measurement of human
coordinators or a guarantee of global optimality.

`OSRM_BASE_URL` sets the HTTP(S) root for native execution, defaulting to
`http://127.0.0.1:5001`. `COMPOSE_OSRM_BASE_URL` sets the URL received by the
container; its initial value is `http://host.docker.internal:5001`. On Linux, the
external service's networking must allow that connection: OSRM bound only to the
host's loopback may be unreachable from the bridge network. The routing profile
must actually be prepared for walking or driving; changing a URL does not prepare
a pedestrian dataset. The adapter does not follow redirects.

## PDFs and examples

Official font files are included under
[app/assets/fonts](app/assets/fonts/PROVENANCE.md), with their licence, pinned
provenance and hashes. The application does not download fonts at runtime or rely
on ignored older local copies.

[examples](examples/README.md) provides CSV formats with fictional people and
addresses. Those addresses are not a real-geocoding demonstration. For the CLI,
provide authorized CSVs and an explicit base location:

```bash
.venv/bin/python app/run_csv.py --trabajadores /ruta/de/prueba/trabajadores.csv --usuarios /ruta/de/prueba/usuarios.csv --sede "DIRECCION_DE_PRUEBA" --modo-planificacion optimizador
```

This normal workflow calls external geocoders and OSRM. To check the application
without sending addresses outside your machine, use the synthetic diagnostic.

## Tests and automation

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/check_repository_security.py --scope all
```

Integration diagnostics use `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` from a
loopback development PostgreSQL instance. The role needs permission to create and
drop databases. Each script creates its own randomly named database and removes
it afterwards. They do not use existing databases, `.env` or real CSVs.

```bash
.venv/bin/python scripts/validate_migrations.py --log-dir .local-validation/migrations-run
.venv/bin/python scripts/validate_local.py --log-dir .local-validation/http-run
```

[CI](.github/workflows/ci.yml) defines five jobs: unit tests; scanning the source tree
and all fetched history; dependency auditing; PostgreSQL/Alembic/HTTP integration;
and a Docker Compose build/startup check with migrations, PDF generation and
protected access. It uses actions pinned by SHA, read-only permissions and
short-lived service credentials.

The [operation and validation guide (Spanish)](docs/OPERACION_Y_VALIDACION.md)
details the scope of local, Linux and Docker checks.

## Security and maintenance

[SECURITY.md (Spanish)](SECURITY.md) describes operator access, data handling and
deployment limits. The [technical decisions (Spanish)](docs/DECISIONES_TECNICAS.md)
connect design choices to their costs, alternatives and tests; the
[operation guide (Spanish)](docs/OPERACION_Y_VALIDACION.md) records current procedures.

This repository is an independent publication of Optimis. Its history records the
evolution of this copy, not the complete chronology of the original development.

## Rights and third-party notices

Original project code is provided for technical evaluation under [LICENSE](LICENSE).
Dependencies and DejaVu fonts retain their own licences and notices, documented in
[THIRD_PARTY_NOTICES.md (Spanish)](THIRD_PARTY_NOTICES.md).
