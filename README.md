# Glovo for Home Assistant

Home Assistant custom integration for the [Glovo](https://glovoapp.com/) delivery service. It logs into your Glovo customer account and exposes live information about your current order — status, ETA, courier, progress — as Home Assistant sensors, binary sensors, and a courier `device_tracker` you can put on the map.

This fork adds support for browser sessions bound to a registered device URN (including current Glovo Bulgaria sessions). Version **1.1.1** keeps the original `glovo` integration domain.

<img width="762" height="805" alt="image" src="https://github.com/user-attachments/assets/8436c379-c27b-4b2e-ad47-7d55cd03c24f" />

## Features

- **Live order tracking** — overall status, delivery stage, store, progress percent, and ETA
- **Courier on the map** — `device_tracker` with the courier's live GPS position and heading
- **Adaptive polling** — uses your configured interval (default 15 s) when idle, and automatically switches to the API-recommended interval while an order is active
- **Token auto-refresh** — you enter a refresh token once; the integration keeps the short-lived access token fresh and persists it across restarts
- **Re-authentication flow** — if the token is ever rejected, Home Assistant prompts you for a new one
- **Options flow** — change the update interval, refresh token or registered browser device URN without removing the integration
- **Localized** — translations for all Home Assistant UI languages (48 locales)
- **Device triggers** — one automation trigger per order status (pick from the Glovo device in the UI)

## Installation

### HACS

Add this fork as a [HACS custom repository](https://www.hacs.xyz/docs/faq/custom_repositories/) (type: **Integration**). No File Editor, Studio Code Server or server-side code edits are needed.

1. HACS → ⋮ → **Custom repositories**
2. Repository: `https://github.com/natevCc/ha-glovo`, type: **Integration**
3. Download **Glovo** from this fork, then restart Home Assistant.

If the original `ClusterM/ha-glovo` download is already installed, remove that repository's download from HACS before downloading this fork. Both use `custom_components/glovo`, so they cannot be installed side by side. Keep any existing Glovo entry under Devices & Services; it does not need to be deleted to replace the integration code. After restart, check the installed version is **1.1.1** before configuring or reauthenticating.

For subsequent updates, open this fork in HACS, update/redownload it and restart Home Assistant. This fork has no releases: [HACS uses the default branch](https://www.hacs.xyz/docs/publish/integration/#github-releases-optional), `master`. Follow the HACS custom repository instructions above; Marketplace listings for the original repository do not select this fork automatically.

### Manual

Copy `custom_components/glovo` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Getting the refresh token and device URN

The integration authenticates with a **refresh token** taken from your browser session on [glovoapp.com](https://glovoapp.com/):

1. Open [glovoapp.com](https://glovoapp.com/) and log in to your account.
2. Open the browser DevTools (F12) → **Application** (Chrome) / **Storage** (Firefox) → **Local Storage** → `https://glovoapp.com`.
3. Copy the value of the key **`glovo_refresh_token`** in full. Current tokens can have the format `dh:<opaque>:<JWT>`: keep **all three parts**, including `dh:` and the opaque middle part. Remove only surrounding JSON double quotes if your browser displays a quoted value. The integration accepts surrounding whitespace and JSON string quotes; it does not repair malformed or truncated tokens. An access token (often `dh:<JWT>`) is not a refresh token.
4. In DevTools → **Network**, open the Glovo orders page or reload it, then select a successful request to `api.glovoapp.com` (for example `orders-list` or `oauth/refresh`). Under **Request Headers**, copy the complete value of **`Glovo-Device-Urn`** from that same signed-in browser session. Header names are case insensitive. Do not copy a response header, invent a UUID or use another browser's device URN.

For [Glovo Bulgaria / Sofia](https://glovoapp.com/en/bg/sofia), use that site's signed-in session. Newer device-bound sessions require both the refresh token and registered device URN. The integration sends `Glovo-App-Type: customer` automatically when a device URN is supplied, together with `Glovo-Device-Urn`, on refresh and order requests. No location headers are needed.

The refresh token is exchanged for a short-lived access token. Glovo may rotate the refresh token; the integration stores the replacement and device context across restarts. A previously copied browser token may later become stale. Treat tokens and the device URN as private credentials: do not post them in issues, logs or screenshots.

## Configuration

1. Settings → **Devices & Services** → **Add Integration** → **Glovo**
2. Paste the **whole refresh token**, the **registered browser device URN** from the same session, and set the **update interval** (seconds, default `15`). The device field is optional for legacy sessions that still work without it.
3. Submit — the session is validated immediately. If authentication fails, check both the current full refresh token and matching device URN; this error does not necessarily mean your password is wrong.

Use **Configure** (Options) later to change the update interval or browser session. Leave the refresh token empty to keep the stored one. The device URN is prefilled: leave it unchanged to keep it, replace it when switching browser sessions, or clear it for a legacy session. Changing only the device URN validates it against the stored refresh token. Reauthentication also keeps the saved device URN unless you change or clear it.

> Only a single Glovo account (one integration entry) is supported.

Make sure your Home Assistant **timezone** is set correctly under **Settings → System → General**. ETA windows (`Original ETA`, scheduled delivery times) and minute countdowns (`ETA min` / `ETA max`) are calculated in that timezone — a wrong value will shift all arrival times.

## Entities

All entities are grouped under one **Glovo** device. When there is no active order, sensors report empty/idle values rather than becoming unavailable.

### Sensors

| Entity | Description |
|--------|-------------|
| Order status | Combined high-level status (`preparing`, `on_the_way`, `arriving`, `delivered`, …). See [Order lifecycle](#order-lifecycle) below. Full summary is in attributes. |
| Stage | Raw lifecycle step (`in_progress`, `delivered`, `canceled`, …) — diagnostic |
| Store | Store / restaurant name |
| Active orders | Number of currently active orders |
| Courier | Courier name |
| Courier status | `assigned`, `waiting`, `on_the_way`, `arriving` — diagnostic |
| Store status | `preparing`, `ready` — diagnostic |
| Progress | Delivery progress, % |
| ETA min / ETA max | Minutes until arrival (lower and upper bound) |
| Original ETA | Initial ETA window before a late re-estimate |
| Recommended poll interval | API-suggested polling interval (diagnostic, disabled by default) |

### Binary sensors

| Entity | Description |
|--------|-------------|
| Active order | On when at least one order is active |
| Late | On when the delivery is running late |
| Chat available | On when courier chat is available (diagnostic) |

### Device tracker

| Entity | Description |
|--------|-------------|
| Courier location | Courier's live GPS position. Extra attributes: `heading`, `courier_name`, `courier_count`. |

## Order lifecycle

The **Order status** sensor combines three API fields — `step`, `partnerStatus` (store), and `courierStatus` — into one enum that is easier to automate against.

Typical happy-path flow:

```mermaid
flowchart LR
    scheduled --> preparing
    preparing --> courier_assigned
    courier_assigned --> courier_waiting
    courier_waiting --> awaiting_pickup
    awaiting_pickup --> on_the_way
    on_the_way --> arriving
    arriving --> delivered
```

| Order status | `step` | `partner_status` | `courier_status` | Meaning |
|--------------|--------|------------------|------------------|---------|
| `scheduled` | `SCHEDULED` | — | — | Order scheduled for later |
| `preparing` | `IN_PROGRESS` | `PREPARING` | — | Store is preparing, no courier yet |
| `courier_assigned` | `IN_PROGRESS` | `PREPARING` | `ASSIGNED` | Store preparing, courier assigned |
| `courier_waiting` | `IN_PROGRESS` | `PREPARING` | `WAITING` | Courier at the store, order still preparing |
| `awaiting_pickup` | `IN_PROGRESS` | `READY` | not `WAITING` / `ON_THE_WAY` / `ARRIVING` | Order ready, waiting for pickup |
| `on_the_way` | `IN_PROGRESS` | * | `ON_THE_WAY` | Courier en route to you |
| `arriving` | `IN_PROGRESS` | * | `ARRIVING` | Courier arriving at your location |
| `delivered` | `DELIVERED` | — | — | Delivered |
| `canceled` | `CANCELED` / `CANCELLED` | — | — | Canceled |

Once the courier has left the store, `courier_status` drives the status (`on_the_way`, `arriving`). Before pickup, store and courier states are combined as in the table.

> **Scheduled orders:** In the Glovo orders list they appear as `INACTIVE_ORDER` (not `ACTIVE_ORDER`), but tracking reports `step=SCHEDULED`. The integration detects them by probing recent list rows when no active order is present. While tracking has no live ETA yet, **ETA min/max** and **Original ETA** are computed from `scheduledTime` / `scheduledTimeEnd` in the v3 order details.

Machine values are lowercase (e.g. `courier_assigned`). Use these in YAML automations; the UI shows translated labels (Russian: «Готовится, курьер назначен» for `courier_assigned`).

## Automations

### Device triggers (recommended)

Settings → **Automations** → **Create automation** → **Device** → select the **Glovo** device. You get one trigger per order status, e.g. *Order status becomes courier on the way to you* or *Статус заказа: курьер в пути к вам*. Optional **For** duration is supported.

### YAML example

```yaml
automation:
  - alias: Glovo — courier arriving
    triggers:
      - trigger: state
        entity_id: sensor.glovo_order_status
        to: arriving
    actions:
      - action: notify.mobile_app_phone
        data:
          message: "Glovo courier is almost here"
```

Replace `sensor.glovo_order_status` with your entity id (Settings → Entities).

### Spoken summary template

A Jinja2 template that turns the current order state into a short human-readable sentence. It works well as a **voice assistant response** (e.g. answering "Where is my order?") or as a notification body. Adjust the entity ids to match yours.

```jinja
{% set status = states('sensor.glovo_order_status') %}
{%- if status == 'unknown' -%}
There are no active orders right now.
{%- elif status == 'scheduled' -%}
The order from {{ states('sensor.glovo_store') }} is scheduled.
{%- elif status == 'preparing' -%}
The order from {{ states('sensor.glovo_store') }} is being prepared.
{%- elif status == 'courier_assigned' -%}
The order from {{ states('sensor.glovo_store') }} is being prepared, courier {{ states('sensor.glovo_courier_name') }} is assigned.
{%- elif status == 'courier_waiting' -%}
Courier {{ states('sensor.glovo_courier_name') }} is waiting for the order at the store.
{%- elif status == 'awaiting_pickup' -%}
The {{ states('sensor.glovo_store') }} store is waiting for courier {{ states('sensor.glovo_courier_name') }}.
{%- elif status == 'on_the_way' -%}
Courier {{ states('sensor.glovo_courier_name') }} is on the way to you.
{%- elif status == 'arriving' -%}
Courier {{ states('sensor.glovo_courier_name') }} is almost here.
{%- elif status == 'delivered' -%}
The order from {{ states('sensor.glovo_store') }} has been delivered.
{%- elif status == 'canceled' -%}
The order was canceled.
{%- else -%}
No idea what is going on with this order.
{%- endif -%}

{% if states('sensor.glovo_eta_min') != 'unknown' %}
{%- if states('binary_sensor.glovo_late') == 'on' %} It is running late.{% endif -%}
{%- if states('sensor.glovo_eta_min') == states('sensor.glovo_eta_max') %}
About {{ states('sensor.glovo_eta_min') }} min left.
{% else %}
About {{ states('sensor.glovo_eta_min') }}–{{ states('sensor.glovo_eta_max') }} min left.
{%- endif -%}
{%- endif -%}
```

<details>
<summary>Russian variant (uses the <a href="https://github.com/AlexxIT/MorphNumbers">MorphNumbers</a> integration for number agreement)</summary>

> Requires the [MorphNumbers](https://github.com/AlexxIT/MorphNumbers) integration installed for the `format(morph=…)` filter.

```jinja
{% set status = states('sensor.glovo_order_status') %}
{%- if status == 'unknown' -%}
Похоже, что сейчас нет активных заказов.
{%- elif status == 'scheduled' -%}
Заказ из {{ states('sensor.glovo_store') }} ещё только запланирован.
{%- elif status == 'preparing' -%}
Заказ из {{ states('sensor.glovo_store') }} готовится.
{%- elif status == 'courier_assigned' -%}
Заказ из {{ states('sensor.glovo_store') }} собирается, назначен курьер {{ states('sensor.glovo_courier_name') }}.
{%- elif status == 'courier_waiting' -%}
Курьер {{ states('sensor.glovo_courier_name') }} ждёт заказ в магазине.
{%- elif status == 'awaiting_pickup' -%}
Магазин {{ states('sensor.glovo_store') }} ожидает курьера {{ states('sensor.glovo_courier_name') }}.
{%- elif status == 'on_the_way' -%}
Курьер {{ states('sensor.glovo_courier_name') }} в пути к вам.
{%- elif status == 'arriving' -%}
Курьер {{ states('sensor.glovo_courier_name') }} уже совсем рядом.
{%- elif status == 'delivered' -%}
Заказ из {{ states('sensor.glovo_store') }} доставлен.
{%- elif status == 'canceled' -%}
Заказ отменён.
{%- else -%}
Хрен его знает, что с этим заказом.
{%- endif -%}

{% if states('sensor.glovo_eta_min') != 'unknown' %}
{%- if states('binary_sensor.glovo_late') == 'on' %} Задерживается.{% endif -%}
{%- if states('sensor.glovo_eta_min') == states('sensor.glovo_eta_max') %}
{{ states('sensor.glovo_eta_min')|format(morph=['Осталась','Осталось','Осталось'], as_text=None) }} примерно {{ states('sensor.glovo_eta_min')|format(morph='минута') }}.
{% else %}
Осталось примерно {{ (states('sensor.glovo_eta_min')|format(morph='минута')).split()[:-1]|join(' ') }} - {{ states('sensor.glovo_eta_max')|format(morph='минута') }}.
{%- endif -%}
{%- endif -%}
```

</details>

## How polling works

The integration calls the Glovo customer API and builds a flat summary of the most recent active order. While an order is active, the API returns a recommended polling interval (`pollingIntervalMillis`), and the integration follows it for near-real-time courier updates. When no order is active, it falls back to the interval you configured.

## Requirements

- Home Assistant `2024.12.0` or newer
- A Glovo account, its complete `glovo_refresh_token` and, for device-bound sessions, the matching `Glovo-Device-Urn` (see above)
- Outbound internet access to `api.glovoapp.com`

## Disclaimer

This is an unofficial integration that uses Glovo's private customer API and is not affiliated with, endorsed by, or supported by Glovo. The API may change at any time and break this integration. Use at your own risk, and only with your own account.

## License

GPLv3 License

## Development checks

Run the offline regression tests with `python3 -m unittest discover -s tests -v`. They use synthetic credentials and mocked HTTP/HA interfaces and require only the Python standard library. The flow/coordinator tests exercise the integration's code with small Home Assistant stubs; they do not replace testing inside a running Home Assistant installation. No test makes a live API request. The Validate workflow also runs hassfest and HACS validation.

## Support the Developer and the Project

* [GitHub Sponsors](https://github.com/sponsors/ClusterM)

* [Patreon](https://www.patreon.com/c/ClusterMeerkat)

* [Buy Me A Coffee](https://www.buymeacoffee.com/cluster)

* [Sber](https://messenger.online.sberbank.ru/sl/Lnb2OLE4JsyiEhQgC)

* [Donation Alerts](https://www.donationalerts.com/r/clustermeerkat)

* [Boosty](https://boosty.to/cluster)
