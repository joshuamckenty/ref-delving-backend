from datetime import datetime
import hashlib
import requests
import os


def short_datetime(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def heaptrack(event, identity):
    if os.environ.get("ENVIRONMENT") not in ["production", "staging"]:
        return
    heapAppId = "2423517086"
    if os.environ["ENVIRONMENT"] == "staging":
        heapAppId = "216880894"
    url = "https://heapanalytics.com/api/track"
    headers = {
        "accept": "application/json",
        "content-type": "application/json"
    }
    payload = {
        "app_id": heapAppId,
        "identity": identity,
        "event": event
    }
    response = requests.post(url, json=payload, headers=headers)
    print(response.text)


def hash_file(file_data):
    h = hashlib.new("md5")
    h.update(file_data)
    return h.hexdigest()


def hash_file_at_path(local_file_path):
    hash = ""
    with open(local_file_path, 'rb') as local_file:
        hash = hash_file(local_file.read())
    return hash
