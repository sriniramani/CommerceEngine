"""What kind of site an address belongs to, and what to call the brand behind it."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# By the main part of the domain. forum, video, journal and reviews are the demo's own sites.
KINDS = {
    "forum": {"forum", "reddit", "quora", "longecity"},
    "video": {"video", "youtube", "youtu", "vimeo", "tiktok"},
    "medical": {"journal", "nih", "pubmed", "medlineplus", "mayoclinic", "clevelandclinic",
                "examine", "webmd", "msdmanuals", "springer", "harvard", "fda", "doi", "wikipedia"},
    "review": {"reviews", "consumerlab", "labdoor", "healthline",
               "verywellhealth", "verywellfit", "forbes",
               "garagegymreviews", "barbend", "trustpilot", "innerbody", "medicalnewstoday",
               "health", "eatingwell", "menshealth", "womenshealthmag", "wirecutter", "nytimes",
               "everydayhealth", "prevention", "bodybuilding", "sleepfoundation", "cnn", "today",
               "goodhousekeeping", "yahoo", "fortune", "self", "consumerreports"},
    "retailer": {"amazon", "walmart", "target", "iherb", "costco", "cvs", "walgreens", "ebay",
                 "vitacost", "gnc", "vitaminshoppe", "samsclub", "kroger", "instacart",
                 "wholefoodsmarket", "swansonvitamins", "luckyvitamin", "heb"},
    "social": {"facebook", "instagram", "pinterest", "linkedin", "x", "twitter", "medium",
               "substack"},
}  # fmt: skip
OFF_PAGE = ["reddit.com", "youtube.com", "healthline.com", "consumerlab.com", "labdoor.com",
            "verywellhealth.com", "garagegymreviews.com", "innerbody.com"]  # fmt: skip
_PRODUCT_PAGE = re.compile(r"/(?:products?|shop|p|pd|item|store)/[^/?#]+", re.I)
_SECOND = {"co", "com", "org", "gov", "ac"}


def host(url: str) -> str:
    return urlsplit(url).netloc.lower().split(":")[0].removeprefix("www.")


def label(url: str) -> str:
    """The main part of the domain: ``shop.jarrow.com`` gives ``jarrow``."""
    parts = host(url).split(".")
    if len(parts) > 2 and parts[-2] in _SECOND:
        parts = parts[:-1]
    return parts[-2] if len(parts) > 1 else parts[0]


def kind(url: str) -> str:
    """One of KINDS, "brand" for a product page elsewhere, or "other"."""
    name, where = label(url), host(url)
    if where.endswith((".gov", ".edu")):
        return "medical"
    known = next((k for k, names in KINDS.items() if name in names), "")
    return known or ("brand" if _PRODUCT_PAGE.search(urlsplit(url).path) else "other")


def is_product_page(url: str) -> bool:
    return kind(url) == "brand"


def same_site(url: str, domain: str) -> bool:
    where = host(url)
    return where == domain or where.endswith(f".{domain}")


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def names(text: str, brand: str) -> bool:
    """True if the text names the brand, however it is spaced: "Rival A" or "RivalA"."""
    words = re.findall(r"[a-z0-9]+", brand.lower())
    return bool(words) and bool(
        re.search(rf"(?<![a-z0-9]){'[^a-z0-9]*'.join(words)}(?![a-z0-9])", text.lower())
    )
