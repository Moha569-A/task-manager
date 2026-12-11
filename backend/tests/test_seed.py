"""Demo-seed gating (L3).

The seeded demo account ships published credentials (README + login page);
creating it on a production deployment would put a known-password account
on every fresh prod database. Production skips the seed unless the operator
explicitly opts in with TASKFLOW_SEED_DEMO=1.
"""
from backend.app.seed import should_seed_demo


def test_seed_on_by_default_in_dev(monkeypatch):
    monkeypatch.delenv("TASKFLOW_ENV", raising=False)
    monkeypatch.delenv("TASKFLOW_SEED_DEMO", raising=False)
    assert should_seed_demo() is True


def test_seed_off_in_production(monkeypatch):
    monkeypatch.setenv("TASKFLOW_ENV", "production")
    monkeypatch.delenv("TASKFLOW_SEED_DEMO", raising=False)
    assert should_seed_demo() is False


def test_seed_opt_in_in_production(monkeypatch):
    monkeypatch.setenv("TASKFLOW_ENV", "production")
    monkeypatch.setenv("TASKFLOW_SEED_DEMO", "1")
    assert should_seed_demo() is True
