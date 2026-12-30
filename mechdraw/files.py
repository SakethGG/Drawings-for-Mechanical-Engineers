"""Replacing and deleting what somebody may be using at the same moment. Only Windows minds that."""
import contextlib
import shutil
import time

WAITS = 0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 0                # seconds before the next try


def put_in_place(new, old):
    """Puts the finished file `new` in the place of `old`, in one step. Windows refuses that while somebody reads the old one: another part of Mechdraw, a virus scanner, a backup."""
    for wait in WAITS:
        try:
            return new.replace(old)
        except PermissionError:
            if not wait:
                raise
            time.sleep(wait)


def take_away(path):
    """Deletes a file, or a folder with everything in it. Windows keeps what a program still holds, and one that was ended a moment ago may count too. What stays all the same is not worth an error."""
    for wait in WAITS:
        with contextlib.suppress(OSError):
            path.unlink() if path.is_file() else shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(wait)
