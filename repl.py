"""
This should be used to get a REPL against local or remote DB environments.
Usage:

> ENV_FILE='.env.staging' python -i repl.py

"""

if True:  # noqa
    import dotenv
    from os import environ

    dotfile = environ.get('ENV_FILE', '.env')
    dotenv.load_dotenv(dotfile)

from api.models import get_graph_client, graph_instance
from api.models.folio import Folio
from api.models.post import Post
from api.models.user import User
from api.models.delta_record import DeltaRecord
from pprint import pprint


session = get_graph_client().driver.session()
print("use 'session' for your  db sessions")

# pprint(locals())
