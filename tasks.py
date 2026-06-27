import os
from pathlib import Path
import re
from invoke import task
import importlib
import dotenv
from api.models import get_graph_client
from api.models.folio import Folio
from api.models.user import User
from api.test.helpers import create_post_from_delve_workbook
from api.test.users import delving_user
from engine.delvewb import DelveWorkbook


dotenv.load_dotenv()


@task
def auth0export(c):
    c.run("a0deploy export --strip --format yaml --output_folder auth0/ \
        --config_file ./auth0/dev-config.json --secret $AUTH0_CLIENT_SECRET")


@task
def auth0import(c, env="dev"):
    c.run(f"a0deploy import --input_file auth0/tenant.yaml auth0/ \
        --config_file ./auth0/{env}-config.json")


@task
def clean(c):
    c.run("rm -rf redis-data")
    c.run("rm -rf neo-data")
    c.run("rm -rf tests/neo-data")
    c.run("rm -rf buckets")
    c.run("mkdir -p redis-data")
    c.run("mkdir -p buckets")


@task
def purge_delta_cache(c, env="dev", dry_run=False):
    if env != "dev":
        dotenv.load_dotenv(f".env.{env}", override=True)

    delete_delta_query = "call apoc.periodic.iterate('MATCH (x:delta) return x','detach delete x',{batches:1000})"
    delete_context_query = "call apoc.periodic.iterate('MATCH (x:context) return x','detach delete x',{batches:1000})"
    delete_change_query = "call apoc.periodic.iterate('MATCH (x:change) return x','detach delete x',{batches:1000})"
    delete_changeset_query = "call apoc.periodic.iterate('MATCH (x:changeset) return x','detach delete x',{batches:1000})"

    if env == "dev":
        delete_delta_query = 'MATCH (x:delta) detach delete x'
        delete_context_query = 'MATCH (x:context) detach delete x'
        delete_change_query = 'MATCH (x:change) detach delete x'
        delete_changeset_query = 'MATCH (x:changeset) detach delete x'

    graph_client = get_graph_client()
    if dry_run:
        print("#### dry run: ######")
        print(delete_delta_query)
        print(delete_context_query)
        print(delete_change_query)
        print(delete_changeset_query)

    else:
        with graph_client.driver.session() as session:
            graph_client.query(session, delete_delta_query)
            graph_client.query(session, delete_context_query)
            graph_client.query(session, delete_change_query)
            graph_client.query(session, delete_changeset_query)

    print("All done.")


@task
def get_api_version(c, env="dev"):
    if env != "dev":
        dotenv.load_dotenv(f".env.{env}", override=True)
    graph_client = get_graph_client()
    query = "MATCH (a:api_singleton) RETURN a.version"
    response = None
    with graph_client.driver.session() as session:
        response = graph_client.query(session, query)
    graph_client.driver.close()

    if not response:
        return 0
    version = response[0][0]
    print(f"Current API version: {version}")
    return version


@task
def run_migration(c, migration_path, env="dev", direction="up", dry_run=True):
    if env != "dev":
        dotenv.load_dotenv(f".env.{env}", override=True)
    graph_client = get_graph_client()
    spec = importlib.util.spec_from_file_location(
        "thismigration", migration_path)
    dynamic_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dynamic_module)
    current_version = get_api_version(c, env)
    target_version = dynamic_module.target_version()
    if dry_run:
        print("DRY RUN:")
    print(f'Current version is {current_version}')
    if direction == "up":
        if current_version != target_version - 1:
            print(f"MIGRATION {direction} IMPOSSIBLE")
            print(f'Migration {target_version} requires Current version {target_version - 1}')
            return
        dynamic_module.up(graph_client, dry_run)
    if direction == "down":
        if current_version != target_version:
            print(f"MIGRATION {direction} IMPOSSIBLE")
            print(f'{direction} Migration {target_version} requires version {target_version}')
            return
        dynamic_module.down(graph_client, dry_run)
    new_version = get_api_version(c, env)
    print(f"Updated Version = {new_version}")
    graph_client.close()


@task
def pull(c):
    c.run("git fetch")
    c.run("git pull")


@task
def install(c):
    c.run("pip install -r requirements.txt --upgrade")


@task
def run_services(c):
    c.run("mkdir -p neo-data")
    c.run("mkdir -p buckets")
    c.run("mkdir -p redis-data")
    c.run("docker-compose up --remove-orphans", pty=True)


@task
def run_api(c):
    c.run(
        "PYTHONPATH=. PORT=8000 uvicorn api.api:start_app --factory --reload --log-config=log_conf.yml", pty=True
    )


@task
def latest_migration(c):
    cwd = os.getcwd()
    migration_directory = os.path.join(cwd, "api", "migrations")
    files_in_dir = os.listdir(migration_directory)
    max_version = 0
    latest_migration_file = ""
    for file in files_in_dir:
        # match the file name with the pattern
        match = re.match(r"(m([0-9]+)_)", file)
        if match is None:
            continue
        version = int(match.group(2))
        if version > max_version:
            max_version = version
            latest_migration_file = file
    print("Latest migration version is: " + str(max_version))
    print(latest_migration_file)
    return max_version


@task
def check_api_version(c, env="dev"):
    if env != "dev":
        dotenv.load_dotenv(f".env.{env}", override=True)
    current_db_version = get_api_version(c)
    last_migration = latest_migration(c)
    if int(current_db_version) != int(last_migration):
        print("Current DB version is *not* up to date")
    else:
        print("Current DB version is up to date")

    print("Current DB version: " + str(current_db_version))
    print("Latest migration version: " + str(last_migration))


@task(pre=[pull, install, check_api_version])
def daily(c):
    pass


@task
def repl(env="dev"):
    print("Use this: ENV_FILE='.env.staging' python -i repl.py")


@task
def make_sample_user(env="dev"):
    sample_user_email = os.environ.get("NEW_USER_COPY_FOLIOS_FROM_USER_WITH_EMAIL")
    graph_client = get_graph_client()
    with graph_client.driver.session() as session:
        user = User.get_by(session, user_id="sample_user")
        if not user:
            with delving_user(session, user_id="sample_user", name="Delving Sample User", email=sample_user_email) as user:
                folio = Folio.create_folio(session, user, "Sample Workbook")
                path = Path(__file__).resolve().parents[0] / "fixtures"
                for wb in path.glob("labelled/*.xlsx"):
                    if str(wb).startswith("~$"):
                        continue
                    try:
                        workbook = DelveWorkbook(str(wb))
                        post = create_post_from_delve_workbook(session, workbook, user)
                        folio.claim_post(post)
                    except:  # noqa
                        pass
    graph_client.driver.close()


@task
def purge_tasks(env="dev"):
    pass

# run all migrations.. from copilot. wip. -ccm
# #        if file.endswith(".py"):
#             print(file)
#             run_migration(c, os.path.join(migration_directory, file))
