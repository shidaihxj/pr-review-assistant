import re


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
STRICT_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")


def verified_added_lines(diff):
    """Read the Git patch format emitted by the security workflow."""
    if not diff:
        return
    if not diff.endswith("\n") or not diff.startswith("diff --git "):
        raise ValueError("expected a complete Git patch")

    section = False
    metadata = False
    old_header = False
    new_header = False
    hunk = False
    previous_content = False
    old_left = new_left = number = 0
    path = None

    for line in diff[:-1].split("\n"):
        if line.startswith("diff --git "):
            if section and (old_left or new_left or (old_header or new_header) != hunk or not (metadata or hunk)):
                raise ValueError("incomplete Git patch section")
            section = True
            metadata = old_header = new_header = hunk = previous_content = False
            path = None
            continue
        if line == r"\ No newline at end of file" and previous_content:
            previous_content = False
            continue
        previous_content = False
        if old_left or new_left:
            prefix = line[:1]
            if prefix not in (" ", "+", "-"):
                raise ValueError("invalid Git patch hunk body")
            if prefix != "+":
                old_left -= 1
            if prefix != "-":
                new_left -= 1
                if prefix == "+":
                    yield path, number, line[1:]
                number += 1
            if old_left < 0 or new_left < 0:
                raise ValueError("Git patch hunk exceeds its declared size")
            previous_content = True
            continue

        match = STRICT_HUNK.fullmatch(line)
        if match and new_header:
            _, old_count, new_start, new_count = match.groups()
            old_left = int(old_count if old_count is not None else 1)
            new_left = int(new_count if new_count is not None else 1)
            number = int(new_start)
            if (not old_left and not new_left) or (new_left and not number):
                raise ValueError("invalid Git patch hunk range")
            hunk = True
        elif not old_header and line.startswith("--- "):
            old_header = True
        elif old_header and not new_header and line.startswith("+++ "):
            path = line[4:].removesuffix("\t")
            if path not in ("/dev/null",) and not path.startswith(("b/", '"b/')):
                raise ValueError("invalid Git patch path")
            new_header = True
        elif not old_header and line.startswith("index "):
            continue
        elif not old_header and line.startswith(("old mode ", "new mode ", "new file mode ", "deleted file mode ")):
            metadata = True
        elif not old_header and line.startswith("Binary files ") and line.endswith(" differ"):
            metadata = True
        else:
            raise ValueError("unexpected Git patch record")

    if old_left or new_left or (old_header or new_header) != hunk or not (metadata or hunk):
        raise ValueError("incomplete Git patch section")


def added_lines(diff):
    path = None
    number = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = number = None
        elif number is None and line.startswith("+++ b/"):
            path = line[6:].rstrip("\t")
        elif line.startswith("@@ "):
            match = HUNK.match(line)
            number = int(match[1]) if match else None
        elif number is not None and line.startswith("+"):
            yield path, number, line[1:]
            number += 1
        elif number is not None and line.startswith(" "):
            number += 1
