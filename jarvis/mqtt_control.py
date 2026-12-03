"""Control JARVIS from the PhoneBox panel over MQTT.

The panel's buttons publish to "jarvis/cmd/<name>" on a local broker (Mosquitto, port 1883).
JARVIS subscribes, runs the matching command, and publishes his state to "jarvis/state".
If the broker or the paho-mqtt package isn't there, start() does nothing.
"""
import logging

log = logging.getLogger("jarvis.mqtt")

BROKER = "127.0.0.1"
PORT = 1883
PREFIX = "jarvis"
_client = None


def _set_mute(on):
    from jarvis import voice
    voice.MUTED = on
    return "muted" if on else "listening"


def _toggle_mute():
    from jarvis import voice
    return _set_mute(not voice.MUTED)


COMMANDS = {
    "mute": lambda: _set_mute(True),
    "unmute": lambda: _set_mute(False),
    "toggle_mute": _toggle_mute,
}


def _on_message(client, userdata, message):
    name = message.topic.rsplit("/", 1)[-1]
    handler = COMMANDS.get(name)
    if handler is None:
        log.info("Unknown panel command: %s", name)
        return
    try:
        result = handler()
        log.info("Panel command %s: %s", name, result)
        client.publish(f"{PREFIX}/state", str(result), retain=True)
    except Exception as error:
        log.warning("Panel command %s failed: %s", name, error)


def start():
    """Connect to the broker in the background. Safe to call with no broker running."""
    global _client
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        log.info("paho-mqtt not installed; panel control is off")
        return False
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="jarvis")
        client.on_message = _on_message
        client.connect(BROKER, PORT, keepalive=30)
        client.subscribe(f"{PREFIX}/cmd/#")
        client.loop_start()
        _client = client
        client.publish(f"{PREFIX}/state", "online", retain=True)
        log.info("Panel control connected to %s:%s", BROKER, PORT)
        return True
    except OSError as error:
        log.info("No MQTT broker on %s:%s (%s); panel control is off", BROKER, PORT, error)
        return False
