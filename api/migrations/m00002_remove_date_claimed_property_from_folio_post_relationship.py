from pprint import pprint


NEW_VERSION = 2

def target_version():
    return NEW_VERSION


def up(graph_client, dry_run=True):
    update_query = "MATCH (f:folio)-[e:OWNS]-(p:post) SET e.date_claimed = NULL"
    version_update_query = f"MERGE (a:api_singleton) SET a = {{version: {NEW_VERSION} }}"

    if dry_run:
        pprint("Destructive Migration. Query:")
        pprint(update_query)
        pprint(version_update_query)
    else:
        with graph_client.driver.session() as session:
            graph_client.query(session, update_query)
            graph_client.query(session, version_update_query)


def down(graph_client, dry_run=True):
    pprint("Destructive Migration, no downgrade possible.")
