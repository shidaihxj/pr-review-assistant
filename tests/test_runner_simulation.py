"""Exercise the CLI handoff with an in-process model and PR store."""

import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import assistant
import publish_pr


DIFF = Path(__file__).resolve().parents[1] / "examples" / "change.diff"
ENDPOINT = "https://simulation.invalid/v1/chat/completions"
REPOSITORY = "fixture/demo"
CONFIG = {
    "GITHUB_REPOSITORY": REPOSITORY,
    "AI_APPROVED_REPOSITORY": REPOSITORY,
    "AI_APPROVED_DATA_CLASS": "approved-source",
    "AI_ALLOWED_PATHS": "average.py",
    "AI_APPROVED_ENDPOINT": ENDPOINT,
    "MODEL_ENDPOINT": ENDPOINT,
    "MODEL_NAME": "fixture",
    "MODEL_API_KEY": "non-secret-simulation-placeholder",
}
VERSION = {"base": {"sha": "fixture-base"}, "head": {"sha": "fixture-head"}}
PULL = f"repos/{REPOSITORY}/pulls/1"
COMMENTS = f"repos/{REPOSITORY}/issues/1/comments"


class SimulatedPullRequest:
    def __init__(self):
        self.body = "手写正文"
        self.comment = None
        self.writes = []

    def __call__(self, path, method="GET", data=None, paginate=False):
        if (path, method) == (PULL, "GET"):
            return {**VERSION, "body": self.body}
        if (path, method) == (COMMENTS + "?per_page=100", "GET") and paginate:
            return [[self.comment] if self.comment else []]
        if (path, method) == (PULL, "PATCH"):
            self.body = data["body"]
        elif (path, method) == (COMMENTS, "POST") and self.comment is None:
            self.comment = {"body": data["body"], "id": 17, "user": {"login": "github-actions[bot]"}}
        else:
            raise AssertionError("unexpected simulated GitHub API request")
        self.writes.append((path, method))
        return {}


class RunnerSimulationTests(unittest.TestCase):
    def simulate(self, faults, expected, approved=True):
        payloads = json.loads(assistant.FIXTURE.read_text(encoding="utf-8"))
        outputs = {}
        repository = SimulatedPullRequest()
        transport_calls = []
        with TemporaryDirectory() as tmp, patch("socket.socket", side_effect=AssertionError("unexpected network socket")):
            directory = Path(tmp)
            event = directory / "event.json"
            event.write_text(json.dumps({"number": 1, "pull_request": VERSION}), encoding="utf-8")
            for task in ("describe", "review"):
                output = directory / task
                environment = {**CONFIG, "GITHUB_OUTPUT": str(output)}
                if not approved:
                    environment["AI_APPROVED_DATA_CLASS"] = ""
                command = ["assistant.py", task, str(DIFF), "--mode", "model", "--github-output"]
                response = {"choices": [{"message": {"content": json.dumps(payloads[task])}}]}
                with patch.dict(os.environ, environment, clear=True), patch.object(sys, "argv", command):
                    with patch("assistant.build_opener") as opener:
                        transport = opener.return_value.open
                        if task in faults:
                            transport.side_effect = faults[task]
                        else:
                            transport.return_value = io.BytesIO(json.dumps(response).encode("utf-8"))
                        if task in faults or not approved:
                            with self.assertRaises(SystemExit):
                                assistant.main()
                        else:
                            assistant.main()
                        if approved:
                            transport.assert_called_once()
                            request = transport.call_args.args[0]
                            self.assertEqual(request.full_url, ENDPOINT)
                            self.assertEqual(transport.call_args.kwargs["timeout"], 25)
                            self.assertEqual(json.loads(request.data)["messages"][1], {
                                "role": "user", "content": DIFF.read_text(encoding="utf-8"),
                            })
                            transport_calls.append(task)
                        else:
                            opener.assert_not_called()
                if output.exists():
                    name, separator, value = output.read_text(encoding="utf-8").strip().partition("=")
                    self.assertEqual((name, separator), ("result", "="))
                    outputs[task] = value
            self.assertEqual(set(outputs), set(expected))
            self.assertEqual(transport_calls, ["describe", "review"] if approved else [])
            for _ in range(2):
                for task, output in outputs.items():
                    environment = {**CONFIG, "GITHUB_EVENT_PATH": str(event), "AI_RESULT": output}
                    with patch.dict(os.environ, environment, clear=True), patch.object(sys, "argv", ["publish_pr.py", task]):
                        with patch("publish_pr.api", side_effect=repository):
                            publish_pr.main()
                self.assertEqual(len(repository.writes), len(expected))
        self.assertTrue(repository.body.startswith("手写正文"))
        self.assertEqual(repository.body.count(publish_pr.START), int("describe" in expected))
        self.assertEqual(repository.comment is not None, "review" in expected)

    def test_success_publishes_both_and_repeat_does_not_write(self):
        self.simulate({}, ("describe", "review"))

    def test_description_timeout_only_publishes_review(self):
        self.simulate({"describe": TimeoutError()}, ("review",))

    def test_review_http_error_only_publishes_description(self):
        self.simulate({"review": HTTPError(ENDPOINT, 503, "fixture", None, None)}, ("describe",))

    def test_two_failures_publish_nothing(self):
        self.simulate({"describe": TimeoutError(), "review": HTTPError(ENDPOINT, 503, "fixture", None, None)}, ())

    def test_missing_approval_prevents_transport_and_writes(self):
        self.simulate({}, (), approved=False)
