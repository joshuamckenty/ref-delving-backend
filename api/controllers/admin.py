from fastapi import APIRouter, Depends

from api.controllers.depends import get_db_session
from api.models import get_graph_client

router = APIRouter(tags=["admin"])


def mark_sandbox_folios_private(session):
    query_str = """
        match (pe:person)-[o:OWNS]->(f:folio)
            where
            pe.email contains "anon+"
            and f.public = true
            and toFloat(o.date_claimed) < ((timestamp() / 1000) - 3600)
        set f.public = false"""
    get_graph_client().query(session, query_str)


@router.api_route("/task/cleanup", methods=['GET'])
def cleanup(session=Depends(get_db_session)):
    mark_sandbox_folios_private(session)
    return {"status": "success"}
