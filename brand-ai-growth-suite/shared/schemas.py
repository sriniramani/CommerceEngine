"""Strict types that pass between the steps. Database tables are in db.py."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Pillar = Literal["seo", "aeo", "geo"]
PromptKind = Literal["commercial", "informational", "conversational"]
Priority = Literal["high", "medium", "low"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ingredient(Strict):
    name: str
    amount: str


class FeedItem(Strict):
    """One row of the inventory feed."""

    sku: str = Field(min_length=1, max_length=40, pattern=r"^[\w.-]+$")
    name: str = Field(min_length=2, max_length=200)
    category: str
    ingredients: list[Ingredient] = Field(min_length=1)
    dosage: str
    price: float = Field(gt=0)
    url: str = Field(pattern=r"^https?://")
    units_sold_90d: int = Field(ge=0)
    certifications: list[str] = []
    current_description: str = ""
    # Optional. Without them the content leaves a gap for a person rather than guess.
    topic: str = ""  # what shoppers call it, such as "magnesium glycinate"
    goal: str = ""  # what they want it for, such as "sleep"
    warnings: list[str] = []
    gtin: str = Field(default="", pattern=r"^(\d{8}|\d{12,14})?$")
    image_url: str = ""
    video_url: str = ""
    availability: str = Field(
        default="unknown", pattern=r"^(in_stock|out_of_stock|pre_order|backorder|unknown)$"
    )
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int = Field(default=0, ge=0)
    simulated: bool = False


class Prompt(Strict):
    text: str
    kind: PromptKind


class Hit(BaseModel):
    url: str
    title: str = ""
    snippet: str = ""
    position: int = 0


class SearchResult(BaseModel):
    hits: list[Hit] = []
    questions: list[str] = []  # Google's "People also ask"
    related: list[str] = []
    source: str = ""  # "google", "firecrawl" (not Google's order) or "simulated"


class Answer(BaseModel):
    engine: str
    text: str
    urls: list[str] = []


class ScrapedPage(BaseModel):
    url: str
    html: str = ""
    images: list[str] = []
    videos: list[str] = []
    attributes: ProductAttributes | None = None


class FaqItem(BaseModel):
    question: str
    answer: str = ""


class ProductAttributes(BaseModel):
    """What Firecrawl is asked to read from a competitor's page. Reference only, never copied."""

    product_name: str = ""
    brand: str = ""
    price: str = ""
    ingredient_forms: list[str] = []
    dosage_per_serving: str = ""
    dosage_transparent: bool | None = None
    benefit_claims: list[str] = []
    key_phrases: list[str] = []
    third_party_seals: list[str] = []
    faqs: list[FaqItem] = []
    objections_answered: list[str] = []


class QuestionBlock(BaseModel):
    question: str
    answer: str
    words: int


class PageFacts(BaseModel):
    """What the audit can count on a page. Read from the HTML by code, not by a model."""

    title: str = ""
    description: str = ""
    h1: list[str] = []
    h2: list[str] = []
    h3: list[str] = []
    schema_types: list[str] = []
    schema_name: str = ""
    schema_brand: str = ""
    internal_links: int = 0
    images: int = 0
    images_with_alt: int = 0
    image_urls: list[str] = []
    videos: list[str] = []
    tables: list[str] = []  # the text of each table's first row
    citations: list[str] = []
    reviewer: bool = False
    questions: list[QuestionBlock] = []
    text: str = ""


class OffPage(BaseModel):
    """How often other sites and AI answers name a brand, from the searches in this run."""

    forum: int = 0
    video: int = 0
    review: int = 0
    with_category: int = 0
    ai_share: float = 0.0  # part of the AI answers that name or cite the brand


class Gap(Strict):
    check: str
    pillar: Pillar
    label: str
    ours: float  # 0 to 1
    leader: float | None
    behind: float  # overall points by which the leader is ahead on this check
    lift: float  # overall points we gain if the check is fully met
    priority: Priority
    fix: str
    channel: str
    needs_person: bool = False


class Scores(Strict):
    seo: float
    aeo: float
    geo: float
    overall: float


class Evidence(Strict):
    id: str
    quote: str
    title: str
    source: str
    year: int | None = None
    url: str = Field(pattern=r"^https://")


class Content(BaseModel):
    """What the writer returns. Links, the facts table and legal text are added by code."""

    title: str = Field(min_length=3, max_length=200)
    meta_description: str = Field(default="", max_length=400)
    body_markdown: str = Field(min_length=40)


class Share(Strict):
    name: str
    percent: int = Field(ge=0, le=100)


class Strategy(BaseModel):
    """The strategist's brief. The expected results are worked out by code, not by the model."""

    goal: str
    budget_allocation: list[Share] = []
    target_audience_or_hints: list[str] = Field(min_length=1, max_length=8)
    key_differentiator: str
    expected_kpis: list[str] = []


class Competitor(BaseModel):
    """One entry in a competitor snapshot."""

    name: str
    url: str
    title: str = ""
    text: str = ""
    price: str = ""
    source: str = ""  # where it was seen, such as "google", "firecrawl" or "simulated"
    details: dict[str, object] = {}


class Verdict(BaseModel):
    """What the judge returns."""

    seo_aeo_geo_score: float = Field(ge=0, le=10)
    conversion_score: float = Field(ge=0, le=10)
    channel_authenticity_score: float = Field(ge=0, le=10)
    compliance_flags: list[str] = []
    critique: str = ""


ScrapedPage.model_rebuild()
