# HTTP-to-MQTT relay for GMC-500+ style GET uploads

Modeled after the GQ GMC-500+ but might be adaptable to other brands/models.

> **DISCLAIMER:**  This project is for entertainment and educational purposes only and should not be used for decision making of any kind. It is provided "AS IS" with no warranty of accuracy, reliability, or fitness for any purpose. Use at your own risk.

## Request format

The GMC-500+ sends requests like:

```
GET /?AID=&GID=&CPM=17&ACPM=19.48&uSV=0.11
```

Set `SERVER_PATH` if your device uploads to a path other than `/`.

Which gets republished to MQTT as:

```
Topic:   geiger/readings
Payload: {"CPM": "17", "ACPM": "19.48", "uSV": "0.11"}
```

### Publish confirmation

Publishes use QoS 1 and block (up to `MQTT_PUBLISH_TIMEOUT` seconds, default
5) for the broker's PUBACK before responding to the Geiger counter. The HTTP
response reflects the outcome:

- `200 OK` — broker confirmed receipt.
- `502` — publish failed or wasn't confirmed in time (check container logs;
  `on_connect`/`on_disconnect` events and per-request publish results are
  logged).

### Secondary HTTP relay (optional) - UNTESTED (Use with Caution)

Set `RELAY_URL` to also forward each request to a second HTTP server, e.g.
another ingest endpoint. Query params and body pass through unchanged; the
`User-Agent` header is preserved but all other original headers are
dropped. This is fire-and-forget — failures are logged but don't affect
the MQTT publish or the response sent back to the Geiger counter.

## Running

```bash
docker compose up --build
```

Copy [.env.example](.env.example) to `.env` and fill in what you need —
compose reads it automatically. Anything left blank falls back to the
default below.

| Variable              | Default             | Description                                                          |
| ---------------------- | -------------------- | ---------------------------------------------------------------------- |
| `SERVER_PORT`          | `80`                  | Host port the container is published on.                             |
| `SERVER_PATH`          | `/`                  | HTTP path the relay listens on for uploads.                          |
| `MQTT_HOST`            | *(required)*         | Broker hostname or IP.                                               |
| `MQTT_PORT`            | `1883`                | Broker port.                                                          |
| `MQTT_TOPIC`           | `geiger/readings`    | Topic readings are published to.                                     |
| `MQTT_USERNAME`        | *(none)*              | Broker username. Blank means anonymous connect.                      |
| `MQTT_PASSWORD`        | *(none)*              | Broker password, used only if `MQTT_USERNAME` is set.                |
| `MQTT_PUBLISH_TIMEOUT` | `5` (seconds)         | How long to wait for the broker's PUBACK before responding `502`.    |
| `RELAY_URL`            | *(none, disabled)*    | Optional second HTTP server to also forward requests to.             |
| `RELAY_TIMEOUT`        | `5` (seconds)         | Timeout for the optional secondary relay request.                    |

On the device, set:

- **Website**: hostname/IP of this server
- **URL**: `SERVER_PATH` — leave empty for the default `/`

## Home Assistant integration

This assumes Home Assistant already has the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/)
configured and pointed at the same broker.

### 1. Create MQTT sensors

Add to `configuration.yaml` (or a package file), one sensor per value, all
reading the same topic with a `value_template` to pull out each field:

```yaml
mqtt:
  sensor:
    - name: "Geiger CPM"
      unique_id: geiger_cpm
      state_topic: "geiger/readings"
      value_template: "{{ value_json.CPM }}"
      unit_of_measurement: "cpm"
      icon: mdi:radioactive
      state_class: measurement

    - name: "Geiger Average CPM"
      unique_id: geiger_acpm
      state_topic: "geiger/readings"
      value_template: "{{ value_json.ACPM }}"
      unit_of_measurement: "cpm"
      icon: mdi:radioactive
      state_class: measurement

    - name: "Geiger Dose Rate"
      unique_id: geiger_usv
      state_topic: "geiger/readings"
      value_template: "{{ value_json.uSV }}"
      unit_of_measurement: "µSv/h"
      icon: mdi:radioactive
      state_class: measurement
```

Restart Home Assistant (or reload MQTT entities via **Developer Tools →
YAML → MQTT**) and the three entities will appear:
`sensor.geiger_cpm`, `sensor.geiger_average_cpm`, `sensor.geiger_dose_rate`.

### 2. Dashboard panel

Add a card to your dashboard, e.g. an entities card plus a gauge for dose
rate:

```yaml
type: vertical-stack
cards:
  - type: entities
    title: Geiger Counter
    entities:
      - entity: sensor.geiger_cpm
      - entity: sensor.geiger_average_cpm
      - entity: sensor.geiger_dose_rate
  - type: gauge
    entity: sensor.geiger_dose_rate
    name: Dose Rate
    min: 0
    max: 5
    severity:
      green: 0
      yellow: 1
      red: 2
```

(Add via UI: **Settings → Dashboards → Edit Dashboard → Add Card**, or paste
the YAML directly in card edit mode.)

### 3. Automation on threshold

Example: notify (and optionally trigger other actions) if dose rate exceeds
a certain threshold:

```yaml
automation:
  - alias: "Geiger high radiation alert"
    trigger:
      - platform: numeric_state
        entity_id: sensor.geiger_dose_rate
        above: 1.0
    condition: []
    action:
      - service: notify.notify
        data:
          title: "Radiation Alert"
          message: >
            Dose rate is {{ states('sensor.geiger_dose_rate') }} µSv/h
            (CPM: {{ states('sensor.geiger_cpm') }})
```

Build via UI instead: **Settings → Automations → Create Automation →
Numeric State** trigger on `sensor.geiger_dose_rate`, `above: 1.0`, then add
a notify action.