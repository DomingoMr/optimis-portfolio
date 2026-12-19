# Optimis documentation

**English** · [Español](README.es.md)

Optimis is a weekly home-care scheduling backend. It manages workers, shifts,
service users and visits; builds schedules with travel and availability constraints;
and returns PDF reports while retaining planning results in PostgreSQL.

Start with the [main README](../README.md) for setup and the synthetic demonstration.
The [technical overview](OVERVIEW.md) provides an English walkthrough of the backend,
its planning stages and the limits of its guarantees. The detailed guides below
are in Spanish; their existing filenames and source-code links are retained.

## Reading paths

| Goal | Start here | Language |
| --- | --- | --- |
| Understand the design and follow a planning request | [Technical overview](OVERVIEW.md) | English |
| Run the synthetic case and inspect its artifacts | [Demonstration](DEMOSTRACION.md) | Spanish; the main README also gives the entry commands in English |
| Follow HTTP, worker threads, persistence and adapter boundaries | [Architecture](ARQUITECTURA.md) | Spanish |
| Inspect the weekly assignment and daily routing models | [Planning engine](MOTOR_DE_PLANIFICACION.md) | Spanish |
| Check resources, validation, bulk operations and result formats | [API and data](API_Y_DATOS.md) | Spanish |
| Configure the service and understand diagnostics, tests and CI | [Operation and validation](OPERACION_Y_VALIDACION.md) | Spanish |
| Examine design choices, costs and possible alternatives | [Technical decisions](DECISIONES_TECNICAS.md) | Spanish |
| Trace concrete functions, examples and edge cases | [Detailed technical reference](REFERENCIA_TECNICA.md) | Spanish |
| Review the operator trust model and resource limits | [Security](../SECURITY.md) | Spanish |

The detailed reference follows seven implementation paths and links explanations
to the relevant functions and tests. The guides distinguish current behavior from
possible future improvements; an alternative discussed in a decision record is
not an implemented feature.

## Interpreting results and validation

The synthetic demonstration exercises the API, PostgreSQL, planner and PDF renderer
with substituted geographical providers. It produces static HTML, PDF and JSON
artifacts; it does not leave a running product interface or API. Its minimal case
disables weekly continuity, so that case is not evidence that the CP-SAT weekly
assignment was exercised.

The repository includes tests and CI for specific behaviors. Detailed validation
records identify the commits and runs to which their counts refer. Those results
do not establish global optimality, commercial savings, production capacity or
100% test coverage. Consult the current [workflow](../.github/workflows/ci.yml)
and the relevant guide for each check's scope.

The source, tests and manifests are the reference if implementation details change.
The Spanish [documentation index](README.es.md) retains the longer evidence map
and recorded validation reference.
