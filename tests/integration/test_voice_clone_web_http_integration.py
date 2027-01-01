"""The voice clone bridge through its HTTP server."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import http.client
import json
import threading
import unittest

import grpc

from demo.voice_clone_web import app


class FakeRpcError(grpc.RpcError):
    def code(self):
        return grpc.StatusCode.UNAUTHENTICATED

    def details(self):
        return "missing token"


@contextmanager
def running_server(handler):
    server = app.ThreadingHTTPServer((app.DEFAULT_HOST, 0), handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


class VoiceCloneWebHttpIntegrationTests(unittest.TestCase):
    def test_handler_serves_index(self):
        with running_server(app.build_handler(index_html="<html>ok</html>")) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/")
            response = connection.getresponse()
            body = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertEqual(body, "<html>ok</html>")

    def test_handler_returns_not_found_for_unknown_get(self):
        with running_server(app.build_handler(index_html="<html>ok</html>")) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/missing")
            response = connection.getresponse()
            response.read()
        self.assertEqual(response.status, 404)

    def test_handler_rejects_non_json(self):
        with running_server(app.build_handler(index_html="<html>ok</html>")) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("POST", "/api/clone", body=b"audio", headers={"Content-Type": "text/plain"})
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 415)
        self.assertEqual(payload["error"], "Use application/json.")

    def test_handler_returns_binary_audio(self):
        payload = {
            "renderPreset": "alice",
            "audioBase64": base64.b64encode(b"sample").decode("ascii"),
            "audioFilename": "voice.webm",
            "audioMediaType": "audio/webm",
        }

        def synthesizer(**kwargs):
            self.assertEqual(kwargs["dictator_url"], "dictator-grpc:50051")
            self.assertEqual(kwargs["auth_token"], "bridge-secret")
            self.assertEqual(kwargs["audio_payload"], b"sample")
            self.assertEqual(kwargs["render_preset_id"], "alice")
            return app.VoiceCloneResult("demo.wav", "audio/wav", b"rendered")

        with running_server(
            app.build_handler(
                index_html="<html>ok</html>",
                synthesizer=synthesizer,
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request(
                "POST",
                "/api/clone",
                body=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            body = response.read()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "audio/wav")
        self.assertIn('filename="demo.wav"', response.getheader("Content-Disposition"))
        self.assertEqual(body, b"rendered")

    def test_handler_returns_bad_request_on_validation_error(self):
        with running_server(
            app.build_handler(
                synthesizer=lambda **_: (_ for _ in ()).throw(app.ExampleRequestError("bad request")),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request(
                "POST",
                "/api/clone",
                body=json.dumps({
                    "audioBase64": base64.b64encode(b"sample").decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 400)
        self.assertEqual(payload["error"], "bad request")

    def test_handler_maps_grpc_errors_to_bad_gateway(self):
        with running_server(
            app.build_handler(
                synthesizer=lambda **_: (_ for _ in ()).throw(FakeRpcError()),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request(
                "POST",
                "/api/clone",
                body=json.dumps({
                    "audioBase64": base64.b64encode(b"sample").decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 502)
        self.assertIn("UNAUTHENTICATED", payload["error"])

    def test_handler_reports_missing_backend_auth_token(self):
        with running_server(
            app.build_handler(
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request(
                "POST",
                "/api/clone",
                body=json.dumps({
                    "audioBase64": base64.b64encode(b"sample").decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(response.status, 400)
        self.assertEqual(payload["error"], "Dictator bridge auth token is not configured.")

    def test_handler_rejects_unknown_post(self):
        with running_server(app.build_handler(index_html="<html>ok</html>")) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("POST", "/missing", body=b"{}", headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            response.read()
        self.assertEqual(response.status, 404)

    def test_handler_supports_async_clone_job_routes(self):
        submitted_jobs = []
        looked_up_jobs = []
        downloaded_jobs = []

        def fake_submitter(**kwargs):
            submitted_jobs.append(kwargs)
            return app.VoiceCloneJob(
                job_id="deadbeef",
                state="SYNTHESIS_JOB_STATE_QUEUED",
                estimated_total_chunks=0,
                completed_chunks=0,
            )

        def fake_getter(**kwargs):
            looked_up_jobs.append(kwargs)
            return app.VoiceCloneJob(
                job_id=kwargs["job_id"],
                state="SYNTHESIS_JOB_STATE_RUNNING",
                estimated_total_chunks=4,
                completed_chunks=2,
            )

        def fake_downloader(**kwargs):
            downloaded_jobs.append(kwargs)
            return app.VoiceCloneResult(
                filename="alice-in-your-voice.wav",
                media_type="audio/wav",
                content=b"RIFF",
            )

        with running_server(
            app.build_handler(
                index_html="<html>ok</html>",
                job_submitter=fake_submitter,
                job_getter=fake_getter,
                job_audio_downloader=fake_downloader,
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request(
                "POST",
                "/api/clone-jobs",
                body=json.dumps(
                    {
                        "renderPreset": "alice",
                        "delivery": "wonder",
                        "audioBase64": base64.b64encode(b"sample").decode("ascii"),
                        "audioFilename": "voice.webm",
                        "audioMediaType": "audio/webm",
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            submit_response = connection.getresponse()
            submit_payload = json.loads(submit_response.read().decode("utf-8"))
            self.assertEqual(submit_response.status, 202)
            self.assertEqual(submit_payload["jobId"], "deadbeef")

            connection.request("GET", "/api/clone-jobs/deadbeef")
            status_response = connection.getresponse()
            status_payload = json.loads(status_response.read().decode("utf-8"))
            self.assertEqual(status_response.status, 200)
            self.assertEqual(status_payload["completedChunks"], 2)
            self.assertEqual(status_payload["estimatedTotalChunks"], 4)
            self.assertAlmostEqual(status_payload["progressPercent"], 0.56875)

            connection.request("GET", "/api/clone-jobs/deadbeef/audio?renderPreset=alice")
            audio_response = connection.getresponse()
            self.assertEqual(audio_response.status, 200)
            self.assertEqual(audio_response.read(), b"RIFF")
            self.assertIn('filename="alice-in-your-voice.wav"', audio_response.getheader("Content-Disposition"))
            connection.close()

        self.assertEqual(submitted_jobs[0]["dictator_url"], "dictator-grpc:50051")
        self.assertEqual(submitted_jobs[0]["delivery"], "wonder")
        self.assertEqual(looked_up_jobs[0]["job_id"], "deadbeef")
        self.assertEqual(downloaded_jobs[0]["render_preset_id"], "alice")

    def test_handler_maps_async_job_lookup_errors(self):
        with running_server(
            app.build_handler(
                job_getter=lambda **_: (_ for _ in ()).throw(app.ExampleRequestError("bad job lookup")),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/api/clone-jobs/deadbeef")
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
        self.assertEqual(response.status, 400)
        self.assertEqual(payload["error"], "bad job lookup")

        with running_server(
            app.build_handler(
                job_getter=lambda **_: (_ for _ in ()).throw(FakeRpcError()),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/api/clone-jobs/deadbeef")
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
        self.assertEqual(response.status, 502)
        self.assertIn("UNAUTHENTICATED", payload["error"])

    def test_handler_maps_async_job_audio_errors(self):
        with running_server(
            app.build_handler(
                job_audio_downloader=lambda **_: (_ for _ in ()).throw(app.ExampleRequestError("not ready")),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/api/clone-jobs/deadbeef/audio")
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
        self.assertEqual(response.status, 409)
        self.assertEqual(payload["error"], "not ready")

        with running_server(
            app.build_handler(
                job_audio_downloader=lambda **_: (_ for _ in ()).throw(FakeRpcError()),
                default_dictator_url="dictator-grpc:50051",
                default_auth_token="bridge-secret",
            )
        ) as port:
            connection = http.client.HTTPConnection("127.0.0.1", port)
            connection.request("GET", "/api/clone-jobs/deadbeef/audio")
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            connection.close()
        self.assertEqual(response.status, 502)
        self.assertIn("UNAUTHENTICATED", payload["error"])


if __name__ == "__main__":
    unittest.main()
