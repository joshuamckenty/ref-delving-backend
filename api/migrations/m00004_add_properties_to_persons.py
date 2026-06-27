from pprint import pprint
from api.models.user import User


NEW_VERSION = 4

def target_version():
    return NEW_VERSION

def up(graph_client, dry_run=True):
    update_user_id_query = "MATCH (p:person) SET p.user_id = p.auth0id"

    if dry_run:
        pprint("Non-Destructive")
        pprint(update_user_id_query)
    else:
        with graph_client.driver.session() as session:    
            graph_client.query(session, update_user_id_query)

    persons_query = "MATCH (p:person) WHERE p.username is NULL return p"
    for record in [x[0] for x in graph_client.query(graph_client.driver.session(), persons_query)]:
        if record['email'] is not None:
            username = User.generate_username_from_string(graph_client.driver.session(), record['email'])
            update_person_query = f"MATCH (p:person {{ user_id: '{record['user_id']}' }}) set p.username = '{username}' "
            if dry_run:
                pprint(update_person_query)
            else:
                with graph_client.driver.session() as session:    
                    graph_client.query(session, update_person_query)

    version_update_query = f"MERGE (a:api_singleton) SET a = {{version: {NEW_VERSION} }}"
    if dry_run:
        pprint(version_update_query)
    else:
        with graph_client.driver.session() as session:
            graph_client.query(session, version_update_query)


def down(graph_client, dry_run=True):
    print("DESTRUCTIVE, no downgrade.")
