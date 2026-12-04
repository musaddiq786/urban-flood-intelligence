"""Readable names for the built-in synthetic sources.

Real sources keep their own key as the name. These entries only exist so the Data sources page
says "DEMO ... (synthetic)" or "SIMULATED ... (synthetic)" instead of a bare key.
"""
SOURCE_NAMES = {
    "demo-rain-gauges": "DEMO rain gauges (synthetic)",
    "demo-river-gauge": "DEMO river gauge (synthetic)",
    "demo-elevation-model": "DEMO elevation model (synthetic)",
    "demo-drainage-survey": "DEMO drainage survey (synthetic)",
    "demo-flood-archive": "DEMO flood archive (synthetic)",
    "demo-citizen-reports": "DEMO citizen reports (synthetic)",
    "demo-simulator-rain": "SIMULATED rain gauges (synthetic)",
    "demo-simulator-river": "SIMULATED river gauge (synthetic)",
    "demo-simulator-reports": "SIMULATED citizen reports (synthetic)",
}
