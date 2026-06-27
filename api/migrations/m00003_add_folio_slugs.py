from pprint import pprint


NEW_VERSION = 3

def target_version():
    return NEW_VERSION

def up(graph_client, dry_run=True):
    update_query = "MATCH (f:folio) WHERE f.slug is NULL SET f.slug = f.name"
    version_update_query = f"MERGE (a:api_singleton) SET a = {{version: {NEW_VERSION} }}"

    if dry_run:
        pprint("Non-Destructive")
        pprint(update_query)
        pprint(version_update_query)
    else:
        with graph_client.driver.session() as session:    
            graph_client.query(session, update_query)
            graph_client.query(session, version_update_query)


def down(graph_client, dry_run=True):
    downgrade_query = "MATCH (f:folio) SET f.slug = NULL"
    version_downgrade_query = f"MERGE (a:api_singleton) SET a = {{version: toInteger({NEW_VERSION}-1) }}"

    if dry_run:
        pprint("Non-Destructive")
        pprint(downgrade_query)
        pprint(version_downgrade_query)
    else:
        with graph_client.driver.session() as session:    
            graph_client.query(session, downgrade_query)
            graph_client.query(session, version_downgrade_query)
