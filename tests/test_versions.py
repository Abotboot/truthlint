import pytest

from truthlint.parsers.versions import NodeRange, PySpec, parse_numeric


@pytest.mark.parametrize(
    ("spec", "allowed", "denied"),
    [
        (">=3.10", [(3, 10), (3, 13)], [(3, 9), (3, 8)]),
        (">=3.9,<3.12", [(3, 9), (3, 11)], [(3, 12), (3, 8)]),
        (">= 3.8, != 3.9.*", [(3, 8), (3, 10)], [(3, 9)]),
        ("~=3.10", [(3, 10), (3, 14)], [(3, 9)]),
        ("^3.9", [(3, 9), (3, 12)], [(3, 8)]),
        ("~3.10", [(3, 10)], [(3, 11)]),
        ("==3.11.*", [(3, 11)], [(3, 10), (3, 12)]),
        ("3.10", [(3, 10)], [(3, 11)]),
        (">=3.8 || >=4.0", [(3, 8)], [(3, 7)]),
    ],
)
def test_python_specifiers(spec, allowed, denied):
    s = PySpec.parse(spec)
    assert s is not None
    for v in allowed:
        assert s.allows_minor(v), (spec, v)
    for v in denied:
        assert not s.allows_minor(v), (spec, v)


def test_python_min_minor():
    assert PySpec.parse(">=3.10,<4").min_minor() == (3, 10)
    assert PySpec.parse("^3.8").min_minor() == (3, 8)


def test_unparseable_python_spec_returns_none():
    assert PySpec.parse("whatever") is None
    assert PySpec.parse("") is None


@pytest.mark.parametrize(
    ("rng", "allowed", "denied"),
    [
        (">=18", [18, 20, 22], [16, 14]),
        ("^18.2.0", [18], [17, 19]),
        ("18.x", [18], [20]),
        (">=16 <21", [16, 20], [21, 14]),
        ("18 || 20", [18, 20], [19, 16]),
        ("lts/hydrogen", [18], [20]),
        (">= 18.0.0", [18, 21], [17]),
        ("16 - 18", [16, 17, 18], [19]),
        (">16", [17], [16]),
    ],
)
def test_node_ranges(rng, allowed, denied):
    r = NodeRange.parse(rng)
    assert r is not None
    for m in allowed:
        assert r.allows_major(m), (rng, m)
    for m in denied:
        assert not r.allows_major(m), (rng, m)


def test_node_unknown_alias_is_unverifiable():
    assert NodeRange.parse("lts/*") is None
    assert NodeRange.parse("latest") is None


def test_parse_numeric():
    assert parse_numeric("3.12.1") == (3, 12, 1)
    assert parse_numeric("v20") == (20,)
    assert parse_numeric("3.10-slim") == (3, 10)
    assert parse_numeric("alpine") is None
