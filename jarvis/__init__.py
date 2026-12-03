"""JARVIS's parts. Run main.py in the folder above to start him.

  agent.py             the Claude agent brain (thinks and acts)
  gemma.py             the offline backup brain (Gemma in Ollama)
  personality.py       who JARVIS is and how he speaks (both brains use it)
  cloud.py             finding Claude Code, Claude reading the screen, private mode
  voice.py             listening (wake word, Whisper) and speaking (Kokoro)
  tools.py             PC actions: apps, volume, media, timers, screen...
  desktop.py           clicking and typing inside apps
  app_agent.py         step-by-step control of an app by sight
  solidcraft.py        simple shapes in SolidCraft
  claude_solidcraft.py Claude builds designs in SolidCraft
  google_mcp.py        Gmail and Google Calendar
  settings.py          settings you change by voice (saved to settings.json)
"""

__version__ = "0.2.0"
