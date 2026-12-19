# Optimis technical overview

[Documentation index](README.md) · [Main README](../README.md)

Optimis plans an abstract Monday-to-Friday week of home-care visits. Its HTTP API
manages operational data and requests a schedule; a shared planning pipeline
combines worker availability, visit windows, travel times and assignment rules.
The result can be partial: a valid run may report visits it could not schedule.

## Backend boundaries

The application is a modular Python process, not a set of microservices. PostgreSQL
and a normal OSRM server are separate services. FastAPI exposes the HTTP contract;
SQLAlchemy handles relational data; OR-Tools and a coordinator heuristic implement
the planning modes.

| Boundary | Responsibility and source |
| --- | --- |
| HTTP | [App factory](../app/api/app.py), routers and Pydantic schemas provide request handling, access checks and input validation. |
| Services | [Planning service](../app/services/optimizacion_service.py) maps stored data to the core model, coordinates calculation, renders the PDF and persists the result. CRUD services also validate rules that depend on stored state. |
| Core | [Data model](../app/core/data_model.py), [weekly assignment](../app/core/weekly_assignment.py), [daily Routing](../app/core/optimizer.py) and [coordinator](../app/core/coordinator_simulator.py) represent visits, people and shifts independently of HTTP. |
| Adapters | [Geocoder](../app/utils/geocoder.py), [OSRM client](../app/core/osrm_api.py) and [PDF renderer](../app/utils/pdf_generator.py) provide coordinates, a validated travel-time matrix and reports. |
| Persistence | Relational projects, workers, service users and visits feed the calculation. A [planning record](../app/db/models/planificacion.py) retains parameters, calendar text and a JSON summary. |

The current API and CSV command share the planning pipeline, but the CSV path does
not persist results in PostgreSQL. The legacy `app/main.py` has a separate flow;
it is not the documented HTTP entry point or recommended CSV command.

## One HTTP planning request

`POST /proyectos/{proyecto_id}/optimizar` authenticates and validates the request,
then asks [PlanningJobRunner](../app/security/planning_jobs.py) for a calculation
slot. The admitted worker creates and closes its own synchronous database session.
It loads the project, builds the in-memory model, resolves geographical inputs and
coordinates the week's daily plans.

The service generates a temporary PDF, reads its bytes and removes the file. It
then persists the planning result before returning the PDF response. A generation
failure therefore does not confirm a planning record through this path. A failure
after a database commit, however, cannot be treated as proof that no record exists.

The request waits for the PDF. There is no durable job resource, polling contract
or idempotency key. A client disconnect does not cancel the underlying work, and a
retry can create another planning result.

## Assignment, routing and constraints

A real worker and a shift are different identities: split shifts become virtual
Routing vehicles while still sharing one person's schedule and overtime budget.
This prevents a second shift from being treated as an unrelated worker.

| Stage or rule | Implemented behavior | Boundary of the guarantee |
| --- | --- | --- |
| Weekly continuity | In optimizer mode with continuity enabled, CP-SAT proposes one real worker per service user using approximate loads and travel. | This is an assignment model, not a fully sequenced weekly schedule. It can constrain daily plans that later prove infeasible. |
| Daily optimizer | OR-Tools Routing sequences visits and shift vehicles using travel, service time, waiting and weighted penalties. | Time-limited search and finite penalties do not certify a globally optimal plan or maximum possible coverage. |
| Coordinator mode | A stable, ordered heuristic accepts the first feasible worker/shift placement. | It does not search all combinations or reproduce every decision a human coordinator might make. |
| Hard constraints | Fixed-worker lists, active continuity locks, hard time windows, shift feasibility and the remaining overtime budget limit assignments. | A hard window constrains the start of service; it does not guarantee that the visit will be served. |
| Rescue phase | A second daily candidate changes soft costs or acceptance while preserving hard constraints. The pipeline compares coverage, overtime, deviation and travel. | It re-solves the day rather than appending an independent schedule to the first result. |
| Pending visits | Some omitted visits can be retried on a later day while retaining their visit constraints. | A preserved time window does not preserve the original day. Real deployment requires an agreed care policy for that behavior. |

Overtime is shared across a person's shifts and days within a run. The weekly
assignment's approximate overload cost is not this hard daily/pipeline budget.
Routing uses rounded-up travel minutes; home-to-first-visit and final-return travel
are not modeled. Detailed semantics and edge cases are in the Spanish
[planning-engine guide](MOTOR_DE_PLANIFICACION.md).

## Concurrency, access and stored results

The [runner](../app/security/planning_jobs.py) admits two calculations per process
without a waiting queue. Saturation returns 429; shutdown rejects new work with
503. Cancelling the HTTP wait leaves the slot occupied until the actual worker
finishes. This bounds local admission but is not a distributed queue or global
limit across replicas.

The API uses one operator bearer token for a trusted instance. It grants access
to every project in that instance; it is not end-user authentication or
organization isolation. Read the Spanish [security model](../SECURITY.md) before
choosing a deployment boundary.

Stored JSON preserves results, including partial outcomes. It does not store the
PDF binary, OSRM matrix or a complete versioned snapshot of all calculation inputs.
Result history therefore does not provide exact historical replay. Internal core
identities still rely on names and addresses rather than the API's UUIDs.

## Where to go next

Use the [main README](../README.md) for the synthetic demonstration and setup.
The demo replaces geographical providers while retaining the actual planner,
PostgreSQL and PDF renderer; its minimal case disables weekly continuity and is not
a benchmark or a dedicated CP-SAT test.

For source-linked detail in Spanish, continue with
[architecture](ARQUITECTURA.md), [API and data](API_Y_DATOS.md),
[technical decisions](DECISIONES_TECNICAS.md) and
[operation and validation](OPERACION_Y_VALIDACION.md).
