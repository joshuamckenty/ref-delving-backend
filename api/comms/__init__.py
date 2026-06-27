import hashlib
from os import environ
from typing import ForwardRef, List
from unittest.mock import MagicMock
from urllib.parse import quote

import dotenv
import httpx
from fastapi import Depends
from postmarker.core import PostmarkClient
from postmarker.pytest import postmark_client

from api.models import gravatar_url
from api.utils import heaptrack

dotenv.load_dotenv()

User = ForwardRef('User')
Comment = ForwardRef('Comment')
Folio = ForwardRef('Folio')

POSTMARK_SENDER = "support@delving.com"
POSTMARK_COMMENTS_SENDER = "comments@delving.com"
if environ.get("ENVIRONMENT", "development") != "prod":
    POSTMARK_COMMENTS_SENDER = "comments@delving.com"


def get_postmark():
    if environ.get('FAKE_EMAIL', False):
        return fake_postmark_client()
    return real_postmark_client()


def real_postmark_client():
    return PostmarkClient(
        server_token=environ['POSTMARK_SERVER_TOKEN'])
    # account_token=environ['POSTMARK_ACCOUNT_TOKEN'])


def fake_postmark_client():
    mock = MagicMock()
    mock.emails.send_with_template.return_value = {}
    return mock


email_params = {'product_name': 'Delving',
                'product_url': environ['APP_BASE_URL'],
                'company_name': 'Delving, Inc.',
                'company_address': """113 Cherry Street
                                                PMB 38924
                                                Seattle, Washington
                                                98104-2205""",
                'login_url': f"{environ['APP_BASE_URL']}/api/auth/login",
                'trial_length': '14',
                'support_email': 'support@delving.com',
                'sender_name': 'Amy Herzog',
                'help_url': f"{environ['APP_BASE_URL']}/support"}


def send_welcome_email(user: User):
    postmark = get_postmark()
    postmark.emails.send_with_template(
        TemplateAlias='welcome',
        TemplateModel={**email_params,
                       'username': user.username,
                       'name': user.name,
                       'action_url': F"{environ['APP_BASE_URL']}/{user.username}"},
        From=POSTMARK_SENDER,
        To=user.email,
    )
    heaptrack("welcome-email", user.email)


def send_collab_invite_email(accept_url, from_user: User, to_user_email: str, new_user=False):
    postmark = get_postmark()
    template = 'collaborator-invitation'
    if new_user:
        template = 'new-collaborator-invitation'
    postmark.emails.send_with_template(
        TemplateAlias=template,
        TemplateModel={**email_params,
                       'invite_sender_name': from_user.name,
                       'action_url': accept_url},
        From=POSTMARK_SENDER,
        To=to_user_email,
    )
    heaptrack("collab-invite-email", to_user_email)


def send_new_version_email(contributors_name,
                           folio_name,
                           timestamp,
                           action_url,
                           notif_url,
                           recipients: List[str]):
    if not recipients:
        return
    postmark = get_postmark()
    template_model = {**email_params,
                      'contributors_name': contributors_name,
                      'folio_name': folio_name,
                      'timestamp': timestamp,
                      'action_url': action_url,
                      'notifications_url': notif_url
                      }
    postmark.emails.send_template_batch(*[{
        'TemplateAlias': 'post-notification',
        'TemplateModel': template_model,
        'From': POSTMARK_COMMENTS_SENDER,
        'To': recipient} for recipient in recipients])


def send_new_comment_email(commenter_name, folio_name, timestamp, contents, action_url, notif_url, recipients: List[str]):
    if not recipients:
        return
    postmark = get_postmark()
    template_model = {**email_params,
                      'commenter_name': commenter_name,  # comment.author.object.name,
                      'folio_name': folio_name,  # folio.name,
                      'timestamp': timestamp,  # comment.date_added,
                      'comment_details': contents,  # comment.contents,
                      'action_url': action_url,  # F"{environ['APP_BASE_URL']}{folio.url}",
                      'notifications_url': notif_url
                      }  # F"{environ['APP_BASE_URL']}/settings/profile"}
    postmark.emails.send_template_batch(*[{
        'TemplateAlias': 'comment-notification',
        'TemplateModel': template_model,
        'From': POSTMARK_COMMENTS_SENDER,
        'To': recipient} for recipient in recipients])
    # heaptrack("new-comment-email", to_user_email)  # JMC TODO - look up a batch method for this


def send_invite_email(from_user, customization, accept_url, to_user_email):
    postmark = get_postmark()
    template = 'customized-invitation'
    postmark.emails.send_with_template(
        TemplateAlias=template,
        TemplateModel={**email_params,
                       'invite_sender_name': from_user,
                       'action_url': accept_url,
                       'customization': customization},
        From=POSTMARK_SENDER,
        To=to_user_email,
    )
    heaptrack("invite-email", to_user_email)


def webhook_announce(name, email, title="Waitlist Signup", target_url=None):
    WEBHOOK_URL = environ.get("WEBHOOK_URL")
    if not WEBHOOK_URL:
        return
    clean_email = email.lower().encode("utf-8")
    if target_url is None:
        target_url = f"{environ['APP_BASE_URL']}/{name}"
    msg = {
        'text': f"{environ.get('ENVIRONMENT')}: {title} from *{name}* {email}. See more here {target_url}"}
    if environ.get('ENVIRONMENT', 'development') in ['development', 'test']:
        print(msg)
    else:
        threadkey = hashlib.md5(clean_email).hexdigest()
        httpx.post(WEBHOOK_URL, json=msg, params={"threadKey": threadkey})


def try_webhook_announce(name, email, title="Waitlist Signup", target_url=None):
    try:
        webhook_announce(name, email, title, target_url)
    except Exception as e:
        print(f"Error announcing {name} {email} {title} to webhook: {e}")
