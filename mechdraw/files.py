"""Writing a file that somebody may read at the same moment."""
import time


def put_in_place(new, old):
    """Puts the finished file `new` in the place of `old`, in one step. Windows refuses that while somebody reads the old one: another part of Mechdraw, a virus scanner, a backup."""
    for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0):
        try:
            return new.replace(old)
        except PermissionError:
            if not wait:
                raise
            time.sleep(wait)
