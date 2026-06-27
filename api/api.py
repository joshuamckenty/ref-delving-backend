import dotenv  # noqa

dotenv.load_dotenv()  # noqa

import importlib
import logging
import logging.config
import os
import site
import sys
from os import environ
from typing import Dict

import fastapi
import neo4j
import sentry_sdk
import uvicorn
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from fastapi_route_logger_middleware import RouteLoggerMiddleware
from sentry_sdk.integrations.asgi import SentryAsgiMiddleware
from sentry_sdk.integrations.redis import RedisIntegration
from starlette.middleware.gzip import GZipMiddleware

from api.auth import (get_auth0_guest_sdk, get_auth0_sdk,
                      get_test_auth0_guest_sdk, get_test_auth0_sdk)
from api.profile import ServerTimingMiddleware

yappi = None
try:
    import yappi
except ImportError:
    pass


logging.config.fileConfig(f"{os.path.dirname(__file__)}/../logging.conf")

ORIGIN_REGEX = "https://(.*delving-co\.vercel\.app|.*\.cosent\.io|.*\.plausible\.co|.*\.delving.com)"  # noqa
origins = [
    "http://127.0.0.1:3000",
    "https://127.0.0.1:3000",
    "http://localhost:3000",
    "https://localhost:3000",
    'https://localhost:4000',
    'https://127.0.0.1:4000',
]
SENTRY_DSN = "https://cab671527bbf48c8a69f09cb1eefeb03@o1155665.ingest.sentry.io/6236259"


def start_app():
    sentry_debug = environ.get('ENVIRONMENT', 'development') in ['development', 'staging', 'test']
    if environ.get('ENVIRONMENT', 'development') in ['production', 'staging', 'worker']:
        sentry_sdk.init(
            SENTRY_DSN,
            integrations=[
                # StarletteIntegration(),
                # FastApiIntegration(),
                RedisIntegration(),
            ],
            traces_sample_rate=1.0,
            environment=environ["ENVIRONMENT"],
            debug=sentry_debug,
            send_default_pii=True,  # sentry_debug,
            in_app_include=['api', 'engine'],
            in_app_exclude=['api.profile']
        )

    app = FastAPI()

    # @app.on_event("startup")
    # async def startup():
    FastAPICache.init(InMemoryBackend(), prefix="fastapi-cache")

    controllers = ['sandbox', 'root', 'admin', 'account', 'payments', 'comment',
                   'post', 'review', 'delta', 'invite', 'user', 'folios_list', 'folio']
    for controller in controllers:
        module = importlib.import_module(f"api.controllers.{controller}")
        app.include_router(module.router)
        if hasattr(module, 'public_router'):
            app.include_router(module.public_router)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        exc_str = f'{exc}'.replace('\n', ' ').replace('   ', ' ')
        logging.error(f"{request}: {exc_str}")
        content = {'status_code': 10422, 'message': exc_str, 'data': None}
        return JSONResponse(content=content, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,  # allow_origins=["*"],
        allow_origin_regex=ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=['trace-id', 'sentry-trace']
    )
    app.add_middleware(GZipMiddleware, minimum_size=10)

    if environ.get('FAKE_AUTH', False):
        app.dependency_overrides[get_auth0_sdk] = get_test_auth0_sdk
        app.dependency_overrides[get_auth0_guest_sdk] = get_test_auth0_guest_sdk
    else:
        app.dependency_overrides.pop(get_auth0_sdk, None)
        app.dependency_overrides.pop(get_auth0_guest_sdk, None)

    # JMC TODO: Use the Sentry Trace-Id in all logging messages (to stitch together profile logging and access logs
    track: Dict[str, str] = {
        "db_exec": neo4j.Session.execute_read.__qualname__,
        "pydantic": fastapi.routing.serialize_response.__qualname__,
        "render": Response.render.__qualname__
    }
    app.add_middleware(ServerTimingMiddleware, calls_to_track=track)

    logging.getLogger("uvicorn.access").disabled = False

    @app.exception_handler(Exception)
    async def catch_all_exception_handler(request: Request, exc: Exception):
        pretty_errors.excepthook(*sys.exc_info())
        return fastapi.responses.JSONResponse(content={'message': 'Unexpected error occured. We already fixin it.'},
                                              status_code=fastapi.status.HTTP_500_INTERNAL_SERVER_ERROR)

    @app.on_event("shutdown")
    async def shutdown():
        from api.models import get_graph_client  # noqa
        get_graph_client().close()

    import pretty_errors  # noqa

    pretty_errors.configure(filename_display=pretty_errors.FILENAME_FULL, top_first=True, always_display_bottom=False)
    for path in site.getsitepackages():
        pretty_errors.blacklist(path)

    if environ.get('ENVIRONMENT', 'development') in ['production', 'staging', 'worker']:
        app = SentryAsgiMiddleware(app)

    return app


if __name__ == "__main__":
    app = start_app()
    uvicorn.run(app, port=8000, access_log=True, log_level="info",
                host="0.0.0.0",
                ssl_keyfile="../certs/localhost.key",
                ssl_certfile="../certs/localhost.crt")
