import unittest

from fastapi import HTTPException

from app.api.dashboard import _ai_extraction_credentials
from app.core.config import Settings
from app.models.product import Product
from app.scoring.engine import ScoreEngine
from app.services.fix_plan import build_fix_plan


class V2FoundationTest(unittest.TestCase):
    def test_extraction_credentials_prefer_server_openai_key(self) -> None:
        settings = Settings(openai_api_key="sk-test", anthropic_api_key="sk-ant-test")

        provider, api_key, model = _ai_extraction_credentials(settings)

        self.assertEqual(provider, "openai")
        self.assertEqual(api_key, "sk-test")
        self.assertEqual(model, "gpt-5-mini")

    def test_extraction_credentials_fall_back_to_anthropic(self) -> None:
        settings = Settings(openai_api_key="", anthropic_api_key="sk-ant-test")

        provider, api_key, model = _ai_extraction_credentials(settings)

        self.assertEqual(provider, "anthropic")
        self.assertEqual(api_key, "sk-ant-test")
        self.assertEqual(model, "claude-haiku-4-5-20251001")

    def test_extraction_credentials_require_backend_key(self) -> None:
        with self.assertRaises(HTTPException):
            _ai_extraction_credentials(Settings(openai_api_key="", anthropic_api_key=""))

    def test_fix_plan_surfaces_real_quick_wins(self) -> None:
        product = Product(
            id="p1",
            title="Bottle",
            description="Keeps drinks cold.",
            vendor="Acme",
            images=[],
            variants=[],
        )
        score = ScoreEngine().score_product(product)

        plan = build_fix_plan([(product, score)], store_url="https://example.com")

        self.assertEqual(plan["summary"]["products_audited"], 1)
        self.assertEqual(plan["summary"]["products_failed"], 0)
        self.assertEqual(plan["store_url"], "https://example.com")
        self.assertTrue(plan["worst_products"])
        self.assertTrue(plan["top_issues"])


if __name__ == "__main__":
    unittest.main()
