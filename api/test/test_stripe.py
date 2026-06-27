from api.stripe import create_usage_record


def test_create_usage_record(session, paid_delving_user):
    sub_item_id = paid_delving_user.membership_rels[0].subject.stripe_subscription_id
    # sub_item_id = "si_N951Arm2qlthDz"
    create_usage_record(sub_item_id, 1)
