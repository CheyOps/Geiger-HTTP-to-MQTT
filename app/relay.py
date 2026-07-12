#!/usr/bin/env python3
"""GET-to-MQTT relay for GMC Geiger counter uploads (path: /GIEGER)."""

import json
import logging
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import paho.mqtt.client as mqtt

SERVER_PATH = os.environ.get("SERVER_PATH", "/")

MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", 1883))
MQTT_TOPIC = os.environ.get("MQTT_TOPIC", "geiger/readings")
MQTT_USERNAME = os.environ.get("MQTT_USERNAME")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD")
PUBLISH_TIMEOUT = float(os.environ.get("MQTT_PUBLISH_TIMEOUT", 5))

# Optional: also forward the raw request to a second HTTP server. Query
# params and body pass through unchanged; only the User-Agent header is
# kept, everything else is dropped.
RELAY_URL = os.environ.get("RELAY_URL")
RELAY_TIMEOUT = float(os.environ.get("RELAY_TIMEOUT", 5))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("relay")

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
if MQTT_USERNAME:
    mqtt_client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        log.info("connected to mqtt broker %s:%s", MQTT_HOST, MQTT_PORT)
    else:
        log.error("mqtt connect failed: %s", reason_code)


def on_disconnect(client, userdata, flags, reason_code, properties):
    log.warning("disconnected from mqtt broker (rc=%s)", reason_code)


mqtt_client.on_connect = on_connect
mqtt_client.on_disconnect = on_disconnect


class GeigerHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.info("%s - %s", self.client_address[0], fmt % args)

    def relay_to_secondary(self, query, body):
        if not RELAY_URL:
            return
        url = RELAY_URL + (f"?{query}" if query else "")
        req = urllib.request.Request(url, data=body or None, method="GET")
        user_agent = self.headers.get("User-Agent")
        if user_agent:
            req.add_header("User-Agent", user_agent)
        try:
            with urllib.request.urlopen(req, timeout=RELAY_TIMEOUT) as resp:
                log.info("relayed to %s: status %s", url, resp.status)
        except Exception as exc:
            log.error("relay to %s failed: %s", url, exc)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != SERVER_PATH:
            self.send_response(404)
            self.end_headers()
            return

        query = parse_qs(parsed.query)
        params = {k: v[0] for k, v in query.items()}

        content_length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(content_length) if content_length else b""

        self.relay_to_secondary(parsed.query, body)

        ok = False
        try:
            info = mqtt_client.publish(MQTT_TOPIC, json.dumps(params), qos=1)
            info.wait_for_publish(timeout=PUBLISH_TIMEOUT)
            ok = info.is_published()
            if ok:
                log.info("published to %s: %s", MQTT_TOPIC, params)
            else:
                log.error("mqtt publish not confirmed (rc=%s): %s", info.rc, params)
        except Exception as exc:
            log.error("mqtt publish failed: %s", exc)

        if ok:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"OK")
        else:
            self.send_response(502)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"MQTT publish failed")


def main():
    mqtt_client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
    mqtt_client.loop_start()

    server = ThreadingHTTPServer(("0.0.0.0", 8080), GeigerHandler)
    log.info("HTTP listener up on %s:%s, relaying %s -> mqtt %s:%s topic '%s'",
              "0.0.0.0", 8080, SERVER_PATH, MQTT_HOST, MQTT_PORT, MQTT_TOPIC)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down.")
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
        server.server_close()


if __name__ == "__main__":
    main()
