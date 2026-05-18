from collections import Counter, defaultdict
from typing import Iterable

from app.models.product import Product
from app.models.score import ProductScore


QUICK_WIN_RULE_IDS = {
    "primary_image_alt_text_missing",
    "all_images_missing_alt_text",
    "missing_seo_title",
    "missing_seo_description",
    "seo_description_too_short",
    "no_tags",
    "few_tags",
    "missing_vendor",
    "missing_category",
    "seo_title_same_as_title",
    "structured_data_missing_brand",
    "structured_data_missing_image",
    "structured_data_missing_availability",
    "feed_missing_price_currency",
    "feed_missing_availability_status",
    "missing_shipping_signal",
    "missing_returns_signal",
    "missing_faq_signal",
    "geo_first_sentence_low_clarity",
    "geo_missing_problem_answer",
    "geo_missing_usage_case",
    "geo_marketing_fluff_heavy",
    "agent_constraints_incomplete",
    "agent_missing_verifiable_evidence",
    "agent_operational_readiness_weak",
    "agent_price_transparency_weak",
}

IMAGE_RULE_IDS = {
    "no_images",
    "only_one_image",
    "primary_image_alt_text_missing",
    "all_images_missing_alt_text",
    "generic_image_alt_text",
    "duplicate_image_urls",
    "primary_image_likely_thumbnail",
}

SCHEMA_RULE_IDS = {
    "no_structured_data",
    "structured_data_missing_offer",
    "structured_data_missing_brand",
    "structured_data_missing_image",
    "structured_data_missing_availability",
    "structured_data_missing_price",
    "structured_data_missing_gtin",
}

FEED_RULE_IDS = {
    "feed_missing_global_identifier",
    "feed_missing_price_currency",
    "feed_missing_availability_status",
    "feed_title_missing_product_type",
}

TRUST_RULE_IDS = {
    "missing_shipping_signal",
    "missing_returns_signal",
    "missing_review_signal",
    "missing_faq_signal",
}

CATEGORY_RULE_PREFIXES = ("apparel_", "electronics_", "beauty_", "home_")
GEO_RULE_PREFIX = "geo_"
AGENT_RULE_PREFIX = "agent_"

SEO_RULE_TOKENS = ("seo_", "tags")


def _grade_dist(scores: Iterable[ProductScore]) -> dict[str, int]:
    dist = {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0}
    for s in scores:
        dist[s.grade] = dist.get(s.grade, 0) + 1
    return dist


def _is_quick_win(rule_id: str) -> bool:
    return rule_id in QUICK_WIN_RULE_IDS


def _category(rule_id: str) -> str | None:
    if rule_id in IMAGE_RULE_IDS:
        return "image"
    if rule_id in SCHEMA_RULE_IDS:
        return "schema"
    if rule_id in FEED_RULE_IDS:
        return "feed"
    if rule_id in TRUST_RULE_IDS:
        return "trust"
    if rule_id.startswith(CATEGORY_RULE_PREFIXES):
        return "category"
    if rule_id.startswith(GEO_RULE_PREFIX):
        return "geo"
    if rule_id.startswith(AGENT_RULE_PREFIX):
        return "agent"
    if any(token in rule_id for token in SEO_RULE_TOKENS):
        return "seo"
    return None


def build_fix_plan(
    pairs: list[tuple[Product, ProductScore]],
    *,
    failures: list[dict] | None = None,
    store_url: str | None = None,
    worst_limit: int = 10,
    top_issue_limit: int = 8,
    quick_win_limit: int = 12,
) -> dict:
    failures = failures or []
    if not pairs:
        return {
            "store_url": store_url,
            "summary": {
                "products_audited": 0,
                "products_failed": len(failures),
                "store_health_score": 0,
                "at_risk_count": 0,
                "grade_distribution": {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0},
                "top_issue": None,
            },
            "worst_products": [],
            "top_issues": [],
            "quick_wins": [],
            "category_gaps": {"image": 0, "seo": 0, "schema": 0, "feed": 0, "trust": 0, "category": 0, "geo": 0, "agent": 0},
            "failures": failures,
        }

    scores = [score for _, score in pairs]
    avg = round(sum(s.score for s in scores) / len(scores))
    at_risk = sum(1 for s in scores if s.score < 70)

    issue_counter: Counter[str] = Counter()
    issue_deduction: dict[str, int] = defaultdict(int)
    issue_severity: dict[str, str] = {}
    issue_recommendation: dict[str, str] = {}

    quick_win_buckets: dict[str, list[dict]] = defaultdict(list)
    category_counts: dict[str, int] = {"image": 0, "seo": 0, "schema": 0, "feed": 0, "trust": 0, "category": 0, "geo": 0, "agent": 0}

    for product, score in pairs:
        for issue in score.issues:
            issue_counter[issue.title] += 1
            issue_deduction[issue.title] += issue.deduction
            issue_severity[issue.title] = issue.severity
            issue_recommendation[issue.title] = issue.recommendation
            cat = _category(issue.rule_id)
            if cat:
                category_counts[cat] += 1
            if _is_quick_win(issue.rule_id):
                quick_win_buckets[issue.title].append(
                    {
                        "product_id": product.id,
                        "title": product.title,
                        "rule_id": issue.rule_id,
                        "recommendation": issue.recommendation,
                    }
                )

    top_issues = [
        {
            "title": title,
            "count": count,
            "total_deduction": issue_deduction[title],
            "severity": issue_severity[title],
            "recommendation": issue_recommendation[title],
        }
        for title, count in issue_counter.most_common(top_issue_limit)
    ]

    quick_wins = []
    remaining = quick_win_limit
    for title, items in sorted(quick_win_buckets.items(), key=lambda kv: -len(kv[1])):
        if remaining <= 0:
            break
        take = items[:remaining]
        quick_wins.append(
            {
                "title": title,
                "affected_count": len(items),
                "recommendation": issue_recommendation.get(title, ""),
                "examples": take,
            }
        )
        remaining -= len(take)

    worst = sorted(pairs, key=lambda pair: pair[1].score)[:worst_limit]
    worst_products = [
        {
            "product_id": product.id,
            "title": product.title,
            "vendor": product.vendor or "",
            "score": score.score,
            "grade": score.grade,
            "issue_count": len(score.issues),
            "critical_count": sum(1 for i in score.issues if i.severity == "critical"),
            "url": product.url,
            "image_url": (product.images[0].url if product.images else None),
            "top_issue": score.issues[0].title if score.issues else None,
        }
        for product, score in worst
    ]

    return {
        "store_url": store_url,
        "summary": {
            "products_audited": len(pairs),
            "products_failed": len(failures),
            "store_health_score": avg,
            "at_risk_count": at_risk,
            "grade_distribution": _grade_dist(scores),
            "top_issue": top_issues[0]["title"] if top_issues else None,
        },
        "worst_products": worst_products,
        "top_issues": top_issues,
        "quick_wins": quick_wins,
        "category_gaps": category_counts,
        "failures": failures,
    }
