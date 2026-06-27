from os import environ

import pytest

from api.models.account import Account


def test_create_account(session, default_delving_user):
    account = Account.create_account(session=session, owner_user=default_delving_user)
    assert account.account_id


def test_claim_user(session, default_delving_user):
    account = Account.create_account(session=session, owner_user=default_delving_user)
    # account.claim_user(default_delving_user)
    assert account.owner.name == 'Josh McKenty'
    assert len(account.members) == 1

    user = account.members[0].object
    assert len(user.membership_rels) > 0
    assert user.membership_rels[0].subject.account_id == account.account_id


def test_claim_users(session, default_delving_user, random_delving_user):
    account = Account.create_account(session=session, owner_user=default_delving_user)
    account.claim_user(random_delving_user)
    assert len(account.members) == 2
    account.remove_member(random_delving_user)
    assert len(account.members) == 1
