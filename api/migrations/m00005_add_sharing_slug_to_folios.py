from pprint import pprint
from api.models.folio import Folio


NEW_VERSION = 5

def target_version():
    return NEW_VERSION

def up(graph_client, dry_run=True):
    folios = Folio.get_all_by(graph_client.driver.session())
    for folio in folios:
        folio.generate_sharing_slug()
        if dry_run:
            pprint(f"Folio now looks like: {folio}")
        else:
            folio.save()

    version_update_query = f"MERGE (a:api_singleton) SET a = {{version: {NEW_VERSION} }}"
    if dry_run:
        pprint(version_update_query)
    else:
        with graph_client.driver.session() as session:
            graph_client.query(session, version_update_query)


def down(graph_client, dry_run=True):
    print("DESTRUCTIVE, no downgrade.")
