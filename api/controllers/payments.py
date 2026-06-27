import json
import os
from typing import Optional
from urllib.parse import quote

import stripe
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import RedirectResponse
from neo4j import Session

from api.comms import try_webhook_announce
from api.controllers.depends import (get_db_session, get_delving_user,
                                     owned_account)
from api.models.account import (FREE_ACCOUNT, STATUS_CANCELLED, STATUS_PAID,
                                STATUS_PENDING_CANCELLATION, STATUS_TRIAL,
                                Account)
from api.models.user import User

router = APIRouter(tags=["stripe"])


@router.get("/stripe/redirect")
async def stripe_redirect(session_id: str, session: Session = Depends(get_db_session)):
    stripe.api_key = os.environ["STRIPE_API_KEY"]
    stripe_session = stripe.checkout.Session.retrieve(session_id)
    customer = stripe.Customer.retrieve(stripe_session.customer)
    # TODO: Consider error handling no customer here?
    user = User.get_by_email(session, customer["email"])
    if not user:
        return RedirectResponse(F"{os.environ['APP_BASE_URL']}/api/auth/signup?email={quote(customer['email'])}")
    return RedirectResponse(F"{os.environ['APP_BASE_URL']}/api/auth/login?email={quote(customer['email'])}")


@router.get('/stripe/create-customer-portal-session')
def customer_portal(account: Optional[Account] = Depends(owned_account),
                    session=Depends(get_db_session)):
    # Authenticate your user.
    stripe.api_key = os.environ["STRIPE_API_KEY"]
    if not account:
        return {"url": f"{os.environ['APP_BASE_URL']}/pricing"}
    customer_id = account.stripe_customer_id
    session = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=f"{os.environ['APP_BASE_URL']}/settings/account"
    )
    return {"url": session.url}


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request, stripe_signature: str = Header(None), session: Session = Depends(get_db_session)):
    webhook_secret = os.environ["STRIPE_WEBHOOK_SECRET"]
    stripe.api_key = os.environ["STRIPE_API_KEY"]
    data = await request.body()
    event = None
    try:
        event = stripe.Webhook.construct_event(
            payload=data,
            sig_header=stripe_signature,
            secret=webhook_secret
        )
        event_data = event['data']
    except Exception as e:
        return {"error": str(e)}

    event_type = event['type']
    print('Stripe event:', event_type)
    print(event)
    try_webhook_announce("System", "support@delving.com", title=f"Stripe: *{event_type}*")

    if event_type == 'customer.created':
        email = event['data']["object"]["email"]
        user = User.get_by_email(session, email, create_if_missing=True)
        existing_account = Account.get_by(session=session, stripe_customer_id=event["data"]["object"]["id"])
        if existing_account:
            return  # duplicate webhook, don't duplicate the account
        account = Account.create_account(session=session, owner_user=user, stripe_customer_id=event["data"]["object"]["id"])

    elif event_type == 'customer.deleted':
        stripe_customer_id = event["data"]["object"]["id"]
        accounts = Account.get_all_by(session=session, stripe_customer_id=stripe_customer_id)
        for account in accounts:
            account.status = STATUS_CANCELLED
            account.save()

    elif event_type in ['customer.subscription.created', 'customer.subscription.updated']:
        sub = event["data"]["object"]
        update_account_from_subscription_object(session, sub)

    elif event_type == 'customer.subscription.deleted':
        sub = event["data"]["object"]
        customer_id = sub["customer"]
        account = Account.get_by(session=session, stripe_customer_id=customer_id)
        if not account:
            raise Exception("Can't delete a subscription if there's no account!")
        account.status = STATUS_CANCELLED
        account.save()
    else:
        print(f'unhandled event: {event_type}')

    return {"status": "success"}


def update_account_from_subscription_object(session, sub):
    customer_id = sub["customer"]
    sub_item = sub["items"]["data"][0]
    sub_item_id = sub_item["id"]
    account = Account.get_by(session=session,
                             stripe_customer_id=customer_id,
                             stripe_subscription_id=sub_item_id)
    if not account:
        customer = stripe.Customer.retrieve(customer_id)
        user = User.get_by_email(session=session, email=customer["email"])
        if not user:
            return  # Maybe already deleted?
        account = Account.create_account(session=session, owner_user=user, stripe_customer_id=customer_id)

    account.stripe_subscription_id = sub_item_id
    product = stripe.Product.retrieve(sub_item["plan"]["product"])
    account.plan_type = product.metadata.get("plan_type", FREE_ACCOUNT)
    if sub.get("cancel_at"):
        account.status = STATUS_PENDING_CANCELLATION
    elif sub.get("status") == "trialing":
        account.status = STATUS_TRIAL
    elif sub.get("status") == "canceled":
        account.status = STATUS_CANCELLED
    else:
        account.status = STATUS_PAID
    account.quantity = sub_item.get("quantity", 1)
    account.save()
