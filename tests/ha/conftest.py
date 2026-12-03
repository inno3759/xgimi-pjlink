"""Home Assistant tests: the integration against the fake projector on 127.0.0.1."""
import pathlib
import sys
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fake_projector import FakeProjector  # noqa: E402

# Imported here, before Home Assistant puts its test config directory on sys.path, so that
# "custom_components" resolves to this repository.
from custom_components.xgimi_pjlink.const import DOMAIN  # noqa: E402


@pytest.fixture(autouse=True)
def _integration(enable_custom_integrations, socket_enabled):
    """Load custom_components and allow the localhost connection to the fake projector."""


@pytest.fixture(autouse=True)
def discover():
    """The network search of the config flow; finds nothing unless a test says so."""
    with patch("custom_components.xgimi_pjlink.config_flow.async_discover",
               AsyncMock(return_value=[])) as search:
        yield search


@pytest.fixture
async def projector():
    fake = FakeProjector()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def entry(hass, projector):
    config_entry = MockConfigEntry(
        domain=DOMAIN, title="XGIMI Titan Noir Max",
        data={"host": "127.0.0.1", "port": projector.port},
        unique_id=f"127.0.0.1:{projector.port}",
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
