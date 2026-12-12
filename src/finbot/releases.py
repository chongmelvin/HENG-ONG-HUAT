"""One switch for what is live. The setup wizard, /help, /commands and the PDF guide all read it."""
ENABLED = {"v1", "v1.5", "v2"}

# Planned, not built yet: shown under "Coming later" in the guide and /commands.
COMING_LATER = [
    ("Receipt OCR", "send a photo of a receipt and confirm the amount it reads"),
    ("Voice logging", "say \"spent twelve dollars on grab\""),
    ("Dividend tracking", "dividends and distributions on your holdings"),
    ("Anomaly insights", "\"food spend is up 30% on your 3-month average\""),
    ("Insurance coverage-gap prompts", "informational prompts about cover you don't have on file"),
]


def live(release: str) -> bool:
    return release in ENABLED
