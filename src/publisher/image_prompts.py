"""The brand's instructions for an image model. Prompts only: no image is made here.

Colors, shapes and the kind of lettering come from the website. Light, framing and what to leave
out are this project's own rules, because a website doesn't state them.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from src.catalog.models import Product

STRUCTURE = (
    "{style_prefix}, featuring {subject}. {brand_motif_integration}. "
    "{lighting_and_camera}. {composition_and_framing}. {color_directives}."
)
_PLACES = {
    "subject", "style_prefix", "subject_guidelines", "brand_motif_integration",
    "color_directives", "lighting_and_camera", "composition_and_framing",
}  # fmt: skip


class TextOverlayRules(BaseModel):
    allow_in_image_text: bool
    font_style_description: str
    contrast_rule: str
    logo_placement_note: str = ""


class AspectRatios(BaseModel):
    hero_web: str = "16:9"
    social_feed: str = "4:5"
    social_story: str = "9:16"
    print_flyer: str = "8.5:11"


class ImageTemplate(BaseModel):
    prompt_structure: str
    style_prefix: str
    subject_guidelines: str = ""
    brand_motif_integration: str = ""
    color_directives: str
    lighting_and_camera: str
    composition_and_framing: str
    text_overlay_rules: TextOverlayRules
    aspect_ratios: AspectRatios
    negative_prompt: list[str] = Field(min_length=1)

    @field_validator("prompt_structure")
    @classmethod
    def _known_places(cls, value: str) -> str:
        if unknown := set(re.findall(r"\{([^{}]*)\}", value)) - _PLACES:
            raise ValueError(f"unknown placeholder: {', '.join(sorted(unknown))}")
        return value


def template(
    primary: str | None,
    secondary: str | None,
    background: str | None,
    *,
    white_on_primary: bool,
    rounded: bool,
    lettering: str,
) -> ImageTemplate:
    colors = [
        f"{role} {color}"
        for role, color in (
            ("one main accent, such as clothing or a cushion, in", primary),
            ("a smaller second accent in", secondary),
            ("walls and large surfaces close to", background),
        )
        if color
    ]
    return ImageTemplate(
        prompt_structure=STRUCTURE,
        style_prefix="Bright, natural editorial lifestyle photography",
        subject_guidelines=(
            "Show adults of different ages, ethnic backgrounds and abilities, relaxed and engaged "
            "in an everyday activity, in plain modern clothes."
        ),
        brand_motif_integration=(
            "Echo the site's rounded corners in furniture and props. Add no graphic shapes."
            if rounded
            else "Add no graphic shapes or patterns, because the site shows no recurring one."
        ),
        color_directives=(
            f"Use {'; '.join(colors)}. Keep skin tones natural."
            if colors
            else "Use soft neutral colors, because no brand colors were found."
        ),
        lighting_and_camera=(
            "Soft daylight from one side, neutral to slightly warm, moderate contrast, 50 mm lens "
            "look, shallow depth of field."
        ),
        composition_and_framing=(
            "Place the subject on the right third. Keep the left third plain for a headline, and "
            "the background uncluttered."
        ),
        text_overlay_rules=TextOverlayRules(
            allow_in_image_text=False,
            font_style_description=f"For text added later in layout: {lettering}",
            contrast_rule=(
                f"White text on {primary}, at least 4.5:1"
                if primary and white_on_primary
                else "Near-black text on a plain light area, at least 4.5:1"
            ),
            logo_placement_note="Never draw the logo. Add the original file in layout.",
        ),
        aspect_ratios=AspectRatios(),
        negative_prompt=[
            "text, letters, numbers or watermarks",
            "logos or brand marks",
            "product packaging, labels, pills or medicine bottles",
            "anyone taking medicine",
            "before-and-after comparisons",
            "any suggestion of a cure or medical result",
            "doctors, white coats or hospital scenes",
            "distorted hands or faces",
        ],
    )


_SETTINGS = {
    "Dental & Denture Care": "in a bright, tidy bathroom",
    "Skin & Sun Care": "relaxing on a shaded porch",
    "Foot Care": "putting on walking shoes by the front door",
    "Supports & Braces": "putting on walking shoes by the front door",
    "Nutritional Supplements": "preparing breakfast in a sunny kitchen",
    "Vitamins & Minerals": "preparing breakfast in a sunny kitchen",
    "Sleep Aids": "reading in a calm bedroom in the evening",
    "Motion Sickness": "packing a travel bag",
}


def compile_image_prompt(
    brand_guidelines: str | dict[str, Any],
    subject: str,
    channel: str = "social_feed",
    overlay_text: str | None = None,
    include_negative: bool = True,
) -> dict[str, Any]:
    """Turn a brand profile into the prompt, shape and negative prompt for an image model.

    ``channel`` is a key of ``aspect_ratios``. ``overlay_text`` is used only if the brand allows
    text in images. An empty ``subject`` uses the brand's subject guidelines.
    """
    data = json.loads(brand_guidelines) if isinstance(brand_guidelines, str) else brand_guidelines
    if not data.get("image_generation_template"):
        raise ValueError("Missing 'image_generation_template' section in brand guidelines.")
    look = ImageTemplate.model_validate(data["image_generation_template"])
    words = {k: v.strip() for k, v in look.model_dump(include=_PLACES).items()}
    words["subject"] = subject.strip() or words["subject_guidelines"]
    # Not str.format: a profile is a file anyone can edit, and format can reach into objects.
    prompt = re.sub(r"\{(\w+)\}", lambda m: words[m[1]], look.prompt_structure)

    rules = look.text_overlay_rules
    if overlay_text and rules.allow_in_image_text:
        prompt += (
            f' Include legible on-image text reading "{overlay_text}". '
            f"{rules.font_style_description}. {rules.contrast_rule}."
        )
    elif overlay_text:
        prompt += " Do not render any text on the image."
    if rules.logo_placement_note:
        prompt += f" {rules.logo_placement_note}"

    result = {
        "prompt": " ".join(prompt.replace("..", ".").split()),
        "aspect_ratio": look.aspect_ratios.model_dump().get(channel, "1:1"),
    }
    if include_negative:
        result["negative_prompt"] = ", ".join(look.negative_prompt)
    return result


def for_product(look: ImageTemplate, product: Product) -> dict[str, dict[str, Any]]:
    """A lifestyle scene for the item's category. The product itself comes from its own photo."""
    subject = "a parent and child reading together" if product.for_children else "an older adult"
    default = "in a comfortable living room"
    setting = default if product.for_children else _SETTINGS.get(product.category, default)
    guidelines = {"image_generation_template": look.model_dump()}
    return {
        channel: compile_image_prompt(guidelines, f"{subject} {setting}", channel)
        for channel in AspectRatios.model_fields
    }
