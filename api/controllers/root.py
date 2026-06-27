from fastapi import APIRouter
from fastapi_cache import FastAPICache

router = APIRouter(tags=["admin"])


@router.api_route("/", methods=['GET', 'HEAD'])
def read_root():
    return {"Hello": "World"}


@router.get("/error")
def root_error():
    division_by_zero = 1 / 0
    return {"Hello": "Error"}


@router.get("/cacheclear")
async def cache_clear():
    await FastAPICache.clear()


@router.get("/cachedisable")
async def cache_disable():
    FastAPICache.reset()
    FastAPICache.init(backend=None, enable=False)
