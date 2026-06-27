FROM ghcr.io/delving-co/base
# python:3.10
ARG AUTHED_ARTIFACT_REG_URL

#FROM ghcr.io/delving-co/base:latest
WORKDIR /code
COPY ./requirements.txt /code/requirements.txt

RUN pip install --no-cache-dir --upgrade --extra-index-url ${AUTHED_ARTIFACT_REG_URL} -r /code/requirements.txt
COPY ./api /code/api
COPY ./engine /code/engine
COPY ./fixtures /code/fixtures
COPY logging.conf /code/logging.conf

# Copies your code file from your action repository to the filesystem path `/` of the container
COPY entrypoint.sh /entrypoint.sh

# Code file to execute when the docker container starts up (`entrypoint.sh`)
ENTRYPOINT ["/entrypoint.sh"]

# CMD ["sh", "-c", "sleep 30 ; pytest"]
# CMD ["gunicorn", "--reload", "-w", "4", "-k", "uvicorn.workers.UvicornWorker", "api.api:app", "--log-file", "-"]
