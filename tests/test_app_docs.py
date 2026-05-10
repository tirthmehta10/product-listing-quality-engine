import unittest

from app.main import app


class AppDocsTest(unittest.TestCase):
    def test_api_docs_are_disabled_by_default(self) -> None:
        self.assertIsNone(app.docs_url)
        self.assertIsNone(app.redoc_url)
        self.assertIsNone(app.openapi_url)


if __name__ == "__main__":
    unittest.main()
