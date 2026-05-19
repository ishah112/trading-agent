"""Watchlist constants — shared by scanner and calendar to avoid circular imports."""

CORE_WATCHLIST = [
    # Index ETFs (core portfolio base)
    "VOO", "QQQ",
    # Mega-cap tech
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
    # AI / semiconductors
    "AMD", "AVGO", "ARM", "PLTR",
    # Cybersecurity / enterprise
    "CRM", "CRWD", "PANW",
    # Financials
    "JPM", "V",
    # Healthcare / energy
    "UNH", "LLY", "XOM",
]

DISCOVERY_POOL = [
    # AI supply chain: memory, networking, power, cooling, data centers
    "MU", "SMCI", "MRVL", "ANET", "VRT", "DLR", "EQIX",
    # AI power demand: nuclear, grid infrastructure, electrical equipment
    "CEG", "VST", "CCJ", "PWR", "ETN", "EMR",
    # Semiconductors: fab equipment, specialty chips, packaging
    "ASML", "LRCX", "KLAC", "ON", "MCHP", "AMKR", "ONTO",
    # Optical interconnects
    "FN", "COHR", "LITE",
    # Liquid cooling
    "MOD",
    # Defense / aerospace (geopolitical)
    "LMT", "RTX", "GD", "HWM",
    # Industrial / reshoring / automation
    "CAT", "GE", "ROK", "AME",
    # Enterprise software / AI SaaS (earnings catalysts)
    "NOW", "PANW", "DDOG", "SNOW", "MDB", "NET", "ZS", "FTNT",
    # Cloud / AI platforms
    "ORCL", "SHOP",
    # Fintech / payments infrastructure
    "GS", "COIN", "SQ",
    # Healthcare: surgical robotics, medical devices (aging population)
    "ISRG", "SYK",
    # Emerging markets / international (India, broad EM)
    "INDA", "EEM", "EPI",
]
