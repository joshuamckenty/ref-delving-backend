from pprint import pprint
from api.models.post import POST_STATUS_ACCEPTED
NEW_VERSION = 6


def target_version():
    return NEW_VERSION


version_update_query = 'MERGE (a:api_singleton) SET a.version = $version'

guard_query = "MATCH (f:folio)-[e:OWNS]-(p:post) return count(e) as count"
count_query = "MATCH (f:folio)-[e:OWNS]-(p:post) RETURN count(e) as count"


def up(graph_client, dry_run=True):
    pprint("Adding the status parameter from the Folio-OWNS-Post relationship, defaulting to accepted")

    up_query = "MATCH (f:folio)-[e:OWNS]-(p:post) \
                SET e.status = $status \
                RETURN count(e) as count"

    if dry_run:
        pprint("Non-Destructive")
        pprint(up_query)
        with graph_client.driver.session() as session:
            results = graph_client.query(session, count_query)
            pprint(f"will update {results[0][0]} relationships")

    else:
        with graph_client.driver.session() as session:
            results = graph_client.query(session, up_query, status=POST_STATUS_ACCEPTED)
            graph_client.query(session, version_update_query, version=NEW_VERSION)
            pprint(f"updated {results[0][0]} relationships")


def down(graph_client, dry_run=True):
    print("removing the status parameter from the Folio-OWNS-Post relationship")
    down_query = "MATCH (f:folio)-[e:OWNS]-(p:post) REMOVE e.status RETURN count(e) as count"
    if dry_run:
        with graph_client.driver.session() as session:
            results = graph_client.query(session, count_query)
            pprint(down_query)
            pprint(f"will update {results[0][0]} relationships")
    else:
        with graph_client.driver.session() as session:
            results = graph_client.query(session, down_query)
            graph_client.query(session, version_update_query, version=NEW_VERSION-1)
            pprint(f"updated {results[0][0]} relationships")
