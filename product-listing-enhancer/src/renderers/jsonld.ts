import type { EnhancedProductPage } from "../schemas/enhanced-page.ts";

/** Schema.org data. It repeats the page and adds nothing, so a search engine sees what a shopper sees. */
export function jsonLd(p: EnhancedProductPage): Record<string, unknown> {
  const supplement = p.kind === "supplement";
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": supplement ? ["Product", "DietarySupplement"] : "Product", "@id": "#product",
        name: p.title, sku: p.sku, description: p.hero.subheadline || p.title, category: p.category,
        ...(p.brand && { brand: { "@type": "Brand", name: p.brand } }),
        ...(/^\d{8}$|^\d{12,14}$/.test(p.gtin) && { gtin: p.gtin }),
        image: p.images.map((i) => i.file),
        ...(supplement && p.facts.rows.length && { activeIngredient: p.facts.rows.map((r) => `${r.name} ${r.amount}`).join(", ") }),
        ...(supplement && p.warnings.length && { safetyConsideration: p.warnings.join(" ") }),
        // No availability or rating: the page doesn't sell, and the ratings belong to another store.
        offers: { "@type": "Offer", price: (p.price.cents / 100).toFixed(2), priceCurrency: "USD" },
        additionalProperty: [
          ["Size", p.size], ["Serving size", p.facts.servingSize], ["Servings per container", p.facts.servingsPerContainer], ["Warnings", p.warnings.join(" ")],
        ].filter(([, v]) => v).map(([name, value]) => ({ "@type": "PropertyValue", name, value })),
      },
      ...(p.facts.servingSize ? [{ "@type": "NutritionInformation", "@id": "#nutrition", servingSize: p.facts.servingSize }] : []),
      { "@type": "FAQPage", "@id": "#faq", mainEntity: p.faq.map((f) => ({ "@type": "Question", name: f.question, acceptedAnswer: { "@type": "Answer", text: f.answer } })) },
    ],
  };
}
