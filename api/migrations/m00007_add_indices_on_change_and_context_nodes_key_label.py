from pprint import pprint
NEW_VERSION = 7


def target_version():
    return NEW_VERSION


version_update_query = 'MERGE (a:api_singleton) SET a.version = $version'

count_query = """match (n:change) with count(n) as change_count
                    match (n:context) with count(n) as context_count, change_count
                    return change_count, context_count"""
CHANGE_KEY_IDX_NAME = "change_key_idx"
CONTEXT_KEY_IDX_NAME = "context_key_idx"


def up(graph_client, dry_run=True):
    pprint("Adding index on key property for change and context nodes")

    create_change_key_idx_query = f"CREATE INDEX {CHANGE_KEY_IDX_NAME} IF NOT EXISTS FOR (c:change) ON (c.key)"
    create_context_key_idx_query = f"CREATE INDEX {CONTEXT_KEY_IDX_NAME} IF NOT EXISTS FOR (c:context) ON (c.key)"

    if dry_run:
        pprint("Non-Destructive")
        pprint(create_change_key_idx_query)
        pprint(create_context_key_idx_query)
        with graph_client.driver.session() as session:
            results = graph_client.query(session, count_query)
            pprint(f"will create key index on {results[0][0]} change nodes and {results[0][1]} context nodes")

    else:
        with graph_client.driver.session() as session:
            change_idx_response = graph_client.query(session, create_change_key_idx_query)
            context_idx_response = graph_client.query(session, create_context_key_idx_query)
            graph_client.query(session, version_update_query, version=NEW_VERSION)
            pprint(f"""Created '{CHANGE_KEY_IDX_NAME}' index on key label for change nodes
                    and '{CONTEXT_KEY_IDX_NAME}' index on key label for context nodes""")


def down(graph_client, dry_run=True):
    print("Removing index on key property for change and context nodes")

    drop_change_key_idx_query = f"DROP INDEX {CHANGE_KEY_IDX_NAME} IF EXISTS"
    drop_context_key_idx_query = f"DROP INDEX {CHANGE_KEY_IDX_NAME} IF EXISTS"

    if dry_run:
        with graph_client.driver.session() as session:
            results = graph_client.query(session, count_query)
            pprint(drop_change_key_idx_query)
            pprint(drop_context_key_idx_query)
            pprint(f"""Will drop '{CHANGE_KEY_IDX_NAME}' index on key label for change nodes
                        and '{CONTEXT_KEY_IDX_NAME}' index on key label for context nodes""")
    else:
        with graph_client.driver.session() as session:
            change_idx_response = graph_client.query(session, drop_change_key_idx_query)
            context_idx_response = graph_client.query(session, drop_context_key_idx_query)
            graph_client.query(session, version_update_query, version=NEW_VERSION - 1)
            pprint(f"""Dropped '{CHANGE_KEY_IDX_NAME}' index on key label for change nodes
                    and '{CONTEXT_KEY_IDX_NAME}' index on key label for context nodes""")
