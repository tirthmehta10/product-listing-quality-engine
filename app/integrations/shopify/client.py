import asyncio
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx


PRODUCT_BULK_QUERY = """
{
  products(query: "status:active") {
    edges {
      node {
        __typename
        id
        title
        descriptionHtml
        vendor
        productType
        handle
        status
        tags
        seo {
          title
          description
        }
        featuredImage {
          url
          altText
          width
          height
        }
        images {
          edges {
            node {
              __typename
              id
              url
              altText
              width
              height
            }
          }
        }
        variants {
          edges {
            node {
              __typename
              id
              sku
              barcode
              price
              inventoryQuantity
              selectedOptions {
                name
                value
              }
            }
          }
        }
      }
    }
  }
}
"""


class ShopifyBulkClient:
    def __init__(self, shop_domain: str, access_token: str, api_version: str = "2026-01") -> None:
        self.shop_domain = self._normalize_shop_domain(shop_domain)
        self.access_token = access_token
        self.api_version = api_version
        self.endpoint = f"https://{self.shop_domain}/admin/api/{api_version}/graphql.json"

    async def start_product_bulk_query(self, query: str = PRODUCT_BULK_QUERY) -> Dict[str, Any]:
        mutation = """
        mutation bulkOperationRunQuery($query: String!) {
          bulkOperationRunQuery(query: $query) {
            bulkOperation {
              id
              status
            }
            userErrors {
              field
              message
            }
          }
        }
        """
        return await self._graphql(mutation, {"query": query})

    async def bulk_operation(self, operation_id: str) -> Dict[str, Any]:
        operation_id = self._normalize_bulk_operation_id(operation_id)
        query = """
        query bulkOperation($id: ID!) {
          bulkOperation(id: $id) {
            id
            status
            errorCode
            createdAt
            completedAt
            objectCount
            fileSize
            url
            partialDataUrl
          }
        }
        """
        return await self._graphql(query, {"id": operation_id})

    async def bulk_operation_url(self, operation_id: str) -> Dict[str, Any]:
        operation_id = self._normalize_bulk_operation_id(operation_id)
        query = """
        query bulkOperationNode($id: ID!) {
          node(id: $id) {
            ... on BulkOperation {
              id
              status
              url
              partialDataUrl
            }
          }
        }
        """
        return await self._graphql(query, {"id": operation_id})

    async def current_bulk_operation(self) -> Dict[str, Any]:
        query = """
        query {
          currentBulkOperation {
            id
            status
            errorCode
            createdAt
            completedAt
            objectCount
            fileSize
            url
            partialDataUrl
          }
        }
        """
        return await self._graphql(query)

    async def poll_until_complete(
        self,
        operation_id: str,
        poll_seconds: int = 10,
        max_wait_seconds: int = 600,
    ) -> Dict[str, Any]:
        waited_seconds = 0
        while waited_seconds <= max_wait_seconds:
            payload = await self.bulk_operation(operation_id)
            operation = payload.get("data", {}).get("bulkOperation") or {}
            status = operation.get("status")
            if status in {"COMPLETED", "FAILED", "CANCELED", "CANCELING", "EXPIRED"}:
                return payload
            await asyncio.sleep(poll_seconds)
            waited_seconds += poll_seconds
        raise TimeoutError(f"Bulk operation did not finish within {max_wait_seconds} seconds.")

    async def download_jsonl(self, url: str) -> str:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.text

    async def download_jsonl_to_path(self, url: str, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=120) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                with path.open("wb") as file:
                    async for chunk in response.aiter_bytes():
                        file.write(chunk)
        return path

    async def _graphql(
        self,
        query: str,
        variables: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        headers = {
            "X-Shopify-Access-Token": self.access_token,
            "Content-Type": "application/json",
        }
        payload = {"query": query, "variables": variables or {}}
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(self.endpoint, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            if "errors" in data:
                raise RuntimeError(f"Shopify GraphQL errors: {data['errors']}")
            return data

    def _normalize_shop_domain(self, shop_domain: str) -> str:
        value = shop_domain.strip()
        if not value:
            return value
        parsed = urlparse(value if "://" in value else f"https://{value}")
        return parsed.netloc or parsed.path

    def _normalize_bulk_operation_id(self, operation_id: str) -> str:
        value = operation_id.strip()
        if value.startswith("gid://shopify/BulkOperation/"):
            return value
        return f"gid://shopify/BulkOperation/{value}"
