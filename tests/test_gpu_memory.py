"""Tests for the GPU memory coordinator with a controlled memory reader and controlled processes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import itertools
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
import types
import unittest
import weakref
from unittest.mock import MagicMock, patch

import grpc

from dictator.alignment import whisperx_backend
from dictator.alignment.models import SUPPORTED_ALIGNMENT_LANGUAGES
from dictator.runtime import CanceledError, DependencyError, ProcessingError, SpeechExecutionRuntime
from dictator.runtime import gpu_memory as gpu_memory_module
from dictator.runtime import jobs, termination
from dictator.runtime.cancellation import cancellable_lock, never_stop, request_stop_check, stop_check_scope
from dictator.runtime.main_process_models import MainProcessModels
from dictator.runtime.gpu_memory import (
    HIGGS_TTS3,
    POCKET_TTS,
    GpuMemory,
    GpuMemoryBusy,
    GpuMemoryConfig,
    GpuMemoryCoordinator,
    read_gpu_memory,
    whisper_model_name,
)
from dictator.synthesis.models import SynthesisEngine, SynthesisRequest
from dictator.transport.grpc.base import BaseServicer
from dictator.transport.grpc.config import ServerConfig

from gpu_memory_fakes import WHISPERX, Background, FakeGpu, FakePool, wait_until
from pocket_tts_fakes import FakePocketBackend

LARGE = "whisper/large-v3"


def load(coordinator, model, should_stop=never_stop):
    with coordinator.resident_load(model, should_stop):
        pass


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.gpu = FakeGpu()
        self.coordinator = self.gpu.coordinator()
        self.pool = FakePool(self.gpu)
        self.coordinator.add_pool(self.pool)

    def test_a_model_loads_without_a_stop_when_the_memory_is_sufficient(self):
        self.pool.add("higgs", 1.0)
        with self.assertLogs(level="INFO") as logs:
            load(self.coordinator, WHISPERX)
        self.assertEqual(self.pool.stopped, [])
        self.assertEqual(self.coordinator.resident_mib, 2_000)
        self.assertIn("loading gpu model whisperx/base: 10000 MiB free, 2500 MiB required", logs.output[0])
        self.assertRegex(logs.output[1], r"loaded model whisperx/base in \d+\.\d s, 10000 MiB of gpu memory free")

    def test_the_idle_process_with_the_oldest_last_use_stops(self):
        workers = FakePool(self.gpu, POCKET_TTS)
        self.coordinator.add_pool(workers)
        self.pool.add("higgs", 3.0)
        for name, last_used in (("new", 4.0), ("old", 1.0), ("active", 0.5)):
            workers.add(name, last_used, idle=name != "active")
        self.gpu.free_mib = 2_000
        with self.assertLogs(level="INFO") as logs:
            load(self.coordinator, WHISPERX)
        self.assertEqual((workers.stopped, self.pool.stopped), (["old"], []))
        self.assertIn("stopped gpu model pocket_tts: whisperx/base needs its memory and 2000 MiB was free", logs.output[0])

    def test_the_requirement_of_a_process_counts_when_its_current_use_is_small(self):
        self.pool.add("higgs", 1.0)
        self.gpu.free_mib = 20_000
        load(self.coordinator, LARGE)
        self.assertEqual(self.pool.stopped, [])
        load(self.coordinator, WHISPERX)
        self.assertEqual(self.pool.stopped, ["higgs"])

    def test_an_active_process_finishes_before_it_stops(self):
        self.pool.add("higgs", 1.0, idle=False)
        self.gpu.free_mib = 9_000
        waiting = Background(load, self.coordinator, LARGE)
        waiting.join(0.3)
        self.assertTrue(waiting.is_alive())
        self.assertEqual(self.pool.stopped, [])
        self.pool.running["higgs"] = (2.0, True)
        waiting.finish()
        self.assertEqual(self.pool.stopped, ["higgs"])

    def test_requests_start_in_arrival_order_and_a_canceled_request_leaves(self):
        order = []
        first = self.coordinator.turn()

        def request(name, should_stop=never_stop):
            with self.coordinator.turn(should_stop):
                order.append(name)

        canceled = threading.Event()
        requests = {}
        for position, (name, check) in enumerate(
            (("second", never_stop), ("canceled", canceled.is_set), ("third", never_stop)), start=2
        ):
            requests[name] = Background(request, name, check)
            wait_until(lambda: len(self.coordinator._turns) == position)
        with self.assertRaises(GpuMemoryBusy):
            self.coordinator.turn(wait=False)
        canceled.set()
        with self.assertRaises(CanceledError) as error:
            requests["canceled"].finish()
        self.assertEqual(error.exception.code, "dictator.runtime.canceled")
        first.end()
        first.end()
        requests["second"].finish()
        requests["third"].finish()
        self.assertEqual(order, ["second", "third"])

    def test_a_cancellation_ends_the_wait_for_memory(self):
        self.pool.add("higgs", 1.0, idle=False)
        self.gpu.free_mib = 0
        with self.assertRaises(CanceledError):
            load(self.coordinator, LARGE, lambda: True)
        self.assertEqual(len(self.coordinator._turns), 0)

    def test_memory_that_cannot_become_sufficient_gives_a_typed_error_before_a_stop(self):
        coordinator = self.gpu.coordinator(**{"whisper/medium": 15_000})
        coordinator.add_pool(self.pool)
        load(coordinator, LARGE)
        self.pool.add("higgs", 1.0)
        with self.assertRaisesRegex(DependencyError, "needs 15500 MiB of GPU memory, but only 15000 MiB") as error:
            load(coordinator, "whisper/medium")
        self.assertEqual(error.exception.code, "dictator.runtime.gpu_memory_unavailable")
        self.assertEqual(self.pool.stopped, [])
        with self.assertRaisesRegex(DependencyError, "only 100 MiB can become free"):
            load(FakeGpu(free_mib=100).coordinator(), LARGE)

    def test_a_load_that_must_not_wait_never_stops_a_process(self):
        self.pool.add("higgs", 1.0)
        self.gpu.free_mib = 0
        with self.coordinator.turn(wait=False) as turn, self.assertRaises(GpuMemoryBusy):
            turn.make_room(POCKET_TTS)
        self.assertEqual(self.pool.stopped, [])

    def test_a_failed_load_does_not_count(self):
        with self.assertRaisesRegex(ValueError, "damaged"), self.coordinator.resident_load(LARGE):
            raise ValueError("damaged")
        self.assertEqual(self.coordinator.resident_mib, 0)
        load(self.coordinator, LARGE)

    def release_later(self, *steps):
        """Set the free memory after delays, as the driver does."""
        for delay, free_mib in steps:
            timer = threading.Timer(delay, setattr, (self.gpu, "free_mib", free_mib))
            timer.start()
            self.addCleanup(timer.join)

    def test_the_memory_of_a_stopped_process_is_free_before_the_load(self):
        self.pool.add("higgs", 1.0)
        workers = FakePool(self.gpu, POCKET_TTS)
        self.coordinator.add_pool(workers)
        workers.add("worker", 2.0)
        self.gpu.free_mib = 1_000

        def stop(process):
            del self.pool.running[process]
            self.release_later((0.2, 8_000), (0.7, 15_000))
            return True

        self.pool.unload_idle_model = stop
        with self.coordinator.resident_load(LARGE):
            self.assertEqual(self.gpu.free_mib, 15_000)
        self.assertEqual(workers.stopped, [])

    def test_a_load_waits_for_the_memory_of_a_process_that_its_pool_stopped(self):
        self.gpu.free_mib = 1_000
        self.coordinator.model_unloaded(HIGGS_TTS3, "it ended")
        self.release_later((0.2, 15_000))
        load(self.coordinator, LARGE)
        self.gpu.free_mib = 1_000
        with patch.object(gpu_memory_module, "RELEASE_TIMEOUT_SECONDS", 0.1):
            with self.assertRaisesRegex(DependencyError, "only 1000 MiB can become free"):
                load(self.coordinator, WHISPERX)

    def test_the_next_process_stops_when_the_memory_does_not_come_back(self):
        workers = FakePool(self.gpu, POCKET_TTS)
        self.coordinator.add_pool(workers)
        workers.add("first", 1.0)
        self.pool.add("higgs", 2.0)
        self.gpu.free_mib = 9_000
        stop = workers.unload_idle_model

        def stop_without_release(process):
            free = self.gpu.free_mib
            stop(process)
            self.gpu.free_mib = free
            return True

        workers.unload_idle_model = stop_without_release
        with patch.object(gpu_memory_module, "RELEASE_SETTLE_SECONDS", 0.1):
            load(self.coordinator, LARGE)
        self.assertEqual((workers.stopped, self.pool.stopped), (["first"], ["higgs"]))

    def test_small_changes_of_other_programs_do_not_delay_the_next_stop(self):
        workers = FakePool(self.gpu, POCKET_TTS)
        self.coordinator.add_pool(workers)
        for name in ("first", "second"):
            workers.add(name, 1.0)
        self.gpu.free_mib = 7_600
        read, readings = self.gpu.read, itertools.count()

        def read_with_noise():
            memory = read()
            return GpuMemory(memory.free_mib + next(readings) % 2, memory.total_mib)

        self.coordinator.read_memory = read_with_noise
        started = time.monotonic()
        with patch.object(gpu_memory_module, "RELEASE_SETTLE_SECONDS", 0.1):
            load(self.coordinator, LARGE)
        self.assertEqual(workers.stopped, ["first", "second"])
        self.assertLess(time.monotonic() - started, 5)

    def test_a_process_that_a_request_took_does_not_stop(self):
        self.pool.add("higgs", 1.0)
        self.gpu.free_mib = 1_000
        attempts = []

        def refuse(process):
            attempts.append(process)
            self.gpu.free_mib = 20_000
            self.pool.running.clear()
            return False

        self.pool.unload_idle_model = refuse
        load(self.coordinator, LARGE)
        self.assertEqual(attempts, ["higgs"])

    def test_higgs_gets_the_memory_that_repeated_long_requests_use(self):
        """Higgs used 14545 MiB on the production GPU after long requests with different reference clips (B005)."""
        higgs_peak_mib, reserve_mib = 14_545, 512
        coordinator = GpuMemoryCoordinator(GpuMemoryConfig(), read_memory=self.gpu.read)
        workers = FakePool(self.gpu, POCKET_TTS)
        coordinator.add_pool(workers)
        workers.add("idle", 1.0)
        self.gpu.free_mib = higgs_peak_mib + reserve_mib - 1
        load(coordinator, HIGGS_TTS3)
        self.assertEqual(workers.stopped, ["idle"])

    def test_a_model_without_a_requirement_gives_a_typed_error(self):
        with self.assertRaises(DependencyError) as error:
            load(self.coordinator, "whisper/tiny")
        self.assertEqual(error.exception.code, "dictator.runtime.gpu_memory_requirement_missing")

    def test_a_host_without_a_gpu_has_no_limit(self):
        coordinator = GpuMemoryCoordinator(GpuMemoryConfig(requirements_mib={}), read_memory=lambda: None)
        with self.assertLogs(level="INFO") as logs:
            load(coordinator, LARGE)
        self.assertEqual(coordinator.resident_mib, 0)
        self.assertRegex(logs.output[0], "loaded model whisper/large-v3 in .* s, no gpu")

    def test_the_reader_reports_the_gpu_memory(self):
        cuda = types.SimpleNamespace(is_available=lambda: False)
        with patch.dict(sys.modules, {"torch": types.SimpleNamespace(cuda=cuda)}):
            self.assertIsNone(read_gpu_memory())
            cuda.is_available = lambda: True
            cuda.mem_get_info = lambda: (3 * 2**20, 5 * 2**20)
            self.assertEqual(read_gpu_memory(), GpuMemory(free_mib=3, total_mib=5))
            cuda.mem_get_info = MagicMock(side_effect=RuntimeError("driver"))
            with self.assertRaisesRegex(DependencyError, "did not report its free memory: driver"):
                read_gpu_memory()

    def test_whisper_sizes_share_the_requirement_of_their_model(self):
        names = {size: whisper_model_name(size) for size in ("base.en", "large", "large-v3-turbo", "medium")}
        self.assertEqual(
            names,
            {"base.en": "whisper/base", "large": LARGE, "large-v3-turbo": "whisper/turbo", "medium": "whisper/medium"},
        )
        self.assertLessEqual(set(gpu_memory_module.MEASURED_REQUIREMENTS_MIB), set(gpu_memory_module.MODEL_NAMES))


class PocketMemoryTests(unittest.TestCase):
    def setUp(self):
        self.gpu = FakeGpu()
        self.coordinator = self.gpu.coordinator()
        self.pool = FakePocketBackend(max_workers=4, gpu_memory=self.coordinator)

    def session(self, language, should_stop=never_stop):
        return self.pool.open_session(
            SynthesisRequest(
                engine=SynthesisEngine.POCKET_TTS, speaker_wav=None, text="", language_code=language, cap_seconds=None
            ),
            should_stop,
        )

    def test_an_open_session_keeps_the_process_of_its_language(self):
        session = self.session("en")
        session.synthesise_chunk("Good evening.")
        (process,) = self.pool.loaded_models()
        self.assertFalse(process.idle)
        self.assertFalse(self.pool.unload_idle_model(process.handle))
        session.close()
        (process,) = self.pool.loaded_models()
        self.assertTrue(process.idle)
        self.assertTrue(self.pool.unload_idle_model(process.handle))
        self.assertTrue(process.handle.closed)
        self.assertEqual((self.pool.loaded_models(), self.pool._live["en"]), ((), 0))
        self.assertFalse(self.pool.unload_idle_model(process.handle))
        self.session("en").synthesise_chunk("Good evening.")
        self.assertEqual(len(self.pool.workers), 2)

    def test_a_different_language_does_not_replace_the_last_process_of_an_open_session(self):
        pool = FakePocketBackend(max_workers=1)
        self.pool = pool
        english = self.session("en")
        english.synthesise_chunk("Good evening.")
        french = Background(self.session("fr").synthesise_chunk, "Bonsoir.")
        french.join(0.3)
        self.assertTrue(french.is_alive())
        english.synthesise_chunk("Good night.")
        english.close()
        french.finish()
        self.assertEqual([worker.language for worker in pool.workers], ["en", "fr"])

    def test_a_surplus_process_of_an_open_session_can_stop(self):
        self.session("en")
        workers = [self.pool._acquire("en", never_stop) for _ in range(2)]
        self.pool._release("en", workers[0])
        self.assertTrue(self.pool.unload_idle_model(workers[0]))
        self.pool._release("en", workers[1])
        self.assertFalse(self.pool.unload_idle_model(workers[1]))

    def test_a_second_process_does_not_wait_for_memory(self):
        first = self.pool._acquire("en", never_stop)
        self.gpu.free_mib = 1_000
        second = Background(self.pool._acquire, "en", never_stop)
        wait_until(lambda: self.pool._refused)
        self.assertEqual(self.pool._live["en"], 1)
        self.pool._release("en", first)
        self.assertIs(second.finish(), first)
        self.assertEqual((len(self.pool.workers), self.pool._refused), (1, set()))

    def test_a_refused_chunk_starts_a_process_after_the_last_one_ended(self):
        first = self.pool._acquire("en", never_stop)
        self.gpu.free_mib = 1_000
        second = Background(self.pool._acquire, "en", never_stop)
        wait_until(lambda: self.pool._refused)
        first.alive = False
        self.pool._release("en", first)
        self.gpu.free_mib = 20_000
        self.assertIsNot(second.finish(), first)

    def test_the_first_process_of_a_language_waits_for_memory(self):
        other = FakePool(self.gpu)
        self.coordinator.add_pool(other)
        other.add("higgs", 1.0)
        self.gpu.free_mib = 0
        self.session("en").synthesise_chunk("Good evening.")
        self.assertEqual(other.stopped, ["higgs"])

    def test_a_failed_memory_report_stops_the_new_process(self):
        with patch.object(self.coordinator, "read_memory", side_effect=[self.gpu.read(), DependencyError("code", "driver")]):
            with self.assertRaisesRegex(DependencyError, "driver"):
                self.pool.speak("en", "Good evening.")
        self.assertTrue(self.pool.workers[0].closed)
        self.assertEqual((self.pool._live["en"], self.pool.loaded_models()), (0, ()))


    def test_a_replaced_process_stays_in_the_list_until_its_end(self):
        pool = FakePocketBackend(max_workers=1, gpu_memory=self.coordinator)
        pool.speak("en", "Good evening.")
        (worker,) = pool.workers
        listed = []
        worker.close = lambda: listed.extend(pool.loaded_models())
        with self.assertLogs(level="INFO") as logs:
            pool.speak("fr", "Bonsoir.")
        self.assertEqual([(process.handle, process.idle) for process in listed], [(worker, False)])
        self.assertEqual([process.handle for process in pool.loaded_models()], [pool.workers[1]])
        self.assertIn("stopped gpu model pocket_tts: another language replaced it", "".join(logs.output))

    def test_a_failed_process_does_not_count_as_the_process_of_an_open_session(self):
        self.session("en")
        workers = [self.pool._acquire("en", never_stop) for _ in range(2)]
        self.pool._release("en", workers[1])
        self.pool._release("en", workers[0])
        attempts = []
        workers[1].error = ValueError("broken")
        workers[1].close = lambda: attempts.append(self.pool.unload_idle_model(workers[0]))
        with self.assertRaisesRegex(ValueError, "broken"):
            self.pool.speak("en", "Good evening.")
        self.assertEqual(attempts, [False])
        self.assertEqual([process.handle for process in self.pool.loaded_models()], [workers[0]])

    def test_a_replacement_waits_for_the_memory_of_the_old_process(self):
        pool = FakePocketBackend(max_workers=1, gpu_memory=self.coordinator)
        pool.speak("en", "Good evening.")
        self.gpu.free_mib = 600
        timer = threading.Timer(0.3, setattr, (self.gpu, "free_mib", 1_600))
        pool.workers[0].close = timer.start
        pool.speak("fr", "Bonsoir.")
        self.assertEqual(self.gpu.free_mib, 1_600)


class RequestCancellationTests(unittest.TestCase):
    def test_a_canceled_request_leaves_a_model_lock(self):
        lock = threading.Lock()
        with lock, self.assertRaises(CanceledError), cancellable_lock(lock, lambda: True):
            self.fail("the lock was not free")
        with cancellable_lock(lock, lambda: True):
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())

    def test_the_scope_ends_with_the_request(self):
        with stop_check_scope(lambda: True):
            self.assertTrue(request_stop_check()())
        self.assertIs(request_stop_check(), never_stop)

    def test_a_request_scope_reads_the_deadline_and_the_connection(self):
        context = MagicMock()
        context.is_active.return_value = True
        context.time_remaining.return_value = 10.0
        service_context = MagicMock(auth_token=None)
        with BaseServicer(service_context)._request_scope(context):
            self.assertFalse(request_stop_check()())
            context.time_remaining.return_value = 0
            self.assertTrue(request_stop_check()())
            context.time_remaining.return_value = None
            context.is_active.return_value = False
            self.assertTrue(request_stop_check()())
            context.is_active.return_value = True

    def test_a_termination_signal_runs_the_exit_actions_and_ends_the_program(self):
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        handlers = []
        action = MagicMock(side_effect=lambda: handlers.append(signal.getsignal(signal.SIGTERM)))
        termination.add_exit_action(action)
        self.addCleanup(termination.remove_exit_action, action)
        with patch.object(termination.os, "_exit") as end:
            termination.exit_on_termination()
            signal.raise_signal(signal.SIGTERM)
        end.assert_called_once_with(143)
        self.assertEqual(handlers, [signal.SIG_IGN])
        termination.remove_exit_action(action)
        termination.remove_exit_action(action)
        termination.run_exit_actions()
        action.assert_called_once()

    def test_a_job_scope_reads_the_job_state(self):
        store = MagicMock()
        store.get.return_value.state = jobs.JobState.RUNNING
        checks = []

        class Manager(jobs._QueuedJobManager):
            def _run_job(self, job_id, prepared):
                checks.append(request_stop_check()())
                store.get.return_value.state = jobs.JobState.CANCELED
                checks.append(request_stop_check()())

        manager = Manager(job_store=store, max_workers=1, max_pending_jobs=1, thread_name_prefix="test")
        manager._run_job_wrapper("job", None)
        manager._executor.shutdown()
        self.assertEqual(checks, [False, True])


class Tensors:
    """An object that a weak reference can observe."""


class RuntimeLoadTests(unittest.TestCase):
    """The models of the main process load in the turns of the coordinator."""

    def setUp(self):
        self.gpu = FakeGpu()
        self.runtime = SpeechExecutionRuntime()
        self.coordinator = self.gpu.coordinator(pyannote=1_500)
        self.released = []
        self.models = MainProcessModels(self.coordinator, release_memory=lambda: self.released.append(True))
        self.runtime._main_process_models = self.models

    def run_model(self, name, work=lambda model: model, load=object):
        return self.models.run(name, name, load, work, never_stop)

    def test_each_handle_loads_its_model_once(self):
        whisper, pipeline = MagicMock(), MagicMock()
        transcription = types.ModuleType("dictator.transcription.service")
        transcription.load_whisper_model = MagicMock(return_value=whisper)
        extraction = types.ModuleType("dictator.extraction.service")
        extraction.load_diarization_pipeline = MagicMock(return_value=pipeline)
        extraction.require_diarization_token = MagicMock(side_effect=(RuntimeError("HF_TOKEN is missing"), None, None))
        fakes = {"dictator.transcription.service": transcription, "dictator.extraction.service": extraction}
        align = MagicMock()
        with patch.dict(sys.modules, fakes):
            with self.assertRaisesRegex(RuntimeError, "HF_TOKEN"):
                self.runtime.get_diarization_pipeline()
            for _ in range(2):
                self.assertIs(
                    self.runtime.get_whisper_model("large").transcribe("samples", language="en"),
                    whisper.transcribe.return_value,
                )
                self.assertIs(self.runtime.get_diarization_pipeline()("audio"), pipeline.return_value)
                self.runtime._run_alignment_model("en", "cuda", align.load, align.work)
        transcription.load_whisper_model.assert_called_once_with("large")
        whisper.transcribe.assert_called_with("samples", language="en")
        extraction.load_diarization_pipeline.assert_called_once_with()
        align.load.assert_called_once_with()
        align.work.assert_called_with(align.load.return_value)
        self.assertEqual([loaded.model for loaded in self.models.loaded_models()], [LARGE, "pyannote", WHISPERX])
        self.assertTrue(all(loaded.idle for loaded in self.models.loaded_models()))
        self.assertEqual(len(self.released), 6)

    def test_an_idle_model_unloads_for_a_different_model(self):
        model = Tensors()
        model.itself = model
        reference = weakref.ref(model)
        models = [model]
        del model
        self.run_model(LARGE, lambda _model: None, models.pop)
        self.assertIsNotNone(reference())
        self.gpu.free_mib = 13_000
        self.released.clear()

        def release():
            self.released.append(reference() is None)
            self.gpu.free_mib = 24_000

        self.models._release_memory = release
        with self.assertLogs(level="INFO") as logs:
            load(self.coordinator, HIGGS_TTS3)
        self.assertEqual(self.released, [True])
        self.assertEqual(self.models.loaded_models(), ())
        self.assertIn(f"stopped gpu model {LARGE}: higgs_tts3 needs its memory", "\n".join(logs.output))

    def test_a_model_in_use_does_not_unload(self):
        self.gpu.free_mib = 13_000
        started, finish = threading.Event(), threading.Event()

        def work(_model):
            started.set()
            finish.wait(5)
            return "text"

        using = Background(self.run_model, LARGE, work)
        self.assertTrue(started.wait(5))
        self.assertFalse(self.models.unload_idle_model(LARGE))
        self.models._release_memory = lambda: setattr(self.gpu, "free_mib", 24_000)
        loading = Background(load, self.coordinator, HIGGS_TTS3)
        time.sleep(0.05)
        self.assertTrue(loading.is_alive())
        self.assertEqual(len(self.models.loaded_models()), 1)
        finish.set()
        self.assertEqual(using.finish(), "text")
        loading.finish()

    def test_one_model_does_the_work_of_one_request_at_a_time(self):
        loads, active = [], []

        def work(_model):
            active.append(True)
            self.assertEqual(len(active), 1)
            time.sleep(0.02)
            active.pop()

        requests = [Background(self.run_model, LARGE, work, lambda: loads.append(True)) for _ in range(3)]
        for request in requests:
            request.finish()
        self.assertEqual(loads, [True])

    def test_a_canceled_request_does_not_wait_for_a_model_in_use(self):
        started, finish = threading.Event(), threading.Event()
        using = Background(self.run_model, LARGE, lambda _model: (started.set(), finish.wait(5)))
        self.assertTrue(started.wait(5))
        with self.assertRaises(CanceledError):
            self.models.run(LARGE, LARGE, object, MagicMock(), lambda: True)
        finish.set()
        using.finish()
        self.assertTrue(self.models.loaded_models()[0].idle)

    def test_a_model_unloads_while_the_last_request_returns(self):
        model = Tensors()
        reference, models = weakref.ref(model), [model]
        del model
        lease = self.models._lease(LARGE, LARGE, models.pop, never_stop)
        lease.leases = 0
        self.assertTrue(self.models.unload_idle_model(LARGE))
        self.assertIsNone(reference())

    def test_requests_with_two_models_in_opposite_order_do_not_wait_for_each_other(self):
        self.models._release_memory = lambda: None
        self.coordinator = self.gpu.coordinator(pyannote=20_000)
        self.models = MainProcessModels(self.coordinator, release_memory=lambda: None)

        def use(*names):
            return [self.run_model(name, lambda _model: time.sleep(0.01)) for name in names]

        with patch.object(gpu_memory_module, "RELEASE_SETTLE_SECONDS", 0):
            requests = [Background(use, LARGE, "pyannote"), Background(use, "pyannote", LARGE)]
            for request in requests:
                request.finish()

    def test_a_failure_releases_its_tensors_before_the_memory_returns_to_the_driver(self):
        references, reachable = [], []
        self.models._release_memory = lambda: reachable.append([reference() is not None for reference in references])

        def fail(*_model):
            tensors = Tensors()
            tensors.itself = tensors
            references.append(weakref.ref(tensors))
            try:
                raise MemoryError("the GPU has no memory")
            except MemoryError as exc:
                raise ValueError("broken") from exc

        for load_model, work in ((fail, MagicMock()), (object, fail)):
            references.clear()
            reachable.clear()
            with self.subTest(work=work), self.assertRaisesRegex(ValueError, "broken"):
                self.run_model(LARGE, work, load_model)
            self.assertEqual(reachable, [[False]])
            self.assertTrue(all(loaded.idle for loaded in self.models.loaded_models()))
        self.assertEqual(len(self.models.loaded_models()), 1)

    def test_a_failed_memory_report_after_a_load_leaves_no_model(self):
        model = Tensors()
        reference, models = weakref.ref(model), [model]
        del model
        with patch.object(gpu_memory_module.Turn, "loaded", side_effect=DependencyError("code", "driver")):
            with self.assertRaises(DependencyError):
                self.run_model(LARGE, load=models.pop)
        self.assertIsNone(reference())
        self.assertEqual(self.models.loaded_models(), ())
        self.assertEqual(self.run_model(LARGE, lambda _model: "text"), "text")

    def test_unused_memory_returns_to_the_driver(self):
        for available in (True, False):
            torch = MagicMock()
            torch.cuda.is_available.return_value = available
            with self.subTest(available=available), patch.dict(sys.modules, {"torch": torch}):
                gpu_memory_module.release_unused_gpu_memory()
            self.assertEqual(torch.cuda.empty_cache.call_count, int(available))

    def test_a_canceled_request_does_not_load_a_model(self):
        self.gpu.free_mib = 0
        pool = FakePool(self.gpu)
        self.coordinator.add_pool(pool)
        pool.add("higgs", 1.0, idle=False)
        with stop_check_scope(lambda: True), self.assertRaises(CanceledError):
            self.runtime.get_whisper_model("large-v3").transcribe("samples")

    def test_alignment_keeps_the_type_of_a_memory_error(self):
        audio = types.SimpleNamespace(SAMPLE_RATE=16_000, load_audio=lambda _path: [0.0] * 16_000)
        backend = self.runtime.get_alignment_service().backend
        self.gpu.free_mib = 0
        with (
            patch.object(whisperx_backend, "load_whisperx_alignment_modules", return_value=(MagicMock(), audio)),
            patch.object(whisperx_backend, "resolve_device", return_value="cuda"),
        ):
            with self.assertRaises(DependencyError) as error:
                backend.align(Path("speech.wav"), "hello", "en")
            self.assertEqual(error.exception.code, "dictator.runtime.gpu_memory_unavailable")
            context = MagicMock()
            context.is_active.return_value = True
            context.time_remaining.return_value = None
            context.abort.side_effect = RuntimeError("aborted")
            with self.assertRaisesRegex(RuntimeError, "aborted"):
                with BaseServicer(MagicMock(auth_token=None))._request_scope(context):
                    backend.align(Path("speech.wav"), "hello", "en")
            self.assertEqual(context.abort.call_args.args[0], grpc.StatusCode.FAILED_PRECONDITION)
            self.gpu.free_mib = 20_000
            with self.assertRaises(ProcessingError):
                whisperx_backend.WhisperXAlignmentBackend(MagicMock(side_effect=ValueError("broken"))).align(
                    Path("speech.wav"), "hello", "en"
                )

    def test_the_language_sets_the_size_of_the_alignment_model(self):
        names = {language: whisperx_backend.whisperx_model_name(language) for language, _ in SUPPORTED_ALIGNMENT_LANGUAGES}
        for name, languages in (("whisperx/base", "en fr de es it vi"), ("whisperx/1b", "no nn")):
            self.assertEqual({language for language in names if names[language] == name}, set(languages.split()))
        self.assertEqual((names["ru"], names["ja"]), ("whisperx/large", "whisperx/large"))
        self.assertLessEqual(set(names.values()), set(gpu_memory_module.MODEL_NAMES))

    def test_simultaneous_loads_use_one_turn_at_a_time(self):
        active = []

        def loading(model):
            with self.coordinator.resident_load(model):
                active.append(model)
                self.assertEqual(len(active), 1)
                threading.Event().wait(0.02)
                active.pop()

        with ThreadPoolExecutor(3) as executor:
            for future in [executor.submit(loading, model) for model in (WHISPERX, LARGE, "silero_ru")]:
                future.result()


class ConfigurationTests(unittest.TestCase):
    def read(self, *lines):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yml"
            path.write_text("\n".join(("execution:", "  gpu_memory:", *lines)), encoding="utf-8")
            return ServerConfig.from_sources(config_file=path, env={}).gpu_memory

    def test_the_file_changes_single_requirements(self):
        config = self.read("    reserve_mib: 700", "    requirements_mib:", "      whisper/large-v3: 9100")
        self.assertEqual(config.reserve_mib, 700)
        self.assertEqual(config.requirement_mib(LARGE), 9_100)
        self.assertEqual(config.requirement_mib(POCKET_TTS), GpuMemoryConfig().requirement_mib(POCKET_TTS))

    def test_the_file_cannot_have_unknown_models_or_negative_values(self):
        with self.assertRaisesRegex(ValueError, "unknown config key execution.gpu_memory.requirements_mib.whisper/huge"):
            self.read("    requirements_mib:", "      whisper/huge: 1")
        with self.assertRaisesRegex(ValueError, "gpu_memory.requirements_mib.higgs_tts3 must be positive"):
            self.read("    requirements_mib:", "      higgs_tts3: 0")

    def test_the_repository_configuration_leaves_workers_for_other_requests(self):
        path = Path(__file__).resolve().parents[1] / "config.yml"
        config = ServerConfig.from_sources(config_file=path, env={"DICTATOR_GRPC_AUTH_TOKEN": "token"})
        self.assertGreater(config.max_workers, config.max_inflight)
        self.assertEqual(config.gpu_memory.reserve_mib, gpu_memory_module.DEFAULT_RESERVE_MIB)


if __name__ == "__main__":
    unittest.main()
