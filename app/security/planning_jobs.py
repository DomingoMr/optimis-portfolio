"""Admisión acotada de planificaciones síncronas desde la API asíncrona.

Cada instancia pertenece a un lifespan de la aplicación y limita el trabajo a
dos ejecuciones por proceso. No hay una cola de peticiones esperando plaza.
Cancelar la petición HTTP deja de esperar el resultado, pero no detiene un hilo:
la plaza y su sesión permanecen ocupadas hasta que termina el trabajo real.
"""

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from typing import Any, Callable, Protocol

from fastapi import HTTPException, status


class JobSession(Protocol):
    def close(self) -> None:
        ...


class PlanningJobRunner:
    """Pool dedicado con admisión inmediata y sesión independiente por trabajo.

    Integración: crear en el lifespan con ``SessionLocal`` y
    ``optimizacion_service.ejecutar_optimizacion``; guardar en ``app.state``;
    esperar ``run_planning_job(proyecto_id, parametros)`` desde el router y
    ejecutar ``await shutdown()`` en el cierre. La fábrica de sesiones y el
    servicio se inyectan para evitar importar configuración o abrir BD aquí.
    """

    def __init__(
        self,
        session_factory: Callable[[], JobSession],
        planner: Callable[[JobSession, str, Any], tuple[bytes, str]],
        *,
        max_workers: int = 2,
        retry_after_seconds: int = 1,
    ):
        if max_workers < 1:
            raise ValueError("El planificador necesita al menos una plaza.")
        if retry_after_seconds < 1:
            raise ValueError("Retry-After debe ser un número positivo de segundos.")
        self._session_factory = session_factory
        self._planner = planner
        self._max_workers = max_workers
        self._retry_after_seconds = retry_after_seconds
        self._lock = Lock()
        self._active_jobs = 0
        self._closed = False
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="optimis-planning"
        )
        self._shutdown_task: asyncio.Task[None] | None = None

    @property
    def active_jobs(self) -> int:
        with self._lock:
            return self._active_jobs

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    def _execute_job(self, proyecto_id: str, parametros: Any) -> tuple[bytes, str]:
        # Creación, uso y cierre en el mismo hilo. Nunca recibir una sesión del
        # request: su dependencia podría cerrarla antes de terminar el cálculo.
        session = self._session_factory()
        try:
            return self._planner(session, proyecto_id, parametros)
        finally:
            session.close()

    def _release_slot(self, _future: Future) -> None:
        with self._lock:
            self._active_jobs -= 1

    @staticmethod
    def _retrieve_exception(future: asyncio.Future) -> None:
        # Si el cliente canceló su espera, no quedará nadie haciendo await de
        # este resultado. Consultar exception evita errores async no recogidos;
        # el await normal sigue recibiendo la excepción del servicio.
        if not future.cancelled():
            future.exception()

    async def run_planning_job(self, proyecto_id: str, parametros: Any) -> tuple[bytes, str]:
        loop = asyncio.get_running_loop()
        with self._lock:
            if self._closed:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="El planificador se está cerrando.",
                    headers={"Retry-After": str(self._retry_after_seconds)},
                )
            if self._active_jobs >= self._max_workers:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="El planificador está ocupado. Vuelve a intentarlo más tarde.",
                    headers={"Retry-After": str(self._retry_after_seconds)},
                )
            self._active_jobs += 1
            try:
                # Comprobar capacidad y enviar bajo el mismo lock evita que un
                # shutdown se interponga. Nunca se envían más trabajos que plazas.
                job = self._executor.submit(self._execute_job, proyecto_id, parametros)
            except BaseException:
                self._active_jobs -= 1
                raise

        # Un Future ya terminado ejecuta add_done_callback inmediatamente.
        # Registrarlo fuera del lock evita un deadlock en los trabajos rápidos.
        job.add_done_callback(self._release_slot)
        wrapped = asyncio.wrap_future(job, loop=loop)
        wrapped.add_done_callback(self._retrieve_exception)
        return await asyncio.shield(wrapped)

    async def shutdown(self) -> None:
        """Cierra admisiones y espera hilos/sesiones sin bloquear el event loop.

        Es idempotente. Ni un timeout ni cancelar la espera HTTP equivalen a
        cancelar el cálculo. Incluso si se cancela este cierre, primero termina
        el shutdown real del executor y después se propaga la cancelación.
        """
        with self._lock:
            self._closed = True
            if self._shutdown_task is None:
                self._shutdown_task = asyncio.create_task(asyncio.to_thread(
                    self._executor.shutdown, wait=True, cancel_futures=False
                ))
            shutdown_task = self._shutdown_task

        cancelled = False
        while True:
            try:
                await asyncio.shield(shutdown_task)
                break
            except asyncio.CancelledError:
                if shutdown_task.cancelled():
                    raise
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError
