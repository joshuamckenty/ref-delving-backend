from typing import Dict, List

from fastapi import APIRouter, Depends, Security
from pydantic import BaseModel

from api.auth import DelvingAuth0User, get_auth0_sdk
from api.controllers.depends import (get_auth0_user, get_db_session,
                                     get_delving_user, implicit_scheme,
                                     owned_account)
from api.models.account import Account
from api.models.user import User

router = APIRouter(dependencies=[Depends(get_auth0_sdk().implicit_scheme)], tags=["account"])


class MemberList(BaseModel):
    members: List[Dict] = []


@router.get("/user/accounts")
async def user_account_list(
    auth0_user: DelvingAuth0User = Security(get_auth0_user),
        user: User = Depends(get_delving_user)):
    accounts = user.get_accounts()
    return {"user": user, "auth0_user": auth0_user, "accounts": accounts}


@router.put("/account/{account_id}/add_members")
async def add_members(memberlist: MemberList, account: Account = Depends(owned_account), session=Depends(get_db_session)):
    for member in memberlist.members:
        invited_user = User.get_by_email(session, member["email"], create_if_missing=True)
        account.add_member(invited_user)


@router.delete("/account/{account_id}/remove_members")
async def remove_members(memberlist: MemberList, account: Account = Depends(owned_account), session=Depends(get_db_session)):
    for member in memberlist.members:
        remove_user = User.get_by_email(session, member["email"])
        if remove_user:
            account.remove_member(remove_user)
