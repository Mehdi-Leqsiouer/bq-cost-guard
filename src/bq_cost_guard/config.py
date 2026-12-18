from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

DEFAULT_CONFIG_FILE = Path(".bqcostguard.yaml")


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pricing_model: Literal["on_demand", "slots"] = "on_demand"
    price_per_tib: float = 6.25
    price_per_slot_hour: float | None = None
    warn_cost_usd: float = 1.0
    fail_cost_usd: float = 10.0
    warn_bytes_tib: float | None = None
    fail_bytes_tib: float | None = None
    ignore_rules: list[str] = []
    fail_on_rules: list[str] = []

    @model_validator(mode="after")
    def _slots_need_a_price(self) -> "Config":
        if self.pricing_model == "slots" and self.price_per_slot_hour is None:
            raise ValueError("price_per_slot_hour is required when pricing_model is 'slots'")
        return self


def load_config(path: Path | None = None) -> Config:
    """Load config from `path` (or the default file); defaults if the default is missing."""
    path = path or DEFAULT_CONFIG_FILE
    if not path.exists():
        return Config()
    return Config(**(yaml.safe_load(path.read_text()) or {}))
