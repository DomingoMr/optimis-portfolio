# Documentación de Optimis

Optimis es un backend de planificación semanal de asistencia domiciliaria. Gestiona
trabajadores, turnos, usuarios y visitas; calcula agendas con restricciones y
desplazamientos, genera informes PDF y conserva el resultado de las ejecuciones.

Esta documentación describe **el funcionamiento del sistema** y **sus recorridos
de ejecución con referencias al código**. Las explicaciones describen la implementación;
las propuestas de evolución se identifican como tales.

## Componentes y funcionamiento

| Orden | Documento | Qué permite entender |
| --- | --- | --- |
| 1 | [Arquitectura](ARQUITECTURA.md) | Componentes, puntos de entrada, flujo HTTP, hilo de cálculo, almacenamiento y fronteras. |
| 2 | [API y datos](API_Y_DATOS.md) | Recursos, contratos, ejemplos, validación, actualizaciones, cargas masivas y formato de resultados. |
| 3 | [Motor de planificación](MOTOR_DE_PLANIFICACION.md) | Modelo de visitas y turnos, CP-SAT semanal, rutas diarias, rescate, métricas y restricciones. |
| 4 | [Operación y validación](OPERACION_Y_VALIDACION.md) | Configuración, arranque, migraciones, seguridad, concurrencia, pruebas, CI y diagnóstico. |
| 5 | [Decisiones técnicas](DECISIONES_TECNICAS.md) | Problemas que resuelve cada elección, sus costes, alternativas y evidencia en código. |
| 6 | [Demostración](DEMOSTRACION.md) | Repetir un recorrido sintético y observar PDF, planes persistidos y resultados parciales. |

Para empezar ejecutando el sistema, utilizar el [README principal](../README.md).
Para revisar su alcance de seguridad, consultar [SECURITY.md](../SECURITY.md).

## Recorridos de implementación

La [referencia técnica](REFERENCIA_TECNICA.md) desarrolla siete recorridos con
funciones concretas, casos prácticos y comprobaciones. Incluye una correspondencia
de conceptos con Java/Spring, el ciclo completo de una petición y preguntas
frecuentes sobre decisiones, garantías y límites.

El flujo general conecta estas responsabilidades y sus decisiones en el repositorio:

```mermaid
flowchart TD
    Entrada["Petición y validación"] --> Trabajo["Admisión y sesión del trabajo"]
    Trabajo --> Modelo["Datos y restricciones"]
    Modelo --> Calculo["Asignación y rutas"]
    Calculo --> Salida["PDF, historial e incidencias"]
```

Cada recorrido enlaza sus explicaciones con funciones y pruebas. El
[recorrido de demostración](DEMOSTRACION.md) permite contrastar los resultados
mediante archivos offline.

## Mapa de afirmaciones y evidencias

| Afirmación concreta | Dónde observarla | Qué limita la afirmación |
| --- | --- | --- |
| API y CSV reutilizan el pipeline de planificación | `ejecutar_optimizacion`, `ejecutar_optimizacion_desde_csv` en el [servicio](../app/services/optimizacion_service.py) | `app/main.py` conserva un recorrido legado; las protecciones HTTP no se aplican automáticamente a cualquier CLI. |
| El modelo distingue persona y turno | [data_model.py](../app/core/data_model.py) y [restricciones](../tests/test_optimizer_constraints.py) | Los identificadores internos aún dependen de nombres y direcciones. |
| El overtime se comparte entre turnos y días | [Routing](../app/core/optimizer.py), [coordinador](../app/core/coordinator_simulator.py) y [pipeline](../tests/test_planning_pipeline.py) | Las estimaciones del CP-SAT semanal no son ese presupuesto real. |
| El rescate conserva condiciones duras | [pruebas de restricciones](../tests/test_optimizer_constraints.py), [coordinador](../tests/test_coordinator_constraints.py) y [pipeline](../tests/test_planning_pipeline.py) | Una visita puede quedar pendiente; el arrastre de día necesita una política de negocio. |
| La API mantiene resultados de planes parciales | [persistencia](../tests/test_planning_persistence.py) y [diagnóstico HTTP](../scripts/validate_local.py) | Un fallo anterior, como una sede no geocodificada o una matriz inválida, puede impedir generar el plan. |
| Hay admisión acotada y sesiones propias | [runner](../app/security/planning_jobs.py) y [pruebas](../tests/test_planning_admission.py) | Dos trabajos por proceso; cancelar HTTP no cancela el cálculo ni crea una cola persistente. |
| El entorno contempla esquema versionado y runtime sin root | [Alembic](../alembic/versions/0001_initial_schema.py), [Dockerfile](../Dockerfile) y [CI](../.github/workflows/ci.yml) | No acredita una operación de producción, disponibilidad distribuida ni reproducción binaria por hashes. |
| La demo permite contrastar resultados guardados | [orquestador](../scripts/run_demo.py), [renderer](../scripts/demo_report.py) y [pruebas](../tests/test_demo_report.py) | Usa geografía sintética y un caso mínimo; no demuestra ahorro comercial ni escala. |

## Cómo interpretar las comprobaciones

La referencia de ejecución del código documentado es el commit
[`b2e9196`](https://github.com/DomingoMr/optimis-portfolio/commit/b2e9196279f556bcddf175972f7efec443aa8fd4),
con [CI correcta en `main`](https://github.com/DomingoMr/optimis-portfolio/actions/runs/50182458428):

- 185 pruebas unitarias y de regresión en la batería del repositorio.
- Diez comprobaciones de migración sobre PostgreSQL real.
- 35 comprobaciones del recorrido HTTP con datos y proveedores geográficos sintéticos.
- Construcción de imagen y comprobaciones de Compose, esquema, PDF y acceso protegido.

Son comprobaciones de esos casos. No se ha medido cobertura del 100 %, ni se ha
demostrado optimalidad global o capacidad para un volumen comercial concreto.
La demo mínima utiliza continuidad desactivada; por sí sola no comprueba el CP-SAT
semanal. Las pruebas y limitaciones específicas se explican en cada capítulo.

Los enlaces a funciones, pruebas y configuración permiten contrastar las
explicaciones. El código y los manifiestos actuales son la referencia si en una
evolución posterior cambian los parámetros o la implementación.

## Informes de las etapas anteriores

Estos documentos conservan el diagnóstico y la evidencia de su momento. Para
operar o consultar el estado actual, utilizar los capítulos anteriores.

- [Diagnóstico inicial](DIAGNOSTICO_BLOQUE_1.md).
- [Corrección funcional](CORRECCION_FUNCIONAL_BLOQUE_2.md).
- [Seguridad](SEGURIDAD_BLOQUE_3.md).
- [Historia limpia](HISTORIA_LIMPIA.md).
- [Entorno y CI del bloque 4](ENTORNO_Y_CI_BLOQUE_4.md).

El repositorio de portfolio mantiene una historia independiente. Los respaldos y
la cuarentena locales están excluidos de Git. No forman parte del material que
se distribuye con el repositorio.
