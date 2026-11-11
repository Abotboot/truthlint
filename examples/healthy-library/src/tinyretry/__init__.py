"""Retry with exponential backoff."""

import functools
import time


def retry(attempts: int = 3, base_delay: float = 0.1):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for i in range(attempts):
                try:
                    return fn(*args, **kwargs)
                except Exception:
                    if i == attempts - 1:
                        raise
                    time.sleep(base_delay * 2**i)
            return None

        return wrapper

    return decorator
