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
        return len(product.images) == 0, {"image_count": 0}

    def _only_one_image(self, product: Product) -> PredicateResult:
        return len(product.images) == 1, {"image_count": 1, "recommended_minimum": 2}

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
