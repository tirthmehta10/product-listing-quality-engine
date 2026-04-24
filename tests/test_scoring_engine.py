import unittest

from app.models.product import Product, ProductImage, ProductVariant
from app.scoring.engine import ScoreEngine


class ScoreEngineTest(unittest.TestCase):
    def test_complete_product_scores_high(self) -> None:
        product = Product(
            id="p1",
            title="Organic Cotton Crew Neck T-Shirt",
            description="A soft 100% organic cotton crew neck t-shirt designed for everyday wear. Weight: 180g. Available in sizes S–XXL. Machine wash cold at 30°C. Breathable fabric with durable stitching and a classic fit.",
            vendor="Acme",
            product_type="Apparel",
            category="Shirts",
            tags=["organic", "cotton", "shirt"],
            seo_title="Organic Cotton Crew Neck T-Shirt | Acme",
            seo_description="Shop a soft organic cotton crew neck t-shirt designed for everyday wear.",
            images=[
                ProductImage(url="https://example.com/front.jpg", alt_text="Organic cotton t-shirt front view"),
                ProductImage(url="https://example.com/back.jpg", alt_text="Organic cotton t-shirt back view"),
            ],
            variants=[
                ProductVariant(id="v1", sku="TEE-BLK-M", price=29.0, inventory_quantity=10),
            ],
            structured_data={"@type": "Product"},
        )

        score = ScoreEngine().score_product(product)

        self.assertEqual(score.score, 100)
        self.assertEqual(score.grade, "A")
        self.assertEqual(score.issues, [])

    def test_hard_fail_caps_score(self) -> None:
        product = Product(id="p2", title="", variants=[])

        score = ScoreEngine().score_product(product)

        self.assertLessEqual(score.score, 60)
        self.assertIn("missing_title", score.hard_fail_flags)
        self.assertTrue(score.issues)


if __name__ == "__main__":
    unittest.main()
