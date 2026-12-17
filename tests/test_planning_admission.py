"""Admisión concurrente con hilos reales y sesiones sintéticas, sin BD ni red."""

import asyncio
from pathlib import Path
import sys
from threading import Barrier, Event, Lock, get_ident
import unittest
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from security.planning_jobs import PlanningJobRunner


class SyntheticSession:
    def __init__(self):
        self.created_thread = get_ident()
        self.used_thread = None
        self.closed_thread = None
        self.closed = Event()

    def close(self):
        self.closed_thread = get_ident()
        self.closed.set()


class SessionFactory:
    def __init__(self):
        self.sessions = []
        self.lock = Lock()

    def __call__(self):
        session = SyntheticSession()
        with self.lock:
            self.sessions.append(session)
        return session


class PlanningAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def wait_idle(self, runner):
        async with asyncio.timeout(5):
            while runner.active_jobs:
                await asyncio.sleep(0.001)

    async def test_two_real_workers_admit_no_additional_queue_and_own_their_sessions(self):
        factory = SessionFactory()
        barrier = Barrier(3)
        release = Event()
        request_thread = get_ident()

        def planner(session, project_id, parameters):
            session.used_thread = get_ident()
            barrier.wait(timeout=5)
            if not release.wait(timeout=5):
                raise TimeoutError("Synthetic workers were not released")
            return b"%PDF-demo", project_id + ".pdf"

        runner = PlanningJobRunner(factory, planner, retry_after_seconds=3)
        tasks = [asyncio.create_task(runner.run_planning_job(code, {}))
                 for code in ["DEMO_A", "DEMO_B"]]
        try:
            await asyncio.to_thread(barrier.wait, timeout=5)
            self.assertEqual(runner.active_jobs, 2)
            for code in ["DEMO_REJECTED_A", "DEMO_REJECTED_B"]:
                with self.assertRaises(HTTPException) as raised:
                    await runner.run_planning_job(code, {})
                self.assertEqual(raised.exception.status_code, 429)
                self.assertEqual(raised.exception.headers, {"Retry-After": "3"})
            self.assertEqual(len(factory.sessions), 2)
            self.assertTrue(all(not session.closed.is_set() for session in factory.sessions))
        finally:
            release.set()
            results = await asyncio.gather(*tasks)
            await runner.shutdown()
        self.assertEqual({name for _, name in results}, {"DEMO_A.pdf", "DEMO_B.pdf"})
        self.assertEqual(len({id(session) for session in factory.sessions}), 2)
        self.assertEqual(len({session.created_thread for session in factory.sessions}), 2)
        for session in factory.sessions:
            self.assertNotEqual(session.created_thread, request_thread)
            self.assertEqual(session.created_thread, session.used_thread)
            self.assertEqual(session.created_thread, session.closed_thread)
        self.assertEqual(runner.active_jobs, 0)

    async def test_cancelled_http_keeps_its_slot_and_session_until_worker_finishes(self):
        factory = SessionFactory()
        started = Event()
        release = Event()

        def planner(session, project_id, parameters):
            if project_id == "DEMO_BLOCKED":
                started.set()
                if not release.wait(timeout=5):
                    raise TimeoutError("Synthetic worker was not released")
            return b"%PDF-demo", project_id + ".pdf"

        runner = PlanningJobRunner(factory, planner, max_workers=1)
        task = asyncio.create_task(runner.run_planning_job("DEMO_BLOCKED", {}))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(runner.active_jobs, 1)
            self.assertFalse(factory.sessions[0].closed.is_set())
            with self.assertRaises(HTTPException) as raised:
                await runner.run_planning_job("DEMO_REJECTED", {})
            self.assertEqual(raised.exception.status_code, 429)
            self.assertEqual(len(factory.sessions), 1)
            release.set()
            await self.wait_idle(runner)
            self.assertTrue(factory.sessions[0].closed.is_set())
            self.assertEqual((await runner.run_planning_job("DEMO_RECOVERED", {}))[1],
                             "DEMO_RECOVERED.pdf")
        finally:
            release.set()
            await runner.shutdown()

    async def test_worker_failure_closes_session_releases_slot_and_preserves_error(self):
        factory = SessionFactory()

        def planner(session, project_id, parameters):
            session.used_thread = get_ident()
            if project_id == "DEMO_FAIL":
                raise ValueError("Synthetic planning failure")
            return b"%PDF-demo", "DEMO_OK.pdf"

        runner = PlanningJobRunner(factory, planner, max_workers=1)
        try:
            with self.assertRaisesRegex(ValueError, "Synthetic planning failure"):
                await runner.run_planning_job("DEMO_FAIL", {})
            self.assertEqual(runner.active_jobs, 0)
            self.assertTrue(factory.sessions[0].closed.is_set())
            await runner.run_planning_job("DEMO_OK", {})
            self.assertEqual(len(factory.sessions), 2)
            for session in factory.sessions:
                self.assertEqual(session.created_thread, session.used_thread)
                self.assertEqual(session.created_thread, session.closed_thread)
        finally:
            await runner.shutdown()

    async def test_detached_worker_exception_is_retrieved_after_http_cancellation(self):
        factory = SessionFactory()
        started = Event()
        release = Event()
        loop = asyncio.get_running_loop()
        previous_handler = loop.get_exception_handler()
        unhandled = []
        loop.set_exception_handler(lambda _loop, context: unhandled.append(context))

        def planner(session, project_id, parameters):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("Synthetic worker was not released")
            raise RuntimeError("Synthetic detached failure")

        runner = PlanningJobRunner(factory, planner, max_workers=1)
        task = asyncio.create_task(runner.run_planning_job("DEMO_FAIL", {}))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            release.set()
            await self.wait_idle(runner)
            # Dejar ejecutar los callbacks que transfieren y recogen la excepción.
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.assertTrue(factory.sessions[0].closed.is_set())
            self.assertEqual(unhandled, [])
        finally:
            release.set()
            await runner.shutdown()
            loop.set_exception_handler(previous_handler)

    async def test_session_factory_failure_and_submit_failure_restore_capacity(self):
        factory = SessionFactory()
        attempts = 0

        def sometimes_failing_factory():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("Synthetic session creation failure")
            return factory()

        runner = PlanningJobRunner(
            sometimes_failing_factory, lambda *_args: (b"%PDF-demo", "DEMO_OK.pdf"),
            max_workers=1,
        )
        try:
            with self.assertRaisesRegex(RuntimeError, "session creation failure"):
                await runner.run_planning_job("DEMO_FACTORY_FAIL", {})
            self.assertEqual(runner.active_jobs, 0)
            with patch.object(runner._executor, "submit", side_effect=RuntimeError("Synthetic submit failure")):
                with self.assertRaisesRegex(RuntimeError, "submit failure"):
                    await runner.run_planning_job("DEMO_SUBMIT_FAIL", {})
            self.assertEqual(runner.active_jobs, 0)
            await runner.run_planning_job("DEMO_OK", {})
            self.assertEqual(len(factory.sessions), 1)
            self.assertTrue(factory.sessions[0].closed.is_set())
        finally:
            await runner.shutdown()

    async def test_shutdown_waits_for_workers_and_rejects_all_new_admissions(self):
        factory = SessionFactory()
        started = Event()
        release = Event()

        def planner(*_args):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("Synthetic worker was not released")
            return b"%PDF-demo", "DEMO_OK.pdf"

        runner = PlanningJobRunner(factory, planner, max_workers=1)
        job = asyncio.create_task(runner.run_planning_job("DEMO_BLOCKED", {}))
        closing = None
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            closing = asyncio.create_task(runner.shutdown())
            await asyncio.sleep(0)
            self.assertTrue(runner.closed)
            self.assertFalse(closing.done())
            self.assertFalse(factory.sessions[0].closed.is_set())
            with self.assertRaises(HTTPException) as raised:
                await runner.run_planning_job("DEMO_REJECTED", {})
            self.assertEqual(raised.exception.status_code, 503)
            release.set()
            await job
            await closing
            await runner.shutdown()  # Cierre repetido sin recrear el executor.
            self.assertEqual(runner.active_jobs, 0)
            self.assertTrue(factory.sessions[0].closed.is_set())
            with self.assertRaises(HTTPException) as raised:
                await runner.run_planning_job("DEMO_AFTER_SHUTDOWN", {})
            self.assertEqual(raised.exception.status_code, 503)
        finally:
            release.set()
            await asyncio.gather(job, return_exceptions=True)
            if closing is not None:
                await closing
            await runner.shutdown()

    async def test_cancelling_shutdown_still_waits_for_real_worker_and_closes_session(self):
        factory = SessionFactory()
        started = Event()
        release = Event()

        def planner(*_args):
            started.set()
            if not release.wait(timeout=5):
                raise TimeoutError("Synthetic worker was not released")
            return b"%PDF-demo", "DEMO_OK.pdf"

        runner = PlanningJobRunner(factory, planner, max_workers=1)
        job = asyncio.create_task(runner.run_planning_job("DEMO_BLOCKED", {}))
        closing = None
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            closing = asyncio.create_task(runner.shutdown())
            await asyncio.sleep(0)
            closing.cancel()
            await asyncio.sleep(0)
            self.assertFalse(closing.done())
            self.assertTrue(runner.closed)
            self.assertEqual(runner.active_jobs, 1)
            release.set()
            await job
            with self.assertRaises(asyncio.CancelledError):
                await closing
            self.assertTrue(factory.sessions[0].closed.is_set())
            self.assertEqual(runner.active_jobs, 0)
        finally:
            release.set()
            await asyncio.gather(job, return_exceptions=True)
            if closing is not None:
                await asyncio.gather(closing, return_exceptions=True)
            await runner.shutdown()


if __name__ == "__main__":
    unittest.main()
