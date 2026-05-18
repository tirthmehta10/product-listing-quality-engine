from pathlib import Path
from typing import Any, Dict, Iterable, List

import yaml


class RuleRegistry:
    def __init__(self, rule_paths: Iterable[Path]) -> None:
        self.rule_paths = list(rule_paths)

    def load(self) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        for path in self.rule_paths:
            if not path.exists():
                continue
            with path.open("r", encoding="utf-8") as file:
                payload = yaml.safe_load(file) or {}
            for rule in payload.get("rules", []):
                rules.append(rule)
        return rules


def default_rule_paths() -> List[Path]:
    return [
        Path("app/rules/universal/completeness.yaml"),
        Path("app/rules/universal/seo.yaml"),
        Path("app/rules/universal/images.yaml"),
        Path("app/rules/universal/structured_data.yaml"),
        Path("app/rules/universal/merchant_feed.yaml"),
        Path("app/rules/universal/conversion_trust.yaml"),
        Path("app/rules/universal/geo.yaml"),
        Path("app/rules/universal/agent_readiness.yaml"),
        Path("app/rules/category/apparel.yaml"),
        Path("app/rules/category/electronics.yaml"),
        Path("app/rules/category/beauty.yaml"),
        Path("app/rules/category/home.yaml"),
    ]
