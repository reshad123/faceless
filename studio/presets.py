"""Channel presets: one click fills the channel description, thumbnail style and voice.

Only voices that give word-by-word caption sync are used here (see config.py).
Applying a preset in the GUI fills the Settings form; nothing is saved until
the user presses Save.
"""

PRESETS = [
    {
        "id": "science_whatif",
        "name": "Science & what-if",
        "thumb_style": "impact",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "A mind-bending science and technology channel in the style of Vsauce, Veritasium and Kurzgesagt. "
            "Deep 'what if' scenarios, the future of artificial intelligence, theoretical physics and thought experiments. "
            "Target audience: curious thinkers who want their minds blown by deep scientific and philosophical dives."
        ),
    },
    {
        "id": "money_psychology",
        "name": "Money math & psychology",
        "thumb_style": "studio",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "A faceless channel on money math and the psychology behind money decisions: compound interest, "
            "why people overspend, lifestyle creep, the true cost of everyday habits. Clear numbers, simple examples, "
            "no hype and no individual investment advice. Target audience: US/UK/CA/AU adults 25-45 who want to understand money better."
        ),
    },
    {
        "id": "frugal_50plus",
        "name": "Frugal living for 50+",
        "thumb_style": "cinematic",
        "voice_id": "en-GB-LibbyNeural",
        "description": (
            "A calm, practical frugal-living channel for adults 50 and over in the US, UK, Canada and Australia. "
            "Everyday ways to spend less: groceries, utilities, home upkeep, old-school thrift habits and simple routines. "
            "Warm, unhurried tone, short sentences, no jargon. Never gives medical, legal or investment advice."
        ),
    },
    {
        "id": "vanished_america",
        "name": "Lost & forgotten America",
        "thumb_style": "cinematic",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "A documentary-style channel about lost and forgotten America: ghost towns, abandoned roads and bridges, "
            "disappeared landmarks, towns erased by dams and highways. Every video tells one place's story from rise to fall, "
            "using only well-documented facts. Target audience: US history and Americana fans aged 35+."
        ),
    },
    {
        "id": "tech_explained",
        "name": "How tech works",
        "thumb_style": "split",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "An explainer channel on how everyday technology works: the internet, email, DNS, Wi-Fi, GPS, batteries, "
            "chips and cloud services. Plain English, one clear analogy per idea, no assumed knowledge. "
            "Target audience: curious non-engineers and students."
        ),
    },
    {
        "id": "history_untold",
        "name": "History's turning points",
        "thumb_style": "impact",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "A history channel on the small decisions, accidents and inventions that changed the course of events. "
            "Each video follows one turning point with a clear timeline and cited sources. Neutral, factual tone; "
            "avoids politically contested modern topics. Target audience: general history fans."
        ),
    },
    {
        "id": "psychology_habits",
        "name": "Everyday psychology",
        "thumb_style": "studio",
        "voice_id": "en-US-AndrewNeural",
        "description": (
            "A channel explaining well-studied psychology and behavioural science for everyday life: habits, focus, "
            "decision biases, memory, motivation. Only findings backed by published research, explained simply with examples. "
            "Never gives medical or mental-health treatment advice."
        ),
    },
]

_BY_ID = {p["id"]: p for p in PRESETS}


def get(preset_id: str):
    return _BY_ID.get(preset_id)
