from os import environ

import pytest

from api.comms import send_collab_invite_email, send_welcome_email
from api.models.user import ROLES


# @pytest.mark.skip("Don't use up our transactions in testing")
def test_send_welcome_email(default_delving_user):
    send_welcome_email(default_delving_user)


# @pytest.mark.skip("Don't use up our transactions in testing")
def test_send_collab_invite_email(paid_delving_user, default_user_session, default_delving_user, basic_folio):
    invited_email = "joshua.mckenty+postmarktest@delving.co"
    invite_response = default_user_session["client"].get(f"/invite/folio/{basic_folio.folio_id}", params={
        "email": invited_email,
        "role": ROLES.CONTRIBUTOR.value}).json()
    full_url = F"{environ['APP_BASE_URL']}{invite_response['url']}"
    send_collab_invite_email(full_url, default_delving_user, invited_email)
