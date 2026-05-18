import unittest

from app.ai.rewriter import _build_prompt, _rewrite_schema
from app.models.product import Product
from app.models.score import ProductScore


class RewriterContractTest(unittest.TestCase):
    def test_rewrite_schema_includes_geo_ranking_fields(self) -> None:
        schema = _rewrite_schema()
        required = set(schema["required"])

        self.assertIn("language_engine_queries", required)
        self.assertIn("ranking_signals", required)
        self.assertIn("ranking_risks", required)
        self.assertIn("recommended_rewrite_style", required)

    def test_prompt_requests_language_engine_ranking_test(self) -> None:
        product = Product(id="p1", title="Trail Running Hydration Vest")
        score = ProductScore(
            product_id="p1",
            score=72,
            raw_score=72,
            grade="C",
            deduction_total=28,
            bucket_scores={},
            issues=[],
        )

        prompt = _build_prompt(product, score)

        self.assertIn("LANGUAGE-ENGINE RANKING TEST", prompt)
        self.assertIn("buyer-intent queries", prompt)
        self.assertIn("ranking_signals", prompt)
        self.assertIn("ranking_risks", prompt)


if __name__ == "__main__":
    unittest.main()
