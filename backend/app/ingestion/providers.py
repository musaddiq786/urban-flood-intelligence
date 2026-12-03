"""Provider adapters: how external data enters the system.

To add a real provider (e.g. a rain-gauge API):
  1. Subclass DataProvider and implement `fetch()` returning ProviderRecord items.
  2. Register it in `build_providers()` below (or via configuration).
Nothing else changes: the pipeline validates, de-duplicates and stores the records.

The only provider shipped is MockProvider. It produces SYNTHETIC data and every
record it emits is flagged `is_synthetic=True`. No real government API is connected.
"""
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from app.ingestion.payloads import Category


class ProviderUnavailableError(Exception):
    """The upstream system could not be reached (classified as UPSTREAM_UNAVAILABLE)."""


@dataclass
class ProviderRecord:
    category: Category
    payload: dict


class DataProvider(ABC):
    key: str  # unique source key, stored in data_sources.key
    name: str
    category: Category
    is_synthetic: bool = False
    max_age_seconds: int = 3600  # data older than this counts as stale

    @abstractmethod
    async def fetch(self, now: datetime) -> list[ProviderRecord]:
        """Return new observations. Raise ProviderUnavailableError if upstream is down."""


class MockRainfallProvider(DataProvider):
    """SYNTHETIC rainfall. Replace with a real adapter in production."""
    key = "mock-rainfall"
    name = "MOCK rainfall generator (DEMO/SIMULATED)"
    category = Category.RAINFALL
    is_synthetic = True
    max_age_seconds = 3600

    def __init__(self, h3_indexes: list[str], seed: int = 0):
        self._cells = h3_indexes
        self._rng = random.Random(seed)  # seeded -> reproducible demos

    async def fetch(self, now: datetime) -> list[ProviderRecord]:
        records = []
        for cell in self._cells:
            intensity = round(self._rng.uniform(0, 40), 1)
            records.append(ProviderRecord(Category.RAINFALL, {
                "source": self.key, "observed_at": now.isoformat(), "h3_index": cell,
                "intensity_mm_per_hr": intensity,
                "accumulated_mm": round(intensity * self._rng.uniform(1, 4), 1),
                "is_synthetic": True,
            }))
        return records
