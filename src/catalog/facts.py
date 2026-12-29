"""Benefit rules quoted from the HealthSpring 2026 booklet.

Each entry is ``ref_id: (topic, page, quote)``. Ingestion refuses to write a catalog
unless every quote appears word for word on the stated page of the PDF.
"""

from __future__ import annotations

HEALTHSPRING_FACTS: dict[str, tuple[str, int, str]] = {
    "fact:quarterly_load": (
        "allowance",
        4,
        "Your OTC benefit will be loaded automatically onto your HealthSpring Flex card "
        "each quarter.",
    ),
    "fact:allowance_amount": (
        "allowance",
        5,
        "Confirm the amount of your quarterly OTC allowance benefit by reviewing your "
        "Evidence of Coverage (EOC).",
    ),
    "fact:no_rollover": (
        "rollover",
        5,
        "Use your allowance benefit before the end of each quarter. Unused benefit amounts "
        "will not roll over into the next quarter or following year.",
    ),
    "fact:helps_cover": (
        "overview",
        2,
        "This benefit helps cover the cost of OTC and health-related pharmacy products that "
        "can help you stay healthy.",
    ),
    "fact:selection": (
        "overview",
        5,
        "There are hundreds of health and wellness products that you can choose from within "
        "the pages of this catalog or in a retail store.",
    ),
    "fact:balance": (
        "balance",
        4,
        "Check your card balance by going to HealthSpringFlex.com or calling our customer care "
        "team at 1-866-851-1579 (TTY 711), Monday - Friday, 8 a.m. - 11 p.m. ET.",
    ),
    "fact:not_cash": (
        "balance",
        4,
        "This card is not redeemable for cash and you can't get cash back.",
    ),
    "fact:over_allowance": (
        "payment",
        5,
        "For orders that exceed your benefit amount, you may use Mastercard®, Visa®, Discover® "
        "or American Express® to pay the difference. Applicable sales tax will be applied to "
        "your order.",
    ),
    "fact:disenroll": (
        "eligibility",
        5,
        "If you disenroll from your HealthSpring plan, your OTC benefit will automatically end.",
    ),
    "fact:order_online": (
        "ordering",
        6,
        "If you would like to place your order online, log in at HealthSpringFlex.com and "
        "scroll to the Shop section.",
    ),
    "fact:online_deadline": (
        "ordering",
        7,
        "Online orders for the quarter must be placed prior to midnight Eastern Time of the "
        "last day of the period.",
    ),
    "fact:order_phone": (
        "ordering",
        8,
        "If you would like to place your order over the phone, our customer care team is "
        "available to take your call.",
    ),
    "fact:order_mail": (
        "ordering",
        8,
        "You may place an order of OTC products by mailing in an order form.",
    ),
    "fact:stores": (
        "stores",
        9,
        "Participating stores include Walmart®, Walgreens®, Dollar General®, CVS® and more. "
        "Visit HealthSpringFlex.com to find a complete list of participating stores. Not every "
        "store is in our network.",
    ),
    "fact:no_pin": (
        "stores",
        9,
        "Your card does not include a PIN number, so select the credit option.",
    ),
    "fact:shipping": (
        "delivery",
        10,
        "Ordering through this catalog offers the convenience of free shipping to your home. "
        "Therefore, prices may be higher than in retail stores.",
    ),
    "fact:delivery_time": (
        "delivery",
        10,
        "For delivery, please allow five to seven business days from the time your order is "
        "placed.",
    ),
    "fact:one_order": (
        "delivery",
        10,
        "For delivery, you may place up to one order per quarter with your allowance.",
    ),
    "fact:returns": (
        "returns",
        10,
        "For this reason, we do not allow returns or exchanges. Please call 1-866-851-1579 "
        "(TTY 711) within 30 days of placing your order if: - You haven’t received your order. "
        "- You received a defective or damaged item.",
    ),
    "fact:price_change": (
        "price",
        10,
        "Pricing listed in the catalog may be subject to change. Pricing online and at the "
        "point of sale may change during the plan year.",
    ),
    "fact:part_b_d": (
        "part_b_d",
        10,
        "When you are eligible to receive these items under Part B or Part D, you may not "
        "purchase these items through your Part C supplemental OTC benefit.",
    ),
    "fact:dual_purpose": (
        "dual_purpose",
        10,
        "In order to purchase these items under your plan, your personal physician must "
        "recommend them to you for a specific diagnosed condition.",
    ),
    "legal:cms_note": (
        "legal",
        64,
        "PLEASE NOTE: The items covered by the benefit are limited to items that are consistent "
        "with CMS guidance in the most recent version of chapter 4 of the Medicare Managed Care "
        "Manual or other CMS published regulatory guidance. Under certain circumstances, items "
        "may be covered under either Part B or Part D. When an item is covered by Part B or D due "
        "to particular circumstances, you would not use your OTC benefit to obtain this item "
        "because it is covered by Medicare in those circumstances. Consult with your doctor with "
        "any health or medical questions.",
    ),
    "legal:ownership": (
        "legal",
        64,
        "HealthSpring products and services are provided exclusively by or through operating "
        "subsidiaries of Health Care Service Corporation, a Mutual Legal Reserve Company. © 2025 "
        "Health Care Service Corporation. All Rights Reserved.",
    ),
}
