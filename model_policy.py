import os
import re
from urllib.parse import urlsplit

from diff_lines import verified_added_lines
from security_gate import RULES


MAX_DIFF_BYTES = 48_000
MAX_OUTPUT_BYTES = 12_000
SAFE_PATH = re.compile(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*/?")
RESTRICTED_PATH = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.[^/]*)?|\.git(?:hub)?|credentials?|secrets?|"
    r"customers?|private|restricted)(?:/|$)|\.(?:pem|key|p12|pfx|kdbx)$"
)
SENSITIVE_TEXT = (
    *RULES.values(),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b(?:sk-[A-Za-z0-9_-]{16,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"),
    re.compile(r"(?i)\b(?:api[_ -]?key|access[_ -]?token|password|client[_ -]?secret)\s*[:=]\s*['\"][^'\"]+"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
    re.compile(r"(?i)\b(?:phone|mobile|ssn|customer[_ -]?id)\s*[:=]\s*['\"]?\+?[\d -]{6,}"),
    re.compile(r"(?i)\bhttps?://[^\s/]+\.(?:internal|local|corp)(?=[:/\s]|$)"),
)
RESERVED_MARKERS = (
    "<!-- pr-assistant-description-start -->",
    "<!-- pr-assistant-description-end -->",
    "<!-- pr-assistant-review -->",
)


class PolicyDenied(ValueError):
    pass


def sensitive(text):
    return any(pattern.search(text) for pattern in SENSITIVE_TEXT)


def validate_output(text):
    if (len(text.encode("utf-8")) > MAX_OUTPUT_BYTES or sensitive(text)
            or any(marker in text for marker in RESERVED_MARKERS)):
        raise PolicyDenied("output-policy")


def approved_endpoint():
    endpoint = os.environ.get("MODEL_ENDPOINT", "")
    approved = os.environ.get("AI_APPROVED_ENDPOINT", "")
    try:
        parts = urlsplit(endpoint)
        valid = (
            endpoint == approved and parts.scheme == "https" and parts.hostname
            and parts.netloc == parts.hostname and parts.path.startswith("/")
            and not parts.query and not parts.fragment
            and not any(char.isspace() or ord(char) < 32 for char in endpoint)
            and not any(char in endpoint for char in ("%", "\\"))
            and not {".", ".."}.intersection(parts.path.split("/"))
        )
    except ValueError:
        valid = False
    if not valid:
        raise PolicyDenied("endpoint-not-approved")
    return endpoint


def valid_path(path):
    return (SAFE_PATH.fullmatch(path)
            and not {".", ".."}.intersection(path.rstrip("/").split("/")))


def approve_request(diff):
    repository = os.environ.get("GITHUB_REPOSITORY")
    if (not repository or repository != os.environ.get("AI_APPROVED_REPOSITORY")
            or os.environ.get("AI_APPROVED_DATA_CLASS") != "approved-source"):
        raise PolicyDenied("repository-or-data-class-not-approved")
    endpoint = approved_endpoint()
    allowed = os.environ.get("AI_ALLOWED_PATHS", "").split()
    if not allowed or any(not valid_path(path) for path in allowed):
        raise PolicyDenied("invalid-path-policy")
    if not diff:
        raise PolicyDenied("no-eligible-diff")
    if len(diff.encode("utf-8")) > MAX_DIFF_BYTES:
        raise PolicyDenied("diff-size-limit")
    paths = []
    for line in diff.split("\n"):
        if not line.startswith("diff --git "):
            continue
        match = re.fullmatch(r"diff --git a/(\S+) b/\1", line)
        if not match:
            raise PolicyDenied("unsupported-diff-path")
        path = match[1]
        if (not valid_path(path) or path.endswith("/") or RESTRICTED_PATH.search(path)
                or not any(path == entry or (entry.endswith("/") and path.startswith(entry))
                           for entry in allowed)):
            raise PolicyDenied("path-not-approved")
        paths.append(path)
    try:
        list(verified_added_lines(diff))
    except ValueError as error:
        raise PolicyDenied("invalid-diff") from error
    if sensitive(diff) or any(sensitive(path) for path in paths):
        raise PolicyDenied("sensitive-input")
    return endpoint
