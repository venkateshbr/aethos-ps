#!/usr/bin/env python3
"""Pin the verified Hostinger registry manifest without editing its topology."""
import re
import sys
from pathlib import Path

PACKAGES = ("api", "frontend", "timesheet")
COUNTS = (3, 1, 1)
PREFIX = "ghcr.io/venkateshbr/aethos-ps-"


def pin(text: str, revision: str, digests: list[str]) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected full Git revision")
    if len(digests) != len(PACKAGES) or any(
        not re.fullmatch(r"sha256:[0-9a-f]{64}", d) for d in digests
    ):
        raise ValueError("expected three immutable OCI digests")
    for package, count, digest in zip(PACKAGES, COUNTS, digests, strict=True):
        image = PREFIX + package + ":"
        text, matches = re.subn(
            r'(?m)^(    image: ")' + re.escape(image + "${AETHOS_IMAGE_TAG:-latest}") + r'"$',
            lambda m: f'{m[1]}{image}{revision}@{digest}"',
            text,
        )
        if matches != count:
            raise ValueError(f"unexpected {package} image count: {matches}")
    if len(re.findall(r"(?m)^\s+image:", text)) != sum(COUNTS):
        raise ValueError("unexpected extra image")
    build = '${AETHOS_IMAGE_TAG:-unknown}'
    if text.count(build) != 1:
        raise ValueError("expected one build SHA interpolation")
    return text.replace(build, revision)


if __name__ == "__main__":
    source, revision, *digests = sys.argv[1:]
    sys.stdout.write(pin(Path(source).read_text(), revision, digests))
