"""Constants for XGIMI PJLink."""
DOMAIN = "xgimi_pjlink"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_OFF_SCAN_INTERVAL = "off_scan_interval"
DEFAULT_NAME = "XGIMI Titan Noir Max"
DEFAULT_INPUTS = ["31", "32", "33"]   # HDMI 1-3 (Titan Noir Max has 3 HDMI ports)
DEFAULT_SCAN_INTERVAL = 10       # seconds, while on
DEFAULT_OFF_SCAN_INTERVAL = 30   # seconds, while off
POWER_CHANGE_SCAN_INTERVAL = 2   # seconds, after a power command until the state changes
POWER_CHANGE_WINDOW = 20         # seconds; standby shows after ~5 s, wake-up after ~8 s
