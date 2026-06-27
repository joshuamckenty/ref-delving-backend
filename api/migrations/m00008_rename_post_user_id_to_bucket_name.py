from pprint import pprint

from slugify import slugify
from api.models.post import Post
from api.models.folio import Folio  # PRAGMA: Need side effect


NEW_VERSION = 8


def target_version():
    return NEW_VERSION


def up(graph_client, dry_run=True):
    with graph_client.driver.session() as session:
        post_query = "match (p:post) return p.owner, p.post_id"
        posts = graph_client.query(session, post_query)
        for post in posts:
            pprint(post)
            bucket_name = slugify(f"delving-{post[0]}-default").replace("google", "foogle")
            post_update = " match (p:post {post_id: $post_id } ) where p.owner is not null set p.bucket_name = $bucket_name, p.owner = null return p"
            if dry_run:
                pprint(f"{post_update}: {post[1]} {bucket_name}")
            else:
                pprint(f"Updating {post[1]} to {bucket_name}")
                graph_client.query(session, post_update, post_id=post[1], bucket_name=bucket_name)

    version_update_query = f"MERGE (a:api_singleton) SET a = {{version: {NEW_VERSION} }}"
    if dry_run:
        pprint(version_update_query)
    else:
        with graph_client.driver.session() as session:
            graph_client.query(session, version_update_query)


def down(graph_client, dry_run=True):
    print("DESTRUCTIVE, no downgrade.")
