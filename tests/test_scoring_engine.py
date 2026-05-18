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
            brand="Acme",
            product_type="Apparel",
            category="Shirt",
            tags=["organic", "cotton", "shirt"],
            seo_title="Organic Cotton Crew Neck T-Shirt | Acme",
            seo_description="Shop a soft organic cotton crew neck t-shirt designed for everyday wear.",
            images=[
                ProductImage(url="https://example.com/front.jpg", alt_text="Organic cotton t-shirt front view", width=1200, height=1200),
                ProductImage(url="https://example.com/back.jpg", alt_text="Organic cotton t-shirt back view", width=1200, height=1200),
            ],
            image_count=2,
            min_image_res="1200x1200",
            has_video=True,
            video_links=["https://example.com/tshirt-fit.mp4"],
            variants=[
                ProductVariant(
                    id="v1",
                    sku="TEE-BLK-M",
                    barcode="1234567890123",
                    gtin="1234567890123",
                    price=29.0,
                    currency="USD",
                    inventory_quantity=10,
                    availability="in stock",
                    option_values=["Black", "M"],
                ),
            ],
            availability="in stock",
            currency="USD",
            gtin="1234567890123",
            average_rating=4.8,
            review_count=12,
            shipping_policy_text="Ships in 2-4 business days.",
            returns_policy_text="30-day returns and exchanges.",
            faq_available=True,
            size_guide_available=True,
            material="100% organic cotton",
            care_instructions="Machine wash cold at 30°C.",
            description_word_count=31,
            first_sentence_clarity="High",
            answers_problem=True,
            answers_usage_case=True,
            answers_compatibility=True,
            has_technical_specs_table=True,
            is_marketing_fluff_heavy=False,
            structured_data={
                "@type": "Product",
                "name": "Organic Cotton Crew Neck T-Shirt",
                "brand": {"@type": "Brand", "name": "Acme"},
                "image": ["https://example.com/front.jpg"],
                "sku": "TEE-BLK-M",
                "gtin13": "1234567890123",
                "offers": {
                    "@type": "Offer",
                    "price": "29.00",
                    "priceCurrency": "USD",
                    "availability": "https://schema.org/InStock",
                },
                "aggregateRating": {"ratingValue": "4.8", "reviewCount": "12"},
            },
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

    def test_image_quality_rules_find_thumbnail_duplicate_and_generic_alt(self) -> None:
        product = Product(
            id="p3",
            title="Canvas Tote Bag",
            description="Durable canvas tote bag with reinforced handles. Size: 40cm x 35cm.",
            vendor="Acme",
            product_type="Accessories",
            category="Bags",
            tags=["canvas", "tote", "bag"],
            seo_title="Canvas Tote Bag | Acme",
            seo_description="Shop a durable canvas tote bag with reinforced handles for everyday carry.",
            images=[
                ProductImage(
                    url="https://example.com/tote.jpg?w=300&h=300",
                    alt_text="image",
                    width=300,
                    height=300,
                ),
                ProductImage(url="https://example.com/tote.jpg?w=300&h=300", alt_text="product photo"),
            ],
            variants=[ProductVariant(id="v1", sku="TOTE-NAT", price=24.0, inventory_quantity=10)],
            structured_data={"@type": "Product"},
        )

        score = ScoreEngine().score_product(product)
        rule_ids = {issue.rule_id for issue in score.issues}

        self.assertIn("generic_image_alt_text", rule_ids)
        self.assertIn("duplicate_image_urls", rule_ids)
        self.assertIn("primary_image_likely_thumbnail", rule_ids)

    def test_market_rules_find_schema_feed_and_trust_gaps(self) -> None:
        product = Product(
            id="p4",
            title="Aurora Black",
            description="Wireless headphones with 40mm drivers and Bluetooth 5.0 support for daily listening.",
            vendor="Acme",
            product_type="Electronics",
            category="Electronics > Audio > Headphones",
            tags=["wireless", "headphones", "audio"],
            seo_title="Aurora Black Wireless Headphones | Acme",
            seo_description="Shop Aurora Black wireless headphones with 40mm drivers and Bluetooth support.",
            images=[
                ProductImage(url="https://example.com/headphones.jpg", alt_text="Aurora Black headphones front view", width=500, height=500),
                ProductImage(url="https://example.com/headphones-side.jpg", alt_text="Aurora Black headphones side view", width=500, height=500),
            ],
            image_count=2,
            min_image_res="500x500",
            has_video=False,
            variants=[
                ProductVariant(id="v1", sku="AURORA-BLK", price=99.0, inventory_quantity=None),
            ],
            first_sentence_clarity="Low",
            answers_problem=False,
            answers_usage_case=False,
            answers_compatibility=False,
            has_technical_specs_table=False,
            is_marketing_fluff_heavy=True,
            agent_constraint_coverage="Low",
            agent_hard_constraints_covered=False,
            has_real_time_inventory_signal=False,
            price_transparency=False,
            structured_data={"@type": "Product", "name": "Aurora Black"},
        )

        score = ScoreEngine().score_product(product)
        rule_ids = {issue.rule_id for issue in score.issues}

        self.assertIn("structured_data_missing_offer", rule_ids)
        self.assertIn("structured_data_missing_brand", rule_ids)
        self.assertIn("structured_data_missing_image", rule_ids)
        self.assertIn("feed_missing_price_currency", rule_ids)
        self.assertIn("feed_missing_availability_status", rule_ids)
        self.assertIn("feed_title_missing_product_type", rule_ids)
        self.assertIn("missing_shipping_signal", rule_ids)
        self.assertIn("missing_returns_signal", rule_ids)
        self.assertIn("missing_review_signal", rule_ids)
        self.assertIn("missing_faq_signal", rule_ids)
        self.assertIn("structured_data_missing_gtin", rule_ids)
        self.assertIn("geo_first_sentence_low_clarity", rule_ids)
        self.assertIn("geo_missing_problem_answer", rule_ids)
        self.assertIn("geo_missing_usage_case", rule_ids)
        self.assertIn("geo_missing_specs_or_fitment", rule_ids)
        self.assertIn("geo_marketing_fluff_heavy", rule_ids)
        self.assertIn("geo_no_video_detected", rule_ids)
        self.assertIn("geo_low_res_images", rule_ids)
        self.assertIn("agent_constraints_incomplete", rule_ids)
        self.assertIn("agent_missing_verifiable_evidence", rule_ids)
        self.assertIn("agent_operational_readiness_weak", rule_ids)
        self.assertIn("agent_price_transparency_weak", rule_ids)

    def test_category_rules_only_apply_to_matching_categories(self) -> None:
        beauty = Product(
            id="p5",
            title="Hydrating Face Serum",
            description="Lightweight face serum for morning and evening routines.",
            vendor="Glow Co",
            product_type="Beauty",
            category="Beauty > Skincare",
            tags=["serum", "skincare", "hydrating"],
            seo_title="Hydrating Face Serum | Glow Co",
            seo_description="Shop a lightweight hydrating face serum for morning and evening routines.",
            images=[
                ProductImage(url="https://example.com/serum.jpg", alt_text="Hydrating face serum bottle"),
                ProductImage(url="https://example.com/serum-box.jpg", alt_text="Hydrating face serum packaging"),
            ],
            variants=[
                ProductVariant(id="v1", sku="SERUM-30ML", price=42.0, currency="USD", inventory_quantity=8),
            ],
            structured_data={
                "@type": "Product",
                "brand": "Glow Co",
                "image": "https://example.com/serum.jpg",
                "offers": {"@type": "Offer", "price": "42.00", "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
            },
        )

        score = ScoreEngine().score_product(beauty)
        rule_ids = {issue.rule_id for issue in score.issues}

        self.assertIn("beauty_missing_ingredients", rule_ids)
        self.assertIn("beauty_missing_usage", rule_ids)
        self.assertNotIn("apparel_missing_size_info", rule_ids)
        self.assertNotIn("electronics_missing_compatibility", rule_ids)


if __name__ == "__main__":
    unittest.main()
