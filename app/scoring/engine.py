import re
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from app.models.product import Product
from app.models.score import ProductScore, ScoreDimension, ScoreIssue
from app.scoring.grade import apply_hard_fail_caps, grade_for_score
from app.scoring.rules_loader import RuleRegistry, default_rule_paths
from app.utils.text import clean_text, word_count

PredicateResult = Tuple[bool, Dict[str, Any]]
RulePredicate = Callable[[Product], PredicateResult]


BUCKET_WEIGHTS: Dict[ScoreDimension, int] = {
    "integrity_compliance": 30,
    "attribute_completeness": 25,
    "decision_support_content": 20,
    "visual_quality": 15,
    "discoverability_readiness": 10,
}


class ScoreEngine:
    def __init__(self, registry: Optional[RuleRegistry] = None) -> None:
        self.registry = registry or RuleRegistry(default_rule_paths())
        self.rules = self.registry.load()
        self.predicates: Dict[str, RulePredicate] = {
            "missing_title": self._missing_title,
            "title_too_short": self._title_too_short,
            "missing_vendor": self._missing_vendor,
            "missing_description": self._missing_description,
            "description_too_short": self._description_too_short,
            "missing_price_on_all_variants": self._missing_price_on_all_variants,
            "missing_sku_on_all_variants": self._missing_sku_on_all_variants,
            "missing_category": self._missing_category,
            "no_tags": self._no_tags,
            "no_structured_data": self._no_structured_data,
            "no_available_inventory_info": self._no_available_inventory_info,
            "duplicate_variant_sku": self._duplicate_variant_sku,
            "no_variants": self._no_variants,
            "missing_seo_title": self._missing_seo_title,
            "missing_seo_description": self._missing_seo_description,
            "seo_title_too_long": self._seo_title_too_long,
            "seo_description_too_long": self._seo_description_too_long,
            "no_images": self._no_images,
            "only_one_image": self._only_one_image,
            "primary_image_alt_text_missing": self._primary_image_alt_text_missing,
            "generic_image_alt_text": self._generic_image_alt_text,
            "duplicate_image_urls": self._duplicate_image_urls,
            "primary_image_likely_thumbnail": self._primary_image_likely_thumbnail,
            "title_all_caps": self._title_all_caps,
            "title_too_long": self._title_too_long,
            "description_no_specs": self._description_no_specs,
            "few_tags": self._few_tags,
            "seo_title_same_as_title": self._seo_title_same_as_title,
            "seo_description_too_short": self._seo_description_too_short,
            "all_images_missing_alt_text": self._all_images_missing_alt_text,
            "structured_data_missing_offer": self._structured_data_missing_offer,
            "structured_data_missing_brand": self._structured_data_missing_brand,
            "structured_data_missing_image": self._structured_data_missing_image,
            "structured_data_missing_availability": self._structured_data_missing_availability,
            "structured_data_missing_price": self._structured_data_missing_price,
            "structured_data_missing_gtin": self._structured_data_missing_gtin,
            "feed_missing_global_identifier": self._feed_missing_global_identifier,
            "feed_missing_price_currency": self._feed_missing_price_currency,
            "feed_missing_availability_status": self._feed_missing_availability_status,
            "feed_title_missing_product_type": self._feed_title_missing_product_type,
            "missing_shipping_signal": self._missing_shipping_signal,
            "missing_returns_signal": self._missing_returns_signal,
            "missing_review_signal": self._missing_review_signal,
            "missing_faq_signal": self._missing_faq_signal,
            "apparel_missing_size_info": self._apparel_missing_size_info,
            "apparel_missing_material_info": self._apparel_missing_material_info,
            "apparel_missing_care_info": self._apparel_missing_care_info,
            "electronics_missing_model_or_specs": self._electronics_missing_model_or_specs,
            "electronics_missing_compatibility": self._electronics_missing_compatibility,
            "electronics_missing_warranty": self._electronics_missing_warranty,
            "beauty_missing_ingredients": self._beauty_missing_ingredients,
            "beauty_missing_usage": self._beauty_missing_usage,
            "home_missing_dimensions": self._home_missing_dimensions,
            "home_missing_material_or_finish": self._home_missing_material_or_finish,
            "geo_first_sentence_low_clarity": self._geo_first_sentence_low_clarity,
            "geo_missing_problem_answer": self._geo_missing_problem_answer,
            "geo_missing_usage_case": self._geo_missing_usage_case,
            "geo_missing_specs_or_fitment": self._geo_missing_specs_or_fitment,
            "geo_marketing_fluff_heavy": self._geo_marketing_fluff_heavy,
            "geo_no_video_detected": self._geo_no_video_detected,
            "geo_low_res_images": self._geo_low_res_images,
            "agent_constraints_incomplete": self._agent_constraints_incomplete,
            "agent_missing_verifiable_evidence": self._agent_missing_verifiable_evidence,
            "agent_operational_readiness_weak": self._agent_operational_readiness_weak,
            "agent_checkout_friction_risk": self._agent_checkout_friction_risk,
            "agent_machine_access_missing": self._agent_machine_access_missing,
            "agent_price_transparency_weak": self._agent_price_transparency_weak,
        }

    def score_product(self, product: Product) -> ProductScore:
        issues: List[ScoreIssue] = []
        hard_fail_flags: List[str] = []

        for rule in self.rules:
            rule_id = rule["id"]
            predicate = self.predicates.get(rule_id)
            if predicate is None:
                continue

            failed, evidence = predicate(product)
            if not failed:
                continue

            hard_fail_cap = rule.get("hard_fail_cap")
            if hard_fail_cap is not None:
                hard_fail_flags.append(rule_id)

            issues.append(
                ScoreIssue(
                    rule_id=rule_id,
                    dimension=rule["dimension"],
                    severity=rule["severity"],
                    title=rule["title"],
                    description=rule["description"],
                    deduction=int(rule["deduction"]),
                    evidence=evidence,
                    recommendation=rule["recommendation"],
                    hard_fail_cap=hard_fail_cap,
                )
            )

        deduction_total = sum(issue.deduction for issue in issues)
        raw_score = max(0, 100 - deduction_total)
        score = max(
            0,
            apply_hard_fail_caps(raw_score, (issue.hard_fail_cap for issue in issues)),
        )

        return ProductScore(
            product_id=product.id,
            score=score,
            raw_score=raw_score,
            grade=grade_for_score(score),
            deduction_total=deduction_total,
            bucket_scores=self._bucket_scores(issues),
            issues=issues,
            hard_fail_flags=hard_fail_flags,
        )

    def _bucket_scores(self, issues: List[ScoreIssue]) -> Dict[ScoreDimension, int]:
        scores = dict(BUCKET_WEIGHTS)
        for issue in issues:
            scores[issue.dimension] = max(0, scores[issue.dimension] - issue.deduction)
        return scores

    def _missing_title(self, product: Product) -> PredicateResult:
        title = clean_text(product.title)
        return not title, {"title": product.title}

    def _title_too_short(self, product: Product) -> PredicateResult:
        title = clean_text(product.title)
        return bool(title) and len(title) < 12, {"title": title, "length": len(title), "minimum_length": 12}

    def _missing_vendor(self, product: Product) -> PredicateResult:
        return not clean_text(product.vendor), {"vendor": product.vendor}

    def _missing_description(self, product: Product) -> PredicateResult:
        return not clean_text(product.description), {"description": product.description}

    def _description_too_short(self, product: Product) -> PredicateResult:
        count = word_count(product.description)
        return 0 < count < 30, {"description_word_count": count, "minimum_word_count": 30}

    def _missing_price_on_all_variants(self, product: Product) -> PredicateResult:
        if not product.variants:
            return False, {"variant_count": 0}
        missing_count = sum(1 for variant in product.variants if variant.price is None)
        return missing_count == len(product.variants), {
            "variant_count": len(product.variants),
            "variants_missing_price": missing_count,
        }

    def _missing_sku_on_all_variants(self, product: Product) -> PredicateResult:
        if not product.variants:
            return False, {"variant_count": 0}
        missing_count = sum(1 for variant in product.variants if not clean_text(variant.sku))
        return missing_count == len(product.variants), {
            "variant_count": len(product.variants),
            "variants_missing_sku": missing_count,
        }

    def _missing_category(self, product: Product) -> PredicateResult:
        return not clean_text(product.category), {"category": product.category}

    def _no_tags(self, product: Product) -> PredicateResult:
        return len(product.tags) == 0, {"tags": product.tags}

    def _no_structured_data(self, product: Product) -> PredicateResult:
        return not product.structured_data, {"structured_data": product.structured_data}

    def _no_available_inventory_info(self, product: Product) -> PredicateResult:
        if not product.variants:
            return False, {"variant_count": 0}
        missing_count = sum(1 for variant in product.variants if variant.inventory_quantity is None)
        return missing_count == len(product.variants), {
            "variant_count": len(product.variants),
            "variants_missing_inventory_quantity": missing_count,
        }

    def _duplicate_variant_sku(self, product: Product) -> PredicateResult:
        skus = [clean_text(variant.sku) for variant in product.variants if clean_text(variant.sku)]
        counts = Counter(skus)
        duplicates = sorted(sku for sku, count in counts.items() if count > 1)
        return bool(duplicates), {"duplicate_skus": duplicates}

    def _no_variants(self, product: Product) -> PredicateResult:
        return len(product.variants) == 0, {"variant_count": 0}

    def _missing_seo_title(self, product: Product) -> PredicateResult:
        return not clean_text(product.seo_title), {"seo_title": product.seo_title}

    def _missing_seo_description(self, product: Product) -> PredicateResult:
        return not clean_text(product.seo_description), {"seo_description": product.seo_description}

    def _seo_title_too_long(self, product: Product) -> PredicateResult:
        title = clean_text(product.seo_title)
        return len(title) > 70, {"seo_title": title, "length": len(title), "maximum_length": 70}

    def _seo_description_too_long(self, product: Product) -> PredicateResult:
        description = clean_text(product.seo_description)
        return len(description) > 160, {
            "seo_description": description,
            "length": len(description),
            "maximum_length": 160,
        }

    def _no_images(self, product: Product) -> PredicateResult:
        count = self._image_count(product)
        return count == 0, {"image_count": count}

    def _only_one_image(self, product: Product) -> PredicateResult:
        count = self._image_count(product)
        return count == 1, {"image_count": count, "recommended_minimum": 2}

    def _primary_image_alt_text_missing(self, product: Product) -> PredicateResult:
        if not product.images:
            return False, {"image_count": 0}
        primary_image = product.images[0]
        return not clean_text(primary_image.alt_text), {
            "primary_image_url": primary_image.url,
            "primary_image_alt_text": primary_image.alt_text,
        }

    def _generic_image_alt_text(self, product: Product) -> PredicateResult:
        generic_values = {
            "image",
            "product image",
            "product photo",
            "photo",
            "main image",
            "thumbnail",
            "default",
        }
        generic = []
        for image in product.images:
            alt = clean_text(image.alt_text).lower()
            if alt and (alt in generic_values or len(alt) < 8):
                generic.append(alt)
        return bool(generic), {
            "generic_alt_text_examples": sorted(set(generic))[:5],
            "image_count": len(product.images),
        }

    def _duplicate_image_urls(self, product: Product) -> PredicateResult:
        urls = [self._canonical_image_url(image.url) for image in product.images if clean_text(image.url)]
        counts = Counter(urls)
        duplicates = sorted(url for url, count in counts.items() if count > 1)
        return bool(duplicates), {"duplicate_image_urls": duplicates[:5]}

    def _primary_image_likely_thumbnail(self, product: Product) -> PredicateResult:
        if not product.images:
            return False, {}
        image = product.images[0]
        width = image.width or self._dimension_from_url(image.url, {"w", "width"})
        height = image.height or self._dimension_from_url(image.url, {"h", "height"})
        if width is None and height is None:
            return False, {"reason": "dimensions_unknown"}
        too_small = (width is not None and width < 600) or (height is not None and height < 600)
        return too_small, {
            "primary_image_url": image.url,
            "width": width,
            "height": height,
            "minimum_recommended": 600,
        }

    def _title_all_caps(self, product: Product) -> PredicateResult:
        title = clean_text(product.title)
        if not title or len(title) < 5:
            return False, {}
        letters = [c for c in title if c.isalpha()]
        if not letters:
            return False, {}
        caps_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
        return caps_ratio > 0.85, {"title": title, "caps_ratio": round(caps_ratio, 2)}

    def _title_too_long(self, product: Product) -> PredicateResult:
        title = clean_text(product.title)
        return len(title) > 100, {"title": title, "length": len(title), "maximum_length": 100}

    def _description_no_specs(self, product: Product) -> PredicateResult:
        desc = clean_text(product.description)
        wc = word_count(product.description)
        # Only flag if description exists and is long enough to reasonably have specs
        if not desc or wc < 20:
            return False, {}
        has_numbers = bool(re.search(r'\d', desc))
        has_units = bool(re.search(
            r'\b(cm|mm|inch(es)?|ft|feet|oz|kg|g\b|lbs?|ml|liter|litre|watt|volt|amp|gb|tb|mb|%|pack|piece|count|set)\b',
            desc, re.IGNORECASE
        ))
        return not (has_numbers or has_units), {"word_count": wc}

    def _few_tags(self, product: Product) -> PredicateResult:
        count = len(product.tags)
        return 0 < count < 3, {"tag_count": count, "minimum_recommended": 3}

    def _seo_title_same_as_title(self, product: Product) -> PredicateResult:
        seo = clean_text(product.seo_title)
        title = clean_text(product.title)
        if not seo or not title:
            return False, {}
        return seo.lower() == title.lower(), {"seo_title": seo, "title": title}

    def _seo_description_too_short(self, product: Product) -> PredicateResult:
        desc = clean_text(product.seo_description)
        return bool(desc) and len(desc) < 50, {"seo_description": desc, "length": len(desc), "minimum_length": 50}

    def _all_images_missing_alt_text(self, product: Product) -> PredicateResult:
        if len(product.images) <= 1:
            return False, {}  # single image covered by primary_image_alt_text_missing
        missing = sum(1 for img in product.images if not clean_text(img.alt_text))
        return missing == len(product.images), {
            "image_count": len(product.images),
            "missing_alt_text": missing,
        }

    def _structured_data_missing_offer(self, product: Product) -> PredicateResult:
        nodes = self._structured_product_nodes(product)
        if not nodes:
            return False, {}
        offers = self._structured_offers(product)
        return not offers, {"product_schema_nodes": len(nodes)}

    def _structured_data_missing_brand(self, product: Product) -> PredicateResult:
        nodes = self._structured_product_nodes(product)
        if not nodes:
            return False, {}
        has_brand = any(self._node_has_any(node, {"brand", "manufacturer"}) for node in nodes)
        return not has_brand, {"product_schema_nodes": len(nodes)}

    def _structured_data_missing_image(self, product: Product) -> PredicateResult:
        nodes = self._structured_product_nodes(product)
        if not nodes:
            return False, {}
        has_image = any(self._node_has_any(node, {"image", "thumbnail", "thumbnailUrl"}) for node in nodes)
        return not has_image, {"product_schema_nodes": len(nodes)}

    def _structured_data_missing_availability(self, product: Product) -> PredicateResult:
        offers = self._structured_offers(product)
        if not offers:
            return False, {}
        has_availability = any(self._node_has_any(offer, {"availability", "availabilityStarts", "availabilityEnds"}) for offer in offers)
        return not has_availability, {"offer_count": len(offers)}

    def _structured_data_missing_price(self, product: Product) -> PredicateResult:
        offers = self._structured_offers(product)
        if not offers:
            return False, {}
        has_price = any(self._node_has_any(offer, {"price", "lowPrice", "highPrice"}) for offer in offers)
        return not has_price, {"offer_count": len(offers)}

    def _structured_data_missing_gtin(self, product: Product) -> PredicateResult:
        nodes = self._structured_product_nodes(product)
        if not nodes:
            return False, {}
        identifier_keys = {"gtin", "gtin8", "gtin12", "gtin13", "gtin14", "barcode", "mpn", "sku", "productID", "productId"}
        has_identifier = any(self._node_has_any(node, identifier_keys) for node in nodes)
        return not has_identifier, {"product_schema_nodes": len(nodes)}

    def _feed_missing_global_identifier(self, product: Product) -> PredicateResult:
        return not self._has_identifier(product), {
            "product_gtin": product.gtin,
            "product_mpn": product.mpn,
            "variant_count": len(product.variants),
        }

    def _feed_missing_price_currency(self, product: Product) -> PredicateResult:
        has_price = any(variant.price is not None for variant in product.variants)
        if not has_price:
            return False, {}
        return not self._has_currency(product), {"currency": product.currency}

    def _feed_missing_availability_status(self, product: Product) -> PredicateResult:
        has_sellable_surface = bool(product.variants or product.availability or product.status or self._structured_offers(product))
        if not has_sellable_surface:
            return False, {}
        return not self._has_availability(product), {
            "availability": product.availability,
            "status": product.status,
            "variant_count": len(product.variants),
        }

    def _feed_title_missing_product_type(self, product: Product) -> PredicateResult:
        title = clean_text(product.title).lower()
        type_text = " ".join(
            clean_text(value)
            for value in (product.product_type, product.category)
            if clean_text(value)
        )
        if not title or not type_text:
            return False, {}

        stop_words = {
            "and", "for", "with", "the", "product", "products", "collection", "shop",
            "men", "mens", "women", "womens", "unisex", "new", "sale",
        }
        type_tokens = set()
        for token in re.findall(r"[a-z0-9]+", type_text.lower()):
            if len(token) <= 2 or token in stop_words:
                continue
            type_tokens.add(token)
            if token.endswith("s") and len(token) > 4:
                type_tokens.add(token[:-1])
        title_tokens = set(re.findall(r"[a-z0-9]+", title))
        title_tokens.update(token[:-1] for token in list(title_tokens) if token.endswith("s") and len(token) > 4)
        overlap = type_tokens & title_tokens
        return not overlap, {
            "title": product.title,
            "product_type": product.product_type,
            "category": product.category,
            "expected_terms": sorted(type_tokens)[:8],
        }

    def _missing_shipping_signal(self, product: Product) -> PredicateResult:
        if clean_text(product.shipping_policy_text):
            return False, {}
        text = self._product_text(product)
        has_signal = self._has_any(text, {"shipping", "ships", "ship", "delivery", "delivers", "freight", "pickup"})
        return not has_signal, {}

    def _missing_returns_signal(self, product: Product) -> PredicateResult:
        if clean_text(product.returns_policy_text):
            return False, {}
        text = self._product_text(product)
        has_signal = self._has_any(text, {"return", "returns", "exchange", "exchanges", "refund", "refunds"})
        return not has_signal, {}

    def _missing_review_signal(self, product: Product) -> PredicateResult:
        if product.average_rating is not None or product.review_count is not None:
            return False, {}
        if self._structured_has_any_key(product, {"aggregateRating", "review", "reviewCount", "ratingValue"}):
            return False, {}
        text = self._product_text(product)
        has_signal = self._has_any(text, {"review", "reviews", "rating", "ratings", "stars", "testimonial"})
        return not has_signal, {}

    def _missing_faq_signal(self, product: Product) -> PredicateResult:
        if product.faq_available:
            return False, {}
        text = self._product_text(product)
        has_signal = self._has_any(text, {"faq", "faqs", "q&a", "questions", "help center", "size guide", "size chart", "product help"})
        return not has_signal, {}

    def _apparel_missing_size_info(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "apparel"):
            return False, {}
        if product.size_guide_available:
            return False, {}
        option_text = " ".join(value for variant in product.variants for value in variant.option_values).lower()
        text = f"{self._product_text(product)} {option_text}"
        has_size = bool(re.search(r"\b(xs|s|m|l|xl|xxl|xxxl|[0-9]{1,2}(?:\.[0-9])?)\b", option_text)) or self._has_any(
            text, {"size", "sizes", "sizing", "fit", "fits", "measurement", "measurements", "waist", "inseam"}
        )
        return not has_size, {"category": product.category, "product_type": product.product_type}

    def _apparel_missing_material_info(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "apparel"):
            return False, {}
        if clean_text(product.material):
            return False, {}
        text = self._product_text(product)
        has_material = self._has_any(
            text,
            {"cotton", "polyester", "wool", "linen", "silk", "leather", "denim", "nylon", "spandex", "fabric", "material", "upper", "sole"},
        )
        return not has_material, {"category": product.category, "product_type": product.product_type}

    def _apparel_missing_care_info(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "apparel"):
            return False, {}
        if clean_text(product.care_instructions):
            return False, {}
        text = self._product_text(product)
        has_care = self._has_any(text, {"care", "wash", "washing", "machine wash", "dry clean", "tumble dry", "cleaning"})
        return not has_care, {"category": product.category, "product_type": product.product_type}

    def _electronics_missing_model_or_specs(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "electronics"):
            return False, {}
        if clean_text(product.model_number):
            return False, {}
        text = self._product_text(product)
        has_specs = bool(re.search(r"\b(\d+\s?(mm|cm|inch|inches|mah|wh|watt|watts|v|hz|gb|tb|mb|mp|hours?|hrs?|bluetooth\s?\d(?:\.\d)?|usb-[a-z]))\b", text))
        has_specs = has_specs or self._has_any(text, {"model", "spec", "specs", "driver", "battery", "runtime", "resolution", "connectivity"})
        return not has_specs, {"category": product.category, "product_type": product.product_type}

    def _electronics_missing_compatibility(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "electronics"):
            return False, {}
        if clean_text(product.compatibility_text):
            return False, {}
        text = self._product_text(product)
        has_compatibility = self._has_any(
            text,
            {"compatible", "compatibility", "works with", "supports", "ios", "android", "windows", "mac", "bluetooth", "usb", "lightning"},
        )
        return not has_compatibility, {"category": product.category, "product_type": product.product_type}

    def _electronics_missing_warranty(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "electronics"):
            return False, {}
        if clean_text(product.warranty_text):
            return False, {}
        text = self._product_text(product)
        has_warranty = self._has_any(text, {"warranty", "guarantee", "support coverage", "replacement"})
        return not has_warranty, {"category": product.category, "product_type": product.product_type}

    def _beauty_missing_ingredients(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "beauty"):
            return False, {}
        if clean_text(product.ingredients):
            return False, {}
        text = self._product_text(product)
        has_ingredients = self._has_any(text, {"ingredient", "ingredients", "active ingredient", "inci", "contains"})
        return not has_ingredients, {"category": product.category, "product_type": product.product_type}

    def _beauty_missing_usage(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "beauty"):
            return False, {}
        if clean_text(product.usage_instructions):
            return False, {}
        text = self._product_text(product)
        has_usage = self._has_any(text, {"how to use", "directions", "apply", "application", "use daily", "rinse", "massage"})
        return not has_usage, {"category": product.category, "product_type": product.product_type}

    def _home_missing_dimensions(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "home"):
            return False, {}
        if clean_text(product.dimensions):
            return False, {}
        text = self._product_text(product)
        has_dimensions = bool(re.search(r"\b\d+(?:\.\d+)?\s?(x|by)\s?\d+(?:\.\d+)?\b", text))
        has_dimensions = has_dimensions or bool(re.search(r"\b\d+(?:\.\d+)?\s?(cm|mm|inch|inches|ft|feet|oz|ml|liter|litre|lb|lbs|kg|g)\b", text))
        has_dimensions = has_dimensions or self._has_any(text, {"dimension", "dimensions", "measurements", "height", "width", "depth", "capacity", "weight"})
        return not has_dimensions, {"category": product.category, "product_type": product.product_type}

    def _home_missing_material_or_finish(self, product: Product) -> PredicateResult:
        if not self._is_category(product, "home"):
            return False, {}
        if clean_text(product.material):
            return False, {}
        text = self._product_text(product)
        has_material = self._has_any(
            text,
            {"wood", "bamboo", "steel", "stainless", "ceramic", "glass", "cotton", "linen", "wool", "plastic", "metal", "finish", "fabric", "material"},
        )
        return not has_material, {"category": product.category, "product_type": product.product_type}

    def _geo_first_sentence_low_clarity(self, product: Product) -> PredicateResult:
        clarity = clean_text(product.first_sentence_clarity).lower()
        if not clarity:
            return False, {}
        return clarity == "low", {"first_sentence_clarity": product.first_sentence_clarity}

    def _geo_missing_problem_answer(self, product: Product) -> PredicateResult:
        if product.answers_problem is None:
            return False, {}
        return product.answers_problem is False, {"answers_problem": product.answers_problem}

    def _geo_missing_usage_case(self, product: Product) -> PredicateResult:
        if product.answers_usage_case is None:
            return False, {}
        return product.answers_usage_case is False, {"answers_usage_case": product.answers_usage_case}

    def _geo_missing_specs_or_fitment(self, product: Product) -> PredicateResult:
        if product.has_technical_specs_table is not False and product.answers_compatibility is not False:
            return False, {}
        relevant = (
            self._is_category(product, "electronics")
            or self._is_category(product, "home")
            or self._is_category(product, "apparel")
            or self._is_category(product, "beauty")
        )
        if not relevant:
            return False, {}
        return True, {
            "has_technical_specs_table": product.has_technical_specs_table,
            "answers_compatibility": product.answers_compatibility,
            "category": product.category,
        }

    def _geo_marketing_fluff_heavy(self, product: Product) -> PredicateResult:
        if product.is_marketing_fluff_heavy is None:
            return False, {}
        return product.is_marketing_fluff_heavy is True, {
            "is_marketing_fluff_heavy": product.is_marketing_fluff_heavy,
        }

    def _geo_no_video_detected(self, product: Product) -> PredicateResult:
        if product.has_video is None:
            return False, {}
        return product.has_video is False, {"has_video": product.has_video}

    def _geo_low_res_images(self, product: Product) -> PredicateResult:
        min_width, min_height = self._min_image_dimensions(product)
        if min_width is None and min_height is None:
            return False, {"reason": "dimensions_unknown"}
        below_target = (
            (min_width is not None and min_width < 800)
            or (min_height is not None and min_height < 800)
        )
        return below_target, {
            "min_image_res": product.min_image_res,
            "min_width": min_width,
            "min_height": min_height,
            "minimum_recommended": 800,
        }

    def _agent_constraints_incomplete(self, product: Product) -> PredicateResult:
        coverage = clean_text(product.agent_constraint_coverage).lower()
        if product.agent_hard_constraints_covered is False or coverage == "low":
            return True, {
                "agent_constraint_coverage": product.agent_constraint_coverage,
                "agent_hard_constraints_covered": product.agent_hard_constraints_covered,
            }
        if product.agent_hard_constraints_covered is True or coverage in {"high", "med"}:
            return False, {}

        missing = self._missing_agent_constraints(product)
        return len(missing) >= 2, {"missing_constraints": missing}

    def _agent_missing_verifiable_evidence(self, product: Product) -> PredicateResult:
        has_reviews = product.average_rating is not None or product.review_count is not None
        has_structured_reviews = self._structured_has_any_key(product, {"aggregateRating", "review", "reviewCount", "ratingValue"})
        has_certifications = bool(product.certifications)
        has_evidence_text = any(
            clean_text(value)
            for value in (product.compliance_text, product.third_party_evidence_text, product.warranty_text)
        )
        return not (has_reviews or has_structured_reviews or has_certifications or has_evidence_text), {
            "review_count": product.review_count,
            "certifications": product.certifications,
        }

    def _agent_operational_readiness_weak(self, product: Product) -> PredicateResult:
        if product.has_real_time_inventory_signal is False:
            return True, {"has_real_time_inventory_signal": product.has_real_time_inventory_signal}
        if product.has_real_time_inventory_signal is True:
            return False, {}

        has_inventory = self._has_availability(product)
        has_delivery = bool(clean_text(product.delivery_promise_text) or clean_text(product.shipping_policy_text))
        return not (has_inventory and has_delivery), {
            "has_availability_signal": has_inventory,
            "has_delivery_signal": has_delivery,
        }

    def _agent_checkout_friction_risk(self, product: Product) -> PredicateResult:
        if product.checkout_available is None:
            return False, {}
        return product.checkout_available is False, {"checkout_available": product.checkout_available}

    def _agent_machine_access_missing(self, product: Product) -> PredicateResult:
        if product.api_or_feed_available is True:
            return False, {}
        has_machine_access = bool(product.structured_data or self._has_identifier(product))
        if product.api_or_feed_available is False and not has_machine_access:
            return True, {"api_or_feed_available": product.api_or_feed_available}
        return False, {}

    def _agent_price_transparency_weak(self, product: Product) -> PredicateResult:
        has_price = any(variant.price is not None for variant in product.variants)
        if not has_price:
            return False, {}
        if product.price_transparency is False:
            return True, {"price_transparency": product.price_transparency}
        if product.price_transparency is True:
            return False, {}
        return not self._has_currency(product), {"currency": product.currency}

    def _canonical_image_url(self, url: str) -> str:
        parsed = urlparse(url)
        return parsed._replace(query="", fragment="").geturl().rstrip("/")

    def _dimension_from_url(self, url: str, keys: set[str]) -> int | None:
        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        for key in keys:
            for value in params.get(key, []):
                match = re.search(r"\d+", value)
                if match:
                    return int(match.group())
        path_match = re.search(r"(?:_|-)(\d{2,4})x(\d{2,4})(?:\.|_|-)", parsed.path)
        if path_match:
            return int(path_match.group(1 if "w" in keys or "width" in keys else 2))
        return None

    def _image_count(self, product: Product) -> int:
        if product.image_count is not None:
            return max(0, product.image_count)
        return len(product.images)

    def _min_image_dimensions(self, product: Product) -> tuple[int | None, int | None]:
        parsed = self._parse_res(product.min_image_res)
        if parsed != (None, None):
            return parsed
        dimensions: list[tuple[int, int]] = []
        for image in product.images:
            width = image.width or self._dimension_from_url(image.url, {"w", "width"})
            height = image.height or self._dimension_from_url(image.url, {"h", "height"})
            if width is not None and height is not None:
                dimensions.append((width, height))
        if not dimensions:
            return None, None
        return min(dimensions, key=lambda pair: min(pair))

    def _parse_res(self, value: str | None) -> tuple[int | None, int | None]:
        if not value:
            return None, None
        match = re.search(r"(\d{2,5})\s*[xX]\s*(\d{2,5})", value)
        if not match:
            return None, None
        return int(match.group(1)), int(match.group(2))

    def _product_text(self, product: Product) -> str:
        parts: list[str] = [
            product.title,
            product.description or "",
            product.vendor or "",
            product.brand or "",
            product.product_type or "",
            product.category or "",
            " ".join(product.tags),
            product.shipping_policy_text or "",
            product.returns_policy_text or "",
            product.material or "",
            product.care_instructions or "",
            product.ingredients or "",
            product.usage_instructions or "",
            product.warranty_text or "",
            product.compatibility_text or "",
            product.model_number or "",
            product.dimensions or "",
            " ".join(product.certifications),
            product.compliance_text or "",
            product.third_party_evidence_text or "",
            product.delivery_promise_text or "",
        ]
        for variant in product.variants:
            parts.extend([variant.sku or "", variant.gtin or "", variant.mpn or "", variant.barcode or ""])
            parts.extend(variant.option_values)
        if product.metafields:
            parts.append(str(product.metafields))
        return clean_text(" ".join(parts)).lower()

    def _has_any(self, text: str, terms: set[str]) -> bool:
        lowered = text.lower()
        return any(term in lowered for term in terms)

    def _is_category(self, product: Product, category: str) -> bool:
        text = self._product_text(product)
        terms_by_category = {
            "apparel": {
                "apparel", "clothing", "shirt", "t-shirt", "tee", "dress", "pants", "jeans", "hoodie",
                "sweater", "jacket", "shoe", "footwear", "sneaker", "boot", "sock", "hat", "beanie",
                "shorts", "skirt", "bra", "underwear",
            },
            "electronics": {
                "electronics", "audio", "headphone", "headphones", "speaker", "camera", "laptop",
                "computer", "phone", "charger", "cable", "smartwatch", "watch", "device", "bluetooth",
                "battery", "wearable",
            },
            "beauty": {
                "beauty", "skincare", "skin care", "serum", "makeup", "cosmetic", "shampoo",
                "conditioner", "fragrance", "cleanser", "moisturizer", "moisturiser", "lotion",
                "personal care",
            },
            "home": {
                "home", "furniture", "kitchen", "decor", "bedding", "rug", "chair", "table",
                "sofa", "mattress", "lamp", "board", "bottle", "diffuser", "cookware", "storage",
            },
        }
        return self._has_any(text, terms_by_category[category])

    def _structured_product_nodes(self, product: Product) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        for node in self._walk_structured_data(product.structured_data):
            node_type = node.get("@type") or node.get("type")
            if isinstance(node_type, list):
                types = {str(value).lower() for value in node_type}
            else:
                types = {str(node_type).lower()} if node_type else set()
            if "product" in types:
                nodes.append(node)
        return nodes

    def _structured_offers(self, product: Product) -> list[dict[str, Any]]:
        offers: list[dict[str, Any]] = []
        for node in self._structured_product_nodes(product):
            raw_offers = node.get("offers") or node.get("offer")
            for offer in self._walk_structured_data(raw_offers):
                offers.append(offer)
        return offers

    def _walk_structured_data(self, value: Any) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        if isinstance(value, dict):
            nodes.append(value)
            for key in ("@graph", "graph", "json_ld", "items", "itemListElement"):
                child = value.get(key)
                if child is not None:
                    nodes.extend(self._walk_structured_data(child))
        elif isinstance(value, list):
            for item in value:
                nodes.extend(self._walk_structured_data(item))
        return nodes

    def _node_has_any(self, node: dict[str, Any], keys: set[str]) -> bool:
        return any(node.get(key) not in (None, "", [], {}) for key in keys)

    def _structured_has_any_key(self, product: Product, keys: set[str]) -> bool:
        for node in self._walk_structured_data(product.structured_data):
            if self._node_has_any(node, keys):
                return True
        return False

    def _has_identifier(self, product: Product) -> bool:
        if clean_text(product.gtin) or clean_text(product.mpn):
            return True
        for variant in product.variants:
            if any(clean_text(value) for value in (variant.gtin, variant.barcode, variant.mpn, variant.sku)):
                return True
        return self._structured_has_any_key(
            product,
            {"gtin", "gtin8", "gtin12", "gtin13", "gtin14", "mpn", "sku", "productID", "productId"},
        )

    def _has_currency(self, product: Product) -> bool:
        if clean_text(product.currency):
            return True
        if any(clean_text(variant.currency) for variant in product.variants):
            return True
        for offer in self._structured_offers(product):
            if clean_text(offer.get("priceCurrency")) or clean_text(offer.get("currency")):
                return True
        text = self._product_text(product)
        return bool(re.search(r"(\$|\b(usd|cad|aud|gbp|eur|inr|aed|jpy)\b|pricecurrency)", text))

    def _has_availability(self, product: Product) -> bool:
        if clean_text(product.availability) or clean_text(product.status):
            return True
        for variant in product.variants:
            if clean_text(variant.availability) or variant.inventory_quantity is not None:
                return True
        for offer in self._structured_offers(product):
            if clean_text(offer.get("availability")):
                return True
        text = self._product_text(product)
        return self._has_any(text, {"in stock", "out of stock", "preorder", "pre-order", "backorder", "available", "sold out"})

    def _missing_agent_constraints(self, product: Product) -> list[str]:
        missing: list[str] = []
        if not any(variant.price is not None for variant in product.variants):
            missing.append("price")
        if not self._has_currency(product):
            missing.append("currency")
        if not self._has_availability(product):
            missing.append("availability")
        if not (clean_text(product.delivery_promise_text) or clean_text(product.shipping_policy_text)):
            missing.append("delivery")
        if self._is_category(product, "electronics") and not clean_text(product.compatibility_text):
            text = self._product_text(product)
            if not self._has_any(text, {"compatible", "compatibility", "works with", "supports", "ios", "android", "windows", "mac", "bluetooth", "usb"}):
                missing.append("compatibility")
        if (self._is_category(product, "beauty") or self._is_category(product, "electronics")) and not (
            clean_text(product.compliance_text) or product.certifications
        ):
            missing.append("compliance_or_certification")
        return missing
