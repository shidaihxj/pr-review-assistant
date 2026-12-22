import io
import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import assistant
import publish_pr
from model_policy import MAX_DIFF_BYTES, PolicyDenied


ENDPOINT = "https://model.example.test/v1/chat/completions"
APPROVAL = {
    "GITHUB_REPOSITORY": "team/sample",
    "AI_APPROVED_REPOSITORY": "team/sample",
    "AI_APPROVED_DATA_CLASS": "approved-source",
    "AI_APPROVED_ENDPOINT": ENDPOINT,
    "AI_ALLOWED_PATHS": "src/",
    "MODEL_ENDPOINT": ENDPOINT,
    "MODEL_NAME": "test-model",
    "MODEL_API_KEY": "mock-key",
}
VERSION = {"head": {"sha": "abc"}, "base": {"sha": "def"}}


def diff(path="src/app.py", line="return 1", context="def run():"):
    return (
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -1 +1,2 @@\n {context}\n+    {line}\n"
    )


def model_response(payload):
    return io.BytesIO(json.dumps({
        "choices": [{"message": {"content": json.dumps(payload)}}],
    }).encode())


class ModelEgressTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(assistant.os.environ, APPROVAL, clear=True))
        self.opener = stack.enter_context(patch("assistant.build_opener"))
        self.transport = self.opener.return_value.open

    def test_approved_diff_is_the_only_user_input(self):
        self.transport.return_value = model_response({"markdown": "Updated the return value."})
        self.assertEqual(assistant.render("describe", diff(), "model"), "Updated the return value.")
        request = self.transport.call_args.args[0]
        self.assertEqual(request.full_url, ENDPOINT)
        self.assertEqual(json.loads(request.data)["messages"][1], {"role": "user", "content": diff()})
        handler = self.opener.call_args.args[0]
        self.assertIsNone(handler.redirect_request(request, None, 307, "", {}, "https://elsewhere.test/"))

    def test_unapproved_inputs_never_reach_transport(self):
        cases = {
            "unapproved repository": (diff(), {"GITHUB_REPOSITORY": "other/sample"}),
            "unapproved data": (diff(), {"AI_APPROVED_DATA_CLASS": ""}),
            "unapproved endpoint path": (diff(), {"MODEL_ENDPOINT": ENDPOINT + "/other"}),
            "unapproved path": (diff("internal/app.py"), {}),
            "restricted path": (diff("src/.env"), {}),
            "credentials in context": (diff(context='password = "synthetic-fixture"'), {}),
            "personal data": (diff(line='email = "test@example.test"'), {}),
            "customer data": (diff(line="customer_id = 1234567"), {}),
            "oversized": (diff(line="a" * MAX_DIFF_BYTES), {}),
            "truncated diff": (diff().rstrip("\n"), {}),
            "missing allowlist": (diff(), {"AI_ALLOWED_PATHS": ""}),
        }
        for name, (patch_text, overrides) in cases.items():
            with self.subTest(name=name), patch.dict(assistant.os.environ, overrides):
                with self.assertRaises(PolicyDenied):
                    assistant.render("describe", patch_text, "model")
                self.opener.assert_not_called()

    def test_sensitive_model_output_is_rejected(self):
        self.transport.return_value = model_response({"markdown": "Contact test@example.test"})
        with self.assertRaisesRegex(PolicyDenied, "output-policy"):
            assistant.render("describe", diff(), "model")

    def test_suspected_security_issue_is_marked_for_human_review(self):
        self.transport.return_value = model_response({"findings": [{
            "file": "src/app.py", "line": 2, "issue": "Missing access check",
            "suggestion": "Verify authorization", "security": True,
        }]})
        self.assertIn("待人工复核", assistant.render("review", diff(), "model"))


class PublicationTests(unittest.TestCase):
    def test_description_updates_only_body_and_preserves_manual_text(self):
        with patch("publish_pr.api") as api:
            api.side_effect = [{**VERSION, "body": "Manual text"}] * 2 + [{}]
            publish_pr.publish_description("pull", VERSION, "Summary")
        self.assertEqual(api.call_args.args[:2], ("pull", "PATCH"))
        self.assertIn("Manual text\n\n" + publish_pr.START, api.call_args.args[2]["body"])

    def test_description_conflict_prevents_write(self):
        with patch("publish_pr.api") as api:
            api.side_effect = [{**VERSION, "body": "Original"}, {**VERSION, "body": "Edited"}]
            with self.assertRaisesRegex(SystemExit, "description changed"):
                publish_pr.publish_description("pull", VERSION, "Summary")
        self.assertEqual([call.args for call in api.call_args_list], [("pull",), ("pull",)])

    def test_review_can_publish_without_description(self):
        with patch("publish_pr.api") as api:
            api.side_effect = [[], VERSION, {}]
            publish_pr.publish_review("repo", "pull", "comments", VERSION, "Review")
        self.assertEqual(api.call_args.args[:2], ("comments", "POST"))
        self.assertIn("Review", api.call_args.args[2]["body"])

    def test_stale_review_never_writes(self):
        with patch("publish_pr.api") as api:
            api.side_effect = [[], {**VERSION, "head": {"sha": "new"}}]
            with self.assertRaisesRegex(SystemExit, "version changed"):
                publish_pr.publish_review("repo", "pull", "comments", VERSION, "Review")
        self.assertEqual(api.call_count, 2)


if __name__ == "__main__":
    unittest.main()
