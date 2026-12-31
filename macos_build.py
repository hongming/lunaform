"""Project-local PyInstaller launcher with bounded timestamp-service retries."""
from __future__ import annotations

import logging
import runpy
import time
from pathlib import Path

LOG = logging.getLogger("LunarForm.signing")
TIMESTAMP_ERRORS = (
    "a timestamp was expected but was not found",
    "timestamp service is not available",
    "timestamp service is not currently available",
    "timestamp server could not be reached",
)


def sign_with_retry(sign, filename, identity=None, entitlements_file=None, deep=False,
                    *, sleep=time.sleep, attempts=4):
    """Only retry explicit timestamp-service failures; preserve all other errors."""
    for attempt in range(1, attempts + 1):
        if identity:
            LOG.info("Signing %s (attempt %d/%d)", Path(filename).name, attempt, attempts)
        try:
            return sign(filename, identity, entitlements_file, deep=deep)
        except SystemError as error:
            if not identity or attempt == attempts or not any(
                message in str(error).lower() for message in TIMESTAMP_ERRORS
            ):
                raise
            delay = 3 * 2 ** (attempt - 1)
            LOG.warning("Apple timestamp failed for %s; retrying in %d seconds",
                        Path(filename).name, delay)
            sleep(delay)


def main():
    from PyInstaller.utils import osx
    original = osx.sign_binary

    def retrying_sign(filename, identity=None, entitlements_file=None, deep=False):
        return sign_with_retry(original, filename, identity, entitlements_file, deep)

    osx.sign_binary = retrying_sign
    try:
        runpy.run_module("PyInstaller", run_name="__main__")
    finally:
        osx.sign_binary = original


if __name__ == "__main__":
    main()
