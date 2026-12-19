# Motor de planificación: funcionamiento detallado

[Índice de documentación](README.md) · [Referencia técnica](REFERENCIA_TECNICA.md)

Esta guía explica el comportamiento del código actual: qué representa, qué decide
y qué límites tiene. Los ejemplos usan personas y tiempos inventados. Sirve para
seguir una ejecución y contrastar sus resultados; no acredita ahorros,
rendimiento en empresas ni optimalidad global.

El problema consiste en asignar visitas de asistencia a trabajadores y situarlas
en una agenda compatible con horarios, desplazamientos y restricciones. Conviene
distinguir **asignar un usuario**, **programar una visita** y **medir el resultado**:
son operaciones diferentes y una asignación semanal no garantiza atender sus visitas.

## 1. Tres decisiones distintas

| Componente | Decisión | Alcance y límite |
| --- | --- | --- |
| CP-SAT semanal | Un trabajador real por usuario | Aproxima capacidad y cercanía; no construye rutas |
| Routing diario de OR-Tools | Trabajador, orden y hora de las visitas | Busca una solución dentro del tiempo disponible |
| Simulador de coordinador | Primer trabajador que admite cada visita | Heurística voraz y determinista; no optimiza globalmente |

La API utiliza por defecto `modo_planificacion="coordinador"`, continuidad
desactivada, espera máxima de 120 minutos y presupuesto extra semanal de 30 minutos.
El CP-SAT semanal solo se ejecuta con **optimizador y continuidad activa**.
`balancear_carga_semanal` afecta a esa fase, no al simulador.
Al instanciar directamente `ParametrosOptimizacion`, su continuidad predeterminada
es `True`; el servicio la establece expresamente a partir de la petición HTTP.

Fuentes: [contrato HTTP](../app/schemas/optimizacion.py#L15),
[`_ejecutar_pipeline_optimizacion`](../app/services/optimizacion_service.py#L285)
y [clases de los motores](../app/core/optimizer.py#L43).

## 2. Del beneficiario a la tarea del día

Un `Usuario` es el beneficiario, su dirección, restricciones y plan semanal.
Cada `VisitaSemanal` expresa un día, una hora deseada, duración y flexibilidad.
`GestorDatos.obtener_tareas_del_dia` convierte las visitas de ese día en
`TareaDiaria`: copia los datos necesarios y conserva su identidad de origen.
“Usuario” aquí no significa una cuenta de autenticación de la aplicación.

`TrabajadorReal` contiene nombre y turnos. Un `TrabajadorVirtual` representa
**un turno de esa misma persona**, para que Routing pueda tratarlo como vehículo.
Por ejemplo, `TRABAJADOR_A` con 08:00–12:00 y 15:00–18:00 produce dos vehículos,
`TRABAJADOR_A_Turno1` y `TRABAJADOR_A_Turno2`, con el mismo `id_real`.
Dos vehículos no equivalen a dos personas disponibles simultáneamente.

Las horas se convierten en minutos desde medianoche: 09:30 son 570 minutos.
El modelo trabaja de lunes a viernes con una plantilla diaria de turnos repetida;
no incorpora fechas de calendario, festivos, vacaciones o cambios de hora.
La API permite uno o dos turnos, ordenados y sin solaparse, dentro del mismo día.
Admite `24:00` como final de turno, pero no jornadas que crucen medianoche.

Fuentes: [`Usuario`, `VisitaSemanal` y `TareaDiaria`](../app/core/data_model.py#L31),
[`GestorDatos`](../app/core/data_model.py#L73) y
[`TrabajadorCreate.validar_turnos`](../app/schemas/trabajador.py#L31).
Prueba: [turnos invertidos, incompletos y solapados](../tests/test_input_contracts.py#L48).

### Identidad: una precondición que hay que conocer

La BD utiliza UUID, pero el adaptador no los traslada como identidad del core.
El trabajador se referencia por nombre; el usuario por `nombre.strip()|direccion.strip()`.
El identificador de visita se deriva de usuario, día, hora, duración e índice.
Cambiar esos datos o el orden de las visitas puede cambiar la identidad calculada.

El core necesita nombres de trabajadores y combinaciones nombre/dirección no ambiguos.
La BD actual no impone su unicidad; tampoco son referencias mediante claves foráneas
las listas de nombres fijos/preferidos. Duplicados, renombrados y el separador `|`
pueden causar colisiones o referencias que dejen de coincidir. No se debe presentar
esta identidad derivada como un identificador estable de negocio.
Los usuarios ORM sin visitas se omiten al construir el gestor de planificación.

Fuentes: [`generar_usuario_id` y `generar_visita_id`](../app/core/data_model.py#L85),
[`_construir_gestor_desde_bd`](../app/services/optimizacion_service.py#L211),
[modelo Trabajador](../app/db/models/trabajador.py) y [modelo Usuario](../app/db/models/usuario.py).

## 3. Recorrido de una ejecución

```mermaid
flowchart TD
  A["Datos y parámetros"] --> B["Geocodificación semanal"]
  B --> C{"Optimizador con continuidad"}
  C -->|Sí| D["Asignación CP-SAT"]
  C -->|No| E["Planificación de lunes a viernes"]
  D --> E
  E --> F["Resumen, PDF y persistencia"]
```

La entrada HTTP adapta modelos ORM; la entrada CSV adapta filas validadas.
Ambas utilizan el mismo pipeline, de modo que no mantienen algoritmos diarios distintos.
El flujo CSV genera PDF y resumen, pero no guarda una `Planificacion` en la BD.
En HTTP, el servicio rechaza proyectos sin trabajadores o sin usuarios planificables.

Cada día recibe sus visitas naturales y las pendientes que pueden reintentarse.
Se separan las tareas sin coordenadas, se calcula una matriz para las restantes y
se entrega al motor el presupuesto extra **que queda** de la semana.
Después de elegir el resultado del día se acumulan agenda, métricas y pendientes.

Fuentes: [`ejecutar_optimizacion`](../app/services/optimizacion_service.py#L55),
[`ejecutar_optimizacion_desde_csv`](../app/services/optimizacion_service.py#L135)
y [`_crear_motor_planificacion`](../app/services/optimizacion_service.py#L580).

## 4. Geocodificación y matriz de desplazamientos

El geocodificador consulta Nominatim mediante un limitador de 1,5 segundos y hasta
tres reintentos; si no obtiene coordenadas, puede recurrir a Google con una clave
configurada. Esas consultas normales pueden enviar direcciones a proveedores externos.
La demostración usa geocodificación sintética y un servidor OSRM HTTP simulado;
conserva el adaptador `MotorOSRM` y realiza peticiones HTTP reales contra ese servidor local.

El pipeline geocodifica una vez la sede y las direcciones de los usuarios.
Sin coordenadas de la sede, aborta. Una dirección individual no localizada se
registra en `sin_coord`; sus visitas no se entregan al solver ni se convierten en
viajes de duración cero. Tampoco se reintenta su geocodificación cada día.

OSRM recibe pares **longitud, latitud**, solicita una matriz `durations` en segundos
y usa perfiles `foot` para `walking` o `driving` para conducir. El servidor y su
dataset deben estar preparados para ese perfil: seleccionar un texto no crea una red peatonal.
El adaptador exige matriz cuadrada, código `Ok`, valores finitos, no negativos y
representables; rechaza `null`, errores HTTP, JSON incorrecto y redirecciones.

Los motores convierten cada tramo mediante `ceil(segundos / 60)`: 61 segundos son
2 minutos. Una ruta suma esos redondeos por tramo; no redondea una suma semanal.
El nodo 0 es un depósito ficticio. Aunque la matriz incluya la sede, el cálculo
diario considera cero el viaje sede→primer domicilio y último domicilio→sede.
No se modelan el desplazamiento desde casa del trabajador ni el regreso final.

Fuentes: [`Geocodificador.obtener_coordenadas`](../app/utils/geocoder.py#L88),
[`MotorOSRM.calcular_matriz_tiempos`](../app/core/osrm_api.py#L43) y
[`_tiempo_base_arco`](../app/core/optimizer.py#L77).
Pruebas: [matriz y valores inválidos](../tests/test_osrm_contract.py#L78),
[tramos con viaje](../tests/test_optimizer_diagnostic.py#L88).

## 5. Qué significa una ventana temporal

La ventana de inicio se calcula como `[hora deseada − flexibilidad, hora deseada + flexibilidad]`,
recortada a 00:00–24:00. Restringe **cuándo empieza la atención**; su duración se
comprueba aparte frente a la agenda y el final permitido del turno.

| Tipo | Routing normal | Routing en rescate |
| --- | --- | --- |
| `hard` | Inicio dentro de la ventana obligatoria | Conserva esa misma ventana |
| `medium` | Salirse de la ventana tiene coste | Elimina el coste de ventana blanda |
| `none` | También tiene una ventana ideal con menor coste | Elimina el coste de ventana blanda |

`none` no significa ausencia de restricciones: siguen vigentes jornada, viajes,
presupuesto extra, fijos y continuidad cuando corresponda. `hard` tampoco significa
atención garantizada: una visita puede omitirse si no se asigna de forma factible.
La API exige trabajadores fijos cuando se declara `hard`; una lista de fijos
informada con otro tipo también limita obligatoriamente los candidatos.

Ejemplo: una visita `hard` a las 09:00 con flexibilidad 15 y duración 30 puede empezar
a las 09:15 y acabar a las 09:45. Empezar a las 09:16 queda fuera de ventana.
Routing también puede adelantarla a las 08:45; el coordinador actual no adelanta
visitas antes de su hora deseada, aunque la flexibilidad lo permita.

Fuentes: [`_configurar_ventana_temporal`](../app/core/optimizer.py#L141),
[`SimuladorCoordinador._calcular_encaje`](../app/core/coordinator_simulator.py#L161)
y [validación de `hard`](../app/schemas/usuario.py#L83).
Pruebas: [límite exacto de flexibilidad](../tests/test_coordinator_constraints.py#L83),
[rescate conserva `hard`](../tests/test_optimizer_constraints.py#L105).

## 6. Trabajadores fijos, preferidos y continuidad

Los **fijos** forman un conjunto de trabajadores permitidos; no obligan a elegir
siempre el primero. Los **preferidos** orientan una elección blanda: Routing les
asigna costes y el coordinador los prueba antes. Un bloqueo de continuidad exige
un trabajador real concreto únicamente si la continuidad está activada.

Fijos y bloqueo se intersectan. Con fijos `[A]` y bloqueo `B`, la visita no puede
asignarse a B ni ignorar el bloqueo para elegir A: la intersección está vacía.
Con continuidad desactivada, el bloqueo no se impone, pero `[A]` sigue siendo obligatorio.
El argumento heredado `ignorar_quien` no permite eliminar trabajadores fijos.

Routing vincula las visitas **atendidas** del mismo usuario al trabajador real,
no al vehículo virtual. Puede atender a ese usuario por la mañana y por la tarde
con A, y omitir otra visita imposible sin obligar a omitir todas las demás.
Con continuidad semanal, el CP-SAT establece previamente el bloqueo en modo optimizador.
En coordinador, el primer trabajador que lo atiende se consolida para días posteriores.
Esa decisión voraz no se revisa conjuntamente si más adelante resulta inconveniente.
Estos bloqueos pertenecen a la ejecución; no son una asignación histórica que se
recupere automáticamente para próximas planificaciones.

Fuentes: [`_configurar_restriccion_trabajador`](../app/core/optimizer.py#L163),
[`_enforzar_continuidad_por_usuario_en_este_dia`](../app/core/optimizer.py#L194)
y [`_vehiculos_candidatos`](../app/core/coordinator_simulator.py#L117).
Pruebas: [dos turnos, mismo trabajador](../tests/test_optimizer_diagnostic.py#L106),
[omisión parcial compatible con continuidad](../tests/test_optimizer_constraints.py#L55),
[intersección fijos/bloqueo](../tests/test_optimizer_constraints.py#L125).

## 7. Asignación semanal CP-SAT: una aproximación previa

La variable booleana `x(usuario, trabajador)` indica quién se encargará del usuario.
El modelo exige exactamente un trabajador por usuario, pero no coloca sus visitas
en una secuencia ni detecta todos los solapes horarios. “Factible” se refiere a
este modelo de asignación, no a una agenda semanal ya comprobada.

Con fijos, solo considera los nombres existentes de esa lista; si no queda ninguno,
la fase semanal falla. Sin fijos, comprueba cada visita por separado frente a los
turnos, ampliando la ventana 45 minutos. Si ningún trabajador supera ese cribado,
abre los candidatos a todos y añade una advertencia. No elimina las ventanas duras
del motor diario: allí una visita incompatible continuará sin poder atenderse.

| Componente semanal | Cálculo o peso predeterminado |
| --- | --- |
| Capacidad diaria/semanal | Suma de turnos; esa suma multiplicada por cinco |
| Carga diaria aproximada | Servicio + 15 minutos por visita |
| Sobrecarga aproximada | Exceso sobre capacidad; coste 700 por minuto |
| Balanceo, si está activo | Desviación absoluta de servicio respecto al reparto proporcional a capacidad; peso 2 |
| Cercanía | Haversine al centroide del trabajador; peso 1, máximo 90 minutos |
| Preferido incumplido | 150 para `medium`, 40 en los demás tipos, sin este coste si hay fijos |

Los centroides proceden de usuarios fijos o con un único preferido. Haversine usa
4,5 km/h andando o 25 km/h conduciendo; no consulta OSRM. Sin centroide o coordenadas,
ese coste es cero. El balanceo considera minutos de servicio, no el overhead de 15.
El límite de resolución es 30 segundos y se aceptan estados `FEASIBLE` y `OPTIMAL`.
El código no expone en su resumen un certificado ni el estado de optimalidad.

Este modelo **no recibe el presupuesto semanal real de extras**: penaliza una
sobrecarga aproximada. Los motores diarios aplican después el límite duro real.
El resultado escribe `trabajador_bloqueado`; el CP-SAT no usa un bloqueo previo como
restricción de entrada. Su resumen y advertencias existen, pero el pipeline actual
no los añade al `resumen` HTTP persistido. Es una limitación de observabilidad.

Fuente: [`PlanificadorAsignacionSemanal.resolver`](../app/core/weekly_assignment.py#L181)
y [funciones de compatibilidad y centroides](../app/core/weekly_assignment.py#L110).
No hay actualmente una suite unitaria dedicada a este módulo; la demo con
continuidad desactivada no demuestra esta fase. Añadirla es una mejora pendiente.

## 8. Routing diario: tiempo, objetivo y búsqueda

Cada visita es un nodo y cada turno un vehículo. La dimensión `Time` enlaza tiempos:
`inicio siguiente = inicio actual + servicio actual + viaje + espera`.
La espera es el margen disponible entre arcos, con máximo predeterminado 120 minutos.
El horizonte diario es 1440; una atención no puede finalizar fuera de él.

El inicio del vehículo puede situarse entre principio y final de turno. Por eso
una primera visita a las 11:00 no exige modelar tres horas de espera desde las 08:00.
La espera máxima no equivale al retraso máximo permitido de una visita blanda.
Tampoco limita una pausa entre turnos distintos, que se enlazan mediante otra restricción.

El coste de arco suma servicio, viaje redondeado y posible preferencia incumplida.
Se añaden penalizaciones por omitir visitas, desviarse de ventanas blandas, extra
y cierre temprano de una ruta. Son unidades de coste del modelo, no euros.

| Penalización diaria | Normal | Rescate |
| --- | --- | --- |
| Omitir visita `hard` / `medium` / `none` | 400 000 / 200 000 / 100 000 | 1 000 000 para cualquier tipo |
| Minuto antes/después de ventana `medium` | 12 / 30 | Sin penalización de ventana |
| Minuto antes/después de ventana `none` | 3 / 7 | Sin penalización de ventana |
| Preferido incumplido `medium` / `none` | 180 / 60 | 40 / 15 |
| Minuto extra | 300 | 5, conservando el presupuesto duro |

La preferencia no añade coste si hay fijos o un bloqueo de continuidad activo.
El balance diario penaliza con 10 cada minuto de cierre anterior a `fin de turno − 60`,
cuando ese umbral supera el inicio del turno; se aplica solo en modo normal.
No es el mismo balanceo proporcional de la fase semanal. Puede añadir espera al
extremo virtual de la ruta: el texto “fin de jornada” no siempre es el fin de atención.

La primera solución usa `PARALLEL_CHEAPEST_INSERTION`; la búsqueda posterior,
`GUIDED_LOCAL_SEARCH`. El límite es 60 segundos hasta 20 tareas y 120 si son más.
Encontrar un resultado no demuestra óptimo global, y las penalizaciones finitas
no convierten la cobertura en un máximo certificado. Si no obtiene solución,
el motor devuelve las tareas como omitidas para que el pipeline las gestione.

Fuentes: [`ParametrosOptimizacion`](../app/core/optimizer.py#L10),
[`resolver`](../app/core/optimizer.py#L333) y
[`obtener_rutas_texto`](../app/core/optimizer.py#L433).
Prueba base: [hora, trabajador y duración factibles](../tests/test_optimizer_diagnostic.py#L75).

## 9. Qué hace realmente el coordinador

Ordena las tareas por hora deseada, nombre e identificador. Para cada una prueba
trabajadores en orden estable y acepta el primer encaje. No compara todas las
alternativas por distancia ni deshace visitas anteriores para reconstruir una ruta.

En modo normal hace una pasada de candidatos respetando la ventana y otra que
permite retrasos blandos; `hard` sigue dentro de ventana en ambas. En rescate permite
ese retraso blando desde la primera pasada. No utiliza los pesos 12/30 o 180/60 de
Routing: `medium` y `none` no tienen costes diferentes en esta heurística.

Su inicio es el máximo entre disponibilidad del turno, fin de atención anterior
más viaje y hora deseada. Guarda la última visita por persona real, de modo que
cambiar de turno no borra su ubicación ni su ocupación. Es determinista con la
misma lista ordenada de entradas; eso no garantiza reproducir decisiones de una
coordinación humana. Una comparación sintética favorable no acredita ahorro general.

Fuentes: [`resolver`](../app/core/coordinator_simulator.py#L64),
[`_buscar_asignacion`](../app/core/coordinator_simulator.py#L109).
Pruebas: [primer viable aunque desplace más](../tests/test_coordinator_simulator.py#L58),
[orden por hora](../tests/test_coordinator_simulator.py#L75).

## 10. Horas extra y una sola agenda por persona

El extra de un turno usado es `max(0, final de ruta − final nominal de turno)`.
Los turnos de una persona comparten presupuesto. El pipeline descuenta lo gastado
en días anteriores y pasa el resto a cada nueva resolución, incluido el rescate.
Ese presupuesto se reinicia en cada ejecución; no se descuenta del historial de planes.
Si se usa un motor directamente sin mapa de presupuestos, su valor es 30 minutos
por persona para ese día; solo el pipeline lo convierte en un límite semanal.
`overtime_rescate_max_min=240` se conserva por compatibilidad, pero no concede ese margen.

Ejemplo: un turno 08:00–09:00 atiende el lunes de 08:00 a 09:30. Consume los
30 minutos semanales. Otra visita de 90 minutos el martes en el mismo turno no
puede generar otros 30; puede quedar pendiente aunque antes se atendiera la del lunes.
Del mismo modo, dos turnos que necesitan 30 + 30 minutos no caben con presupuesto 30.

La agenda real enlaza el final del último **servicio** de un turno con el primero
del siguiente turno usado, añadiendo su viaje. No usa una espera ficticia del fin
virtual. Los turnos vacíos se saltan. Ese tramo se registra con `entre_turnos=True`.
Routing lo usa para factibilidad y métricas, pero no añade un coste propio de ese
tramo al objetivo de arcos por vehículo. La pausa puede absorber el desplazamiento;
el código no lo convierte automáticamente en tiempo extra ni en un cómputo laboral legal.

Ejemplo: atención 08:30–09:00 y otra a las 10:00 en un segundo turno. Un viaje
de 60 minutos permite ambas; uno de 61 no. No basta con que los turnos nominales
no se solapen. La restricción es física: atención terminada + viaje ≤ siguiente inicio.

Fuentes: [`_enforzar_presupuesto_extra`](../app/core/optimizer.py#L246),
[`_enforzar_agenda_por_trabajador`](../app/core/optimizer.py#L264).
Pruebas: [presupuesto entre días](../tests/test_planning_pipeline.py#L64),
[dos turnos con presupuesto compartido](../tests/test_optimizer_constraints.py#L77),
[viaje justo factible](../tests/test_optimizer_constraints.py#L137),
[viaje imposible](../tests/test_optimizer_constraints.py#L152).

## 11. Rescate, elección de fase y arrastres

Si la fase normal omite visitas, el pipeline vuelve a resolver **todo el conjunto
diario**, con costes blandos distintos y el mismo presupuesto disponible.
No añade una agenda independiente sobre la ya calculada. Conserva ventanas `hard`,
fijos, continuidad, horizonte y ausencia de solapes.

Compara candidatos mediante la tupla: número de visitas, menos extra, menos suma
de desviaciones absolutas y menos desplazamiento. Es una comparación lexicográfica:
primero manda la cobertura; con empate, el siguiente criterio. Un empate completo
conserva la fase normal. No compara directamente objetivos internos con pesos distintos.
`rescatadas` mide la reducción de omisiones entre fases de ese día.

Las omitidas pueden volver a intentarse el siguiente día sin visita natural de ese
usuario; si ya tiene visita natural, se posponen. Conservan identificador, hora,
duración, ventana y restricciones; `dia_original` permite señalar de dónde procedían.
Por ejemplo, una visita del lunes a las 09:00 puede acabar atendida el martes a
las 09:00. Una ventana `hard` conservada no conserva, por sí sola, el día original.

Este cambio de día requiere una política asistencial explícita antes de un uso real.
No hay modelado de consentimiento, separación mínima entre atenciones o caducidad.
Los arrastres acumulados pueden coincidir después en un día sin visita natural.
Las tareas sin coordenadas se notifican aparte; no entran en esta cola de rescate.

`arrastres` registra el primer arrastre de cada tarea, aunque luego se atienda;
`rescate_info` contiene pendientes finales. Sumar `resumen_dias.total` duplica intentos
de una visita arrastrada: para demanda original usar `visitas_planificadas_usuario`,
y para atención realizada, los contadores de `stats_usuarios`.

Fuentes: [`_ejecutar_pipeline_optimizacion`](../app/services/optimizacion_service.py#L285),
[`_puntuacion_plan_diario`](../app/services/optimizacion_service.py#L571).
Pruebas: [rescate no sustituye un resultado mejor](../tests/test_planning_pipeline.py#L87),
[fijo imposible permanece pendiente](../tests/test_planning_pipeline.py#L79).

## 12. Leer las salidas sin confundirlas con ahorros

Cada motor produce rutas por turno, visitas realizadas, omitidas, extras, turnos
usados y tramos. `asignaciones_dia_detalle` contiene el conjunto real de trabajadores
por usuario; es la referencia para validar continuidad. En el coordinador sin
continuidad, `asignaciones_dia` puede retener el primero aunque haya intervenido más de uno.

Las estadísticas suman atención, desviación absoluta, salidas de ventana y preferidos
incumplidos. `usuarios_sin_visita` significa ninguna atención en la semana; no identifica
por sí solo a quienes recibieron algunas visitas y conservaron otras pendientes.
Los minutos de jornada son la duración nominal completa de cada turno que tuvo
alguna visita, una sola vez por día; no solo el intervalo entre primera y última atención.

La ocupación es `(asistencia + desplazamiento) / jornada nominal usada × 100`.
El tiempo no ocupado es la diferencia con esa jornada. Puede ser negativo, y la
ocupación superar 100 %; no se recorta. Las pausas entre turnos no están en el
denominador, mientras su viaje sí puede aparecer en el numerador.

Ejemplo: A tiene 480 minutos de jornada, 120 de asistencia y 30 de viaje; B tiene
300, 60 y 0. La ocupación total es `210 / 780 = 26,9 %`. La media de ocupaciones
individuales es `25,6 %`: son preguntas distintas, no cifras intercambiables.
Ninguna representa ahorro frente a un plan anterior sin medir esa referencia.

Fuentes: [`_acumular_stats_jornada`](../app/services/optimizacion_service.py#L683),
[`_calcular_metricas_comerciales`](../app/services/optimizacion_service.py#L727).
Pruebas: [totales frente a medias](../tests/test_metricas_comerciales.py#L14),
[sobreocupación visible](../tests/test_metricas_comerciales.py#L52).

## 13. PDF, JSON y transacción

El PDF combina resumen, métricas y agenda por trabajador. Usa fuentes incluidas en
el repositorio; la agenda mide el texto envuelto y continúa en páginas adicionales
repitiendo las cabeceras, sin truncar visitas. Las pruebas contrastan el texto
completo y los límites de las cajas con nombres, acentos y líneas largas. Las tablas
de resumen mantienen sus abreviaciones; la conservación completa se refiere a la agenda.

En HTTP se genera en un fichero temporal, se lee a bytes y se elimina en `finally`.
Solo después se guarda la planificación; si falla la persistencia, no se responde
como si la ejecución se hubiera almacenado correctamente.

`Planificacion` conserva parámetros, calendario de textos y resumen JSON. La limpieza
recursiva convierte dataclasses a campos, sets a listas ordenadas por `repr`, tuplas
a listas y fechas a ISO. Así también se guardan las visitas pendientes o sin coordenadas.
Ante `SQLAlchemyError`, se ejecuta rollback y se lanza un error controlado.

La BD no almacena el PDF binario, la matriz OSRM ni un snapshot completo de entradas.
Tampoco conserva una agenda normalizada de todas las visitas realizadas: sus horas
aparecen en el texto y sus agregados en el resumen. Repetir una ejecución histórica
idéntica requiere más información; los parámetros guardados no bastan por sí solos.

Fuentes: [`crear_pdf_horarios`](../app/utils/pdf_generator.py#L617),
[`_persistir_planificacion`](../app/services/optimizacion_service.py#L807).
Pruebas: [serialización de pendientes](../tests/test_planning_persistence.py#L48),
[rollback y reutilización de sesión](../tests/test_planning_persistence.py#L63),
[paginación de agenda larga](../tests/test_pdf_functional.py#L54).

## 14. Trazabilidad del cálculo y evolución

El recorrido de una visita conecta su UUID HTTP con la tarea del motor, su ventana
horaria y el trabajador asignado. La factibilidad incluye el tiempo necesario para
llegar al siguiente domicilio, también entre turnos de la misma persona. La
asignación aproximada de CP-SAT, la búsqueda Routing y la decisión voraz del
simulador intervienen en fases distintas.

La interpretación de un resultado depende de si la visita es original o reintentada,
del origen de los tiempos de viaje, de la jornada utilizada como denominador y de
las visitas pendientes o sin coordenadas. La demo de dos usuarios valida un
recorrido real de API/BD/PDF con geografía simulada; no es un benchmark.

Las siguientes son **mejoras futuras**, no capacidades ya implementadas: identidad
estable por UUID y referencias verificadas; política explícita para cambiar días;
tests específicos del CP-SAT semanal; publicación de sus advertencias y estado;
reoptimización conjunta cuando un bloqueo semanal perjudica cobertura; cómputo
laboral acordado para pausas/viajes; y snapshots versionados con agenda estructurada.
Estas propuestas se distinguen del comportamiento actual descrito y comprobado en el repositorio.
