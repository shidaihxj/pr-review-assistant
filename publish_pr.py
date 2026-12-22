import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from model_policy import RESERVED_MARKERS, validate_output


START, END, REVIEW = RESERVED_MARKERS


def api(path, method="GET", data=None, paginate=False):
    args = ["gh", "api", path, "--method", method]
    if paginate:
        args += ["--paginate", "--slurp"]
    if data is not None:
        args += ["--input", "-"]
    output = subprocess.check_output(
        args, input=json.dumps(data) if data is not None else None, text=True,
    )
    return json.loads(output)


def current_pr(pull, expected):
    current = api(pull)
    if any(current[side]["sha"] != expected[side]["sha"] for side in ("base", "head")):
        raise SystemExit("PR version changed during generation")
    return current


def publish_description(pull, expected, description):
    block = f"{START}\n\n*提交：`{expected['head']['sha']}`*\n\n{description}\n\n{END}"
    original = current_pr(pull, expected)["body"]
    body = original or ""
    if START in body or END in body:
        pattern = re.escape(START) + r".*?" + re.escape(END)
        if body.count(START) != 1 or body.count(END) != 1 or not re.search(pattern, body, re.S):
            raise ValueError("PR description markers are malformed")
        body = re.sub(pattern, lambda _: block, body, flags=re.S)
    else:
        body += ("\n\n" if body else "") + block
    if body == original:
        return
    if current_pr(pull, expected)["body"] != original:
        raise SystemExit("PR description changed during publication")
    api(pull, "PATCH", {"body": body})


def publish_review(repo, pull, comments, expected, review):
    comment_body = f"{REVIEW}\n## AI 初审\n\n*提交：`{expected['head']['sha']}`*\n\n{review}"
    for page in api(comments + "?per_page=100", paginate=True):
        for comment in page:
            if comment["user"]["login"] == "github-actions[bot]" and comment["body"].startswith(REVIEW):
                if comment["body"] != comment_body:
                    current_pr(pull, expected)
                    api(f"{repo}/issues/comments/{comment['id']}", "PATCH", {"body": comment_body})
                return
    current_pr(pull, expected)
    api(comments, "POST", {"body": comment_body})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=("describe", "review"))
    args = parser.parse_args()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    repo = "repos/" + os.environ["GITHUB_REPOSITORY"]
    number = event["number"]
    pull = f"{repo}/pulls/{number}"
    result = json.loads(os.environ["AI_RESULT"]).strip()
    validate_output(result)
    if args.task == "describe":
        publish_description(pull, event["pull_request"], result)
    else:
        publish_review(repo, pull, f"{repo}/issues/{number}/comments", event["pull_request"], result)


if __name__ == "__main__":
    main()
