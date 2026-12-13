import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
async def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
async def no_batch_delay(monkeypatch):
    import custom_components.uk_fuel_finder.api as api
    monkeypatch.setattr(api, "BATCH_DELAY_S", 0)
