import unittest

from app.api.dashboard import _non_store_url_reason, _normalize_public_url


class DashboardUrlValidationTest(unittest.TestCase):
    def test_normalize_public_url_adds_https(self) -> None:
        self.assertEqual(_normalize_public_url("example.com/products/widget"), "https://example.com/products/widget")

    def test_rejects_repository_urls_as_non_store_urls(self) -> None:
        reason = _non_store_url_reason("https://github.com/psbagga17/E-GEO")

        self.assertIsNotNone(reason)
        self.assertIn("ecommerce store", reason)

    def test_allows_probable_store_urls(self) -> None:
        reason = _non_store_url_reason("https://example-shop.com/products/trail-running-vest")

        self.assertIsNone(reason)


if __name__ == "__main__":
    unittest.main()
