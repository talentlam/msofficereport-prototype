import pytest

from otpl.fixtures_review import build_template, sample_manifest, sample_payload


@pytest.fixture(scope="session")
def t1():
    return build_template("v1")


@pytest.fixture(scope="session")
def t2():
    return build_template("v2")


@pytest.fixture()
def m1(t1):
    return sample_manifest(t1)


@pytest.fixture()
def payload():
    return sample_payload()


@pytest.fixture(autouse=True)
def _isolated_library(tmp_path, monkeypatch):
    """Every test gets its own database and object directory (never the developer's .otpl/).

    SQLite by default; set OTPL_TEST_POSTGRES=postgresql://user@host:port/postgres to run against Postgres
    (a throwaway database per test).
    """
    import os
    import uuid

    from otpl import library, store

    pg = os.environ.get("OTPL_TEST_POSTGRES")
    dbname = None
    if pg:
        import sqlalchemy as sa

        dbname = "otpl_test_" + uuid.uuid4().hex[:12]
        admin = sa.create_engine(store._normalize(pg), isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(sa.text(f'CREATE DATABASE "{dbname}"'))
        url = pg.rsplit("/", 1)[0] + "/" + dbname
    else:
        url = f"sqlite:///{tmp_path}/library.db"
    monkeypatch.setenv("OTPL_DATABASE_URL", url)
    monkeypatch.setenv("OTPL_OBJECTS_DIR", str(tmp_path / "objects"))
    monkeypatch.setattr(library, "_default", None)
    yield
    eng = store._engines.pop(store._normalize(url), None)
    if eng is not None:
        eng.dispose()
    if dbname:
        with admin.connect() as c:
            c.execute(sa.text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
        admin.dispose()
