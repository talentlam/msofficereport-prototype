import pytest

from otpl.sample import build_template, sample_manifest, sample_payload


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
