from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_dashboard_exposes_persisted_settings_for_the_card():
    source = (
        ROOT / "custom_components/smart_house_heating_nordic_fire/dashboard.py"
    ).read_text()
    assert '"settings": {' in source
    assert 'key in set(DEFAULTS) | set(Settings().to_mapping())' in source


def test_card_has_settings_tab_and_save_action():
    source = (
        ROOT
        / "custom_components/smart_house_heating_nordic_fire/frontend/smart-house-heating-card.js"
    ).read_text()
    assert 'data-tab="settings"' in source
    assert 'data-action="save-settings"' in source
    assert "smart_house_heating_nordic_fire/update_settings" in source


def test_backend_validates_and_reloads_card_settings():
    source = (
        ROOT / "custom_components/smart_house_heating_nordic_fire/__init__.py"
    ).read_text()
    assert "validate_config(candidate)" in source
    assert "async_reload(entry.entry_id)" in source
