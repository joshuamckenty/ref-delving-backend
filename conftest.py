from contextlib import contextmanager
from os import environ
from pathlib import Path
from pprint import pprint
from test.workbooks import *  # noqa

import pytest
from neo4j import GraphDatabase

from api.models import get_graph_client
from api.test.emulators import *  # noqa
from api.test.users import *  # noqa


@pytest.fixture(autouse=True, scope="session")
def neo_database():
    graph = get_graph_client()
    yield graph.driver
    graph.close()


def delve_log(msg):
    pprint("##################")
    if "__name__" in msg:
        pprint(f"Object is named {msg.__name__}")
    pprint(f"Object is of type: { type(msg)}")
    pprint(msg)
    pprint("####################")


@pytest.fixture(autouse=True, scope="class")
def session(neo_database):
    with _purge_db(neo_database) as session:
        yield session


@pytest.fixture(scope="class")
def class_level_db(neo_database):
    with _purge_db(neo_database) as session:
        yield session


@contextmanager
def _purge_db(driver):
    def erase_db(tx):
        tx.run("MATCH (n) DETACH DELETE n")

    with driver.session() as session:
        session.execute_write(erase_db)
        yield session
        session.execute_write(erase_db)


@pytest.fixture()  # PRAGMA: disabling autouse=True so this doesn't run on every test -B
def cleanup_anonymized_test_files():
    for file in (Path().cwd() / 'fixtures').glob('**/*.anonymized.xlsx'):
        file.unlink(missing_ok=True)
    yield
    for file in (Path().cwd() / 'fixtures').glob('**/*.anonymized.xlsx'):
        file.unlink(missing_ok=True)
