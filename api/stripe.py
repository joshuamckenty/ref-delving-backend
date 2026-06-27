import os

import stripe


def create_usage_record(subscription_id, quantity):
    stripe.api_key = os.environ["STRIPE_API_KEY"]
    stripe.SubscriptionItem.create_usage_record(
        subscription_id,
        quantity=quantity
    )
