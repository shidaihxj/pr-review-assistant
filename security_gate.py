import argparse
import re
import sys
from pathlib import Path

from diff_lines import verified_added_lines


RULES = {
    "private-key-header": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "github-token-format": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("diff", type=Path)
    args = parser.parse_args()
    try:
        diff = args.diff.read_bytes().decode("utf-8", errors="surrogateescape")
        findings = []
        for path, number, content in verified_added_lines(diff):
            for name, pattern in RULES.items():
                if pattern.search(content):
                    findings.append((name, path, number))
    except (OSError, ValueError) as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(f"Security scan failed: {reason}", file=sys.stderr)
        return 2
    for name, path, number in findings:
        for pattern in RULES.values():
            path = pattern.sub("[redacted]", path)
        print(f"{name} at {ascii(path)}:{number}")
    print("Security gate blocked" if findings else "Security gate passed")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
