import pytest

from tinyretry import retry


def test_retry_eventually_raises():
    calls = []

    @retry(attempts=2, base_delay=0)
    def boom():
        calls.append(1)
        raise ValueError

    with pytest.raises(ValueError):
        boom()
    assert len(calls) == 2
