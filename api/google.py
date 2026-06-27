from os import environ
import grpc
from google.cloud.tasks_v2 import CloudTasksClient
from google.cloud.tasks_v2.services.cloud_tasks.transports import CloudTasksGrpcTransport
from google.api_core.exceptions import AlreadyExists
GOOGLE_CLOUD_LOCATION = "us-west1"  # feels duplicate. not refactoring today. -ccm


def queue_google_task(task_name, process_path, queue_name):
    client = None
    process_url = None
    if environ.get('FAKE_QUEUE', False):
        channel = grpc.insecure_channel('localhost:8123')
        transport = CloudTasksGrpcTransport(channel=channel)
        client = CloudTasksClient(transport=transport)
    else:
        client = CloudTasksClient()
    process_url = f"{environ.get('WORKER_HOST')}{process_path}"
    project = environ["GOOGLE_CLOUD_PROJECT"]
    queue = client.queue_path(project, GOOGLE_CLOUD_LOCATION, queue_name)
    task = {
        "http_request": {
            "http_method": "GET",
            "url": process_url,
        },
        "name": client.task_path(
            project, GOOGLE_CLOUD_LOCATION, queue_name, task_name
        )
    }
    try:
        response = client.create_task(request={"parent": queue, "task": task})
    except AlreadyExists as e:
        print(f"Task already exists for {task_name}", e)
    except Exception as e:
        print(f"Failed to create task for {task_name}", e)
