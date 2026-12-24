<div align="center">

<img src="assets/brand/powerlink-banner.svg?v=20261108-coordinated" alt="PowerLink logo — approved silver/blue links and blue-to-silver lightning bolt" width="640" />

# PowerLink

**The Home Assistant companion for PowerPlay. Connect your Fire TVs, move playback between rooms, and power smarter show shuffling.**

[![Latest PowerLink](https://img.shields.io/badge/PowerLink-Latest%20Release-7C3AED?style=for-the-badge&logo=github&logoColor=white)](https://github.com/The-Power-0/PowerLink/releases/latest)
[![PowerShuffle](https://img.shields.io/badge/Feature-PowerShuffle-6D28D9?style=for-the-badge)](#powershuffle)
[![Home Assistant](https://img.shields.io/badge/Platform-Home%20Assistant-30303B?style=for-the-badge&logo=homeassistant&logoColor=white)](#installation)
[![GPLv3](https://img.shields.io/badge/License-GPLv3-5930A5?style=for-the-badge)](LICENSE)

*An independent, open-source Home Assistant integration built for [PowerPlay](https://github.com/The-Power-0/PowerPlay).*

[Install](#installation) · [PowerShuffle](#powershuffle) · [Devices](#registering-your-fire-tvs) · [Handoffs](#powerlink-handoffs) · [Dashboards](#dashboards--integrations) · [Actions](#home-assistant-actions)

</div>

---

## Start here

PowerLink is the **Home Assistant companion** for [PowerPlay](https://github.com/The-Power-0/PowerPlay). It handles device control, PowerShuffle history and verified handoffs so your Fire TVs can focus on playback.

| Goal | Start with |
| --- | --- |
| Install the integration | [Marketplace / HACS setup](#installation). |
| Enable smarter episode rotation | [PowerShuffle](#powershuffle). |
| Connect another Fire TV | [Device registration](#registering-your-fire-tvs) and [pairing](#pair-powerplay-with-home-assistant). |
| Continue playback in another room | [Handoffs](#powerlink-handoffs). |
| Build a dashboard or automation | [Dashboard API](#dashboards--integrations) and [actions](#home-assistant-actions). |

## What PowerLink does

PowerLink sits between **PowerPlay**, **Home Assistant** and your Plex library. PowerPlay stays focused on the player and Fire TV remote; Home Assistant handles devices, wake routines, queue transfer and PowerShuffle history.

| | |
| --- | --- |
| **PowerShuffle** | Smart, single-show episode rotation with independent history, skip options and cycle tracking. |
| **Room-to-room handoff** | Continue the same Plex episode, playback position and ordered queue on another paired Fire Stick. |
| **Device discovery** | Select Fire TV / Android TV entities that already exist in Home Assistant — without subnet scans or a second ADB connection. |
| **Wake routines** | Use a simple device wake command, a custom Home Assistant script or a bounded multistep routine. |
| **1080p / 4K awareness** | Choose a verified matching copy for the destination's configured maximum resolution. |
| **Home Assistant UI** | Register and edit devices, generate pairing codes, see tracked PowerShuffle shows and change settings without editing YAML. |

<div align="center">

**POWERPLAY ON YOUR FIRE TV** ↔ **POWERLINK IN HOME ASSISTANT** ↔ **YOUR PLEX LIBRARY**

</div>

<details>
<summary><strong>Current release and compatibility details</strong></summary>

### Release compatibility

| Component | Version |
| --- | --- |
| **PowerLink integration (Marketplace / HACS)** | **[1.2.2](https://github.com/The-Power-0/PowerLink/releases/tag/v1.2.2)** — Automatic A/V calibration, dashboard placement and verified handoffs |
| **PowerPlay Fire TV app** | **[2.0.0](https://github.com/The-Power-0/PowerPlay/releases/tag/powerplay-v2.0.0)**; existing 1.4.0+ PowerShuffle compatibility remains |
| **Home Assistant** | 2025.12.0 or later |
| **Deployment** | Home Assistant Container is supported — no Supervisor add-on store required |

The ordinary PowerLink handoff features also work with earlier compatible PowerPlay builds. **PowerShuffle specifically requires the 0.3.0 / 1.4.0 combination or later.**

</details>

## A/V calibration

PowerLink Auto Sync 2 (PowerLink 1.2.2 + PowerPlay 2.4.0) automatically measures
sound and picture at your normal viewing position. It runs only on demand in
Home Assistant. No ruler taps, frame selection, or browser video decoder required.

1. On PowerPlay, open **Audio/video synchronization**. Choose **Reset to 0** for
   a fresh calibration, note the audio mode, then select **Record fullscreen**.
2. Film the complete white outline and audible chirps from your usual seat for
   15–25 seconds. Standard 60 FPS is recommended; real-time 30/120/240 FPS MOV/MP4
   (including HEVC) is accepted. Export the unmodified original to Files.
   Slow-motion playback exports with unverifiable timing are rejected.
3. In Home Assistant, open **PowerLink Calibration**, choose the paired device,
   audio mode and preview delay displayed on the TV, then upload the recording
   (250 MiB / 45 seconds maximum). Select **Analyze recording**.
4. The detector locates the white outline, uses actual presentation timestamps,
   independently identifies the irregular pulse signature in picture and audio,
   handles brief playback restart pauses at reference loop boundaries,
   rejects outliers and estimates uncertainty from at least five matched events.
   No adjustment is suggested if already inside the estimated uncertainty.
   High-FPS analysis runs in a bounded local background job with elapsed status;
   each original frame is preserved, and the upload request need not stay open.
5. Select **Send preview to Fire TV**, then **Load PowerLink calibration** on the
   paired TV. The preview delay must still match the recorded baseline.
6. **Verify with another recording** before saving. If the remaining offset is
   inside uncertainty, save the preview on PowerPlay; if it worsens, Back cancels
   the unsaved change. You can also compare to the saved offset at any time.

Positive offsets delay audio further; negative offsets advance it. Standard PCM
and Pro Logic use independent device-local settings already supported by PowerPlay.
The estimate does not promise perfect synchronization: the reference video is
60 Hz, the TV may process frames, and a phone may have an unknown recording bias.
The optional camera-bias field is for a separately calibrated recording device.

**Dashboard placement:** Choose **Add to dashboard**, select an existing editable
storage dashboard (such as TV Control Beta), and optionally hide the standalone
sidebar entry. Existing views are retained; the tab is idempotent. You can also
add a full-width view manually with `type: custom:powerlink-calibration-card`.
The recovery URL `/powerlink-calibration` stays available even when hidden;
choose **Show standalone entry** in either view.

**Requirements and privacy:** FFmpeg and FFprobe must be available inside the
Home Assistant container (no separate container or GPU required). Only an HA
administrator can upload, analyze, publish, or modify placement. The recording
is streamed into a temporary file, deleted after analysis, and never sent to a
cloud service. Proposals are room/mode/pairing-scoped, expire after 30 minutes,
and do not modify saved player settings without explicit Save on the TV.

## Installation

**Official catalog approval pending:** PowerLink is available to install now as a custom repository, but is **not yet listed in the shared Marketplace / HACS catalog**. Our submission, [hacs/default PR #13735](https://github.com/hacs/default/pull/13735), is open and awaiting maintainer approval. Once merged, PowerLink will be discoverable by name in the Marketplace catalog; there is no separate Marketplace submission.

<!-- ha-marketplace:exclude-start -->
### Home Assistant 2026.11 and newer — built-in Marketplace

1. Open **Settings → Marketplace**. The Marketplace is built into Home Assistant 2026.11+; do not install the older standalone HACS integration.
2. In the upper-right corner, select **Add from link**. If prompted, connect a GitHub account.
3. Enter `https://github.com/The-Power-0/PowerLink`, then select **Add**. If Marketplace asks for a content type, select **Integration**.
4. Open the new **PowerLink** repository entry, select **Install**, and follow any restart notice.
5. If the integration setup doesn't open automatically, go to **Settings → Devices & services → Add integration → PowerLink**.

[Open PowerLink in your Home Assistant Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=The-Power-0&repository=PowerLink&category=integration) (Home Assistant 2026.11+).

**After [PR #13735](https://github.com/hacs/default/pull/13735) is approved and merged:** Search for **PowerLink** directly in **Settings → Marketplace**, then select **Install**. You won't need **Add from link**. Marketplace will recognize previously added custom repositories once they enter the catalog, so existing installations won't need to be reinstalled.

### Home Assistant 2026.10 and earlier — legacy HACS

1. Open **HACS → Custom repositories** in Home Assistant.
2. Add `https://github.com/The-Power-0/PowerLink` and select **Integration** as the repository type.
3. Install the [latest compatible stable release](https://github.com/The-Power-0/PowerLink/releases/latest), then restart Home Assistant if needed.
4. Go to **Settings → Devices & services → Add integration → PowerLink**.

**Already using HACS?** When you upgrade to Home Assistant 2026.11+, Home Assistant migrates installed HACS repositories and their update entities to the built-in Marketplace automatically. You don't need to uninstall PowerLink first.

For a manual installation, copy `custom_components/powerlink` into `/config/custom_components/powerlink` and restart Home Assistant. PowerLink doesn't require an additional database, MQTT broker, or ADB server.
<!-- ha-marketplace:exclude-end -->

<details>
<summary><strong>Connectivity, networking and manual installation notes</strong></summary>

### Configure connectivity

Provide the **Home Assistant base URL** that each Fire Stick can reach, such as a private LAN URL or an HTTPS URL reachable over an existing routed network. PowerLink can optionally use configured Plex server credentials for **targeted matching** of HD and 4K copies.

A reachable URL is required for the PowerPlay app to contact Home Assistant. PowerLink **does not create VPNs, public tunnels or firewall rules** for you.

</details>

## PowerShuffle

**Watch a show in a new order without immediately repeating episodes you've already completed in PowerShuffle.**

PowerShuffle is an opt-in action on a Plex show's detail page in PowerPlay. Each Plex profile gets its own rotation, separate from Plex watched/unwatched flags and PowerPlay's existing standard Shuffle feature.

<details>
<summary><strong>Skip choices, rotation rules and Home Assistant management</strong></summary>

### Exactly two skip options

| Skip choice | Effect |
| --- | --- |
| **Skip for 5 days** | Excludes that episode for **120 elapsed hours**, including across cycle changes. |
| **Skip until next cycle** | Removes the episode from this rotation; it becomes eligible when a new rotation starts. |

An unfinished episode prompts for a skip choice only when the user explicitly skips or changes episodes. Normal exits, pauses, shutdowns and transfers do **not** trigger a skip.

### Cycles, history and playback

- **Completed** means the configured proportion of unique viewed content has been reached (default **90%**). Jumping near the end does not qualify; verified automatic intro/credits skips can count.
- **Incomplete** episodes stay in the pool. When PowerShuffle chooses one again, it starts at 0:00; a live PowerLink handoff preserves the exact ongoing attempt and playhead.
- **Full rotation:** when all episodes complete, record a completed cycle and start the next.
- **Deferred rotation:** if all remaining episodes are **Skip until next cycle**, record a *partial* rotation, not a fully completed one, and automatically begin the next.
- **Recent-completion protection:** avoid episodes completed within the last seven days by default, but relax that soft protection when necessary to keep playback moving. A five-day skip remains a **hard** exclusion.
- **New episodes:** a newly discovered Plex episode joins the current rotation without wiping history.

The rotation order is retained for up to 12 hours of inactivity by default. After that, a fresh order is generated from eligible episodes. Home Assistant keeps the **complete logical rotation** while PowerPlay receives a smaller rolling queue window (default **10 episodes**) to reduce Fire Stick work.

### Manage PowerShuffle from Home Assistant

Open **Settings → Devices & Services → PowerLink → Configure**:

| Menu | What it controls |
| --- | --- |
| **Manage PowerShuffle shows** | View tracked shows and profiles, current completion, five-day skips and next-cycle deferrals. Reset a cycle, clear cooldowns or inspect the read-only episode history. |
| **PowerShuffle global settings** | Change the completion threshold, queue inactivity, repeat-protection period, upcoming window and whether Season 0 specials are included. |

Each tracked show/profile gets a `sensor.powershuffle_*` summary entity. Progress is the **percentage actually completed**, not the percentage skipped or deferred. Home Assistant stores the detailed episode ledger separately from sensor attributes.

Example Home Assistant action to retrieve all tracked show summaries:

~~~yaml
action: powerlink.powershuffle_list
response_variable: powershuffle_status
~~~

The `powerlink.powershuffle_manage` action is also available for advanced administration. Ordinary users can manage everything from the integration's configuration screens.

</details>

## Registering your Fire TVs

Open **Settings → Devices & Services → PowerLink → Configure**.

- **Find Fire TV / Android TV devices:** choose from existing Home Assistant media player entities.
- **Add a device manually:** select another supported `media_player` or `remote` entity, using a custom launch script where needed.
- **Edit a registered device:** configure its display-resolution limit, quality preference, launch method and power-on routine.
- **Edit advanced wake routine:** customize ordered service calls, waits and delays with safety limits.
- **Remove a device:** unregister it from PowerLink without deleting its Home Assistant entity.

**Important:** PowerLink discovers devices **already integrated with Home Assistant**. For a new Fire Stick, configure it in Home Assistant's Android TV / ADB integration first. PowerLink delegates commands to that existing integration and does not open a second ADB session.

<details>
<summary><strong>Resolution policies and power-on routines</strong></summary>

### Example resolution policies

| Device capability | Maximum height | Typical result |
| --- | ---: | --- |
| 4K Fire TV Stick | 2160p | Prefer a verified matching UHD copy when one exists. |
| Fire TV Stick Lite / 1080p device | 1080p | Select a matching HD copy; avoid known UHD-only media. |

These policies are per device, **not hard-coded by room name**. An HDMI output temporarily set to 1080p does not change a configured 4K-capable device's resolution policy. If no trustworthy matching media can be found, the transfer should report an error rather than silently choose the wrong episode.

### Power-on routines

Choose the approach that matches how the TV actually turns on:

| Option | Best for |
| --- | --- |
| **None** | An already-awake Fire Stick or a separately controlled display. |
| **Turn on if necessary** | A straightforward Home Assistant entity with reliable state reporting. |
| **Run a Home Assistant script** | CEC, input switching, protected smart plugs, receiver startup or other custom safeguards. |
| **Advanced wake steps** | A sequence of service calls, waits and delays managed in the PowerLink UI. |

Scripts are called directly and awaited; failed required wake steps prevent the launch. **Avoid blind power toggles** that might switch off an already-running television or receiver.

</details>

## Pair PowerPlay with Home Assistant

Each Fire Stick has its own scoped pairing credentials. Pairing is configured in the Home Assistant integration and in **PowerPlay → Settings → PowerLink**.

<details>
<summary><strong>Step-by-step pairing and credential behavior</strong></summary>

Pair each Fire Stick independently so it can request destinations and handoffs directly from its player controls.

1. Register the device in PowerLink and mark its **PowerLink v1 receiver as verified** only after a successful playback test.
2. Under **PowerLink → Configure**, choose **Pair PowerPlay player** and select the target Fire Stick.
3. Enter the **nine-digit, one-time code** in **PowerPlay → Settings → PowerLink**, along with the reachable Home Assistant URL. The code expires after three minutes.
4. Select **Pair**, then refresh the device list. Repeat for any other Fire Sticks.

Each device receives its own scoped credential stored using Android Keystore encryption. Pairing does not require placing a full Home Assistant administrator token on a Fire Stick.

</details>

## PowerLink handoffs

### Transfer from the player

During Plex playback, open the controls, select the **PowerLink** icon with the D-pad and choose another paired room. Home Assistant validates the queue and media copy, executes the destination's wake routine, launches playback and waits for confirmation.

**The source remains playing until the destination confirms it started the requested media.** If preparation, quality matching or playback fails, the transfer is rejected rather than treating a successful app launch as successful playback.

PowerLink maintains the original episode order, shuffle state and playback offset for both shuffled and sequential Plex queues. It can also carry the **active PowerShuffle rotation**, including cycle identity and in-progress completion tracking.

Starting the *same active show's PowerShuffle* on another paired Fire Stick can also initiate a handoff automatically.

<details>
<summary><strong>Home Assistant transfers, YAML examples and direct PowerShuffle launch</strong></summary>

### Transfer from Home Assistant

To capture the exact current Plex queue and move it without opening the picker:

~~~yaml
action: powerlink.capture_handoff
data:
  source: media_player.living_room_fire_tv_stick_4k_plus
  destination: media_player.bedroom_fire_tv_stick_lite
response_variable: powerlink_transfer
~~~

Replace both example entities with devices registered in your installation. The integration asks the **actively playing source** for a fresh position and queue snapshot before preparing the transfer.

For additional controls, see the [available Home Assistant actions](custom_components/powerlink/services.yaml).

### Start PowerShuffle directly from Home Assistant (0.3.1+)

Once a show has been started at least once in PowerPlay, PowerLink retains its
episode inventory and cycle history. You can then launch or continue that
tracked rotation directly on a paired Fire Stick **without rebuilding
PowerPlay**:

```yaml
action: powerlink.powershuffle_launch
data:
  show_title: King of the Hill
  destination: media_player.game_room_fire_tv_stick_lite
```

A Lovelace dashboard can reuse existing input selectors without creating
additional helpers or scripts:

```yaml
action: powerlink.powershuffle_launch
data:
  show_entity: input_select.plezy_shuffle_show
  destination_entity: input_select.plezy_shuffle_fire_tv
```

If the show is playing on another device, the action performs a normal
verified PowerLink handoff. Otherwise it starts the next eligible episode
with the original queue and cycle tracking. Multiple profiles with the same
show require an explicit `profile_id` to avoid writing history to the wrong
profile. No tracked show or no currently eligible episode returns a clear
error instead of silently falling back to Plex's regular shuffle.

A compact **PowerLink PowerShuffle Library** sensor exposes up to 25 tracked
show summaries in its `shows` attribute for simple dashboard cards. Since
0.4.0, the authenticated WebSocket API can retrieve *all* tracked shows in
pages without putting huge episode lists in Home Assistant entity states.
Existing per-show sensors and the read-only
`powerlink.powershuffle_list` action remain supported.

</details>

## Dashboards & integrations

PowerLink exposes a Home Assistant WebSocket API for tracked shows, per-room session state and on-demand artwork or episode history. The browser reads Home Assistant; no new polling work is added to the Fire Sticks.

<a id="powerlink-040-dashboard-backend"></a>

<details>
<summary><strong>Dashboard backend, WebSocket examples, status semantics and performance</strong></summary>

This release is **Home Assistant only**. **PowerPlay 1.4.0 requires no rebuild**.
PowerLink remains the single authoritative record for one Plex profile, show,
and Plex server. The device keeps only the rolling playback queue; the iPhone
dashboard reads Home Assistant directly, not your Fire Sticks.

### Dashboard data and live updates

The authenticated Home Assistant WebSocket API now supports:

| WebSocket message `type` | What it returns |
| --- | --- |
| `powerlink/dashboard` | Tracked shows, cycle progress, recent session status, available rooms and non-sensitive settings. Optional `offset` and `limit` (up to 100) paginate the catalogue. |
| `powerlink/subscribe_dashboard` | Pushes dashboard changes from existing PowerShuffle events and HA entity state changes, and expires stale statuses on HA without device polling. |
| `powerlink/show_details` | On-demand episode/cooldown history; requires `show_id`, supports `offset` and `limit` (up to 100 episodes). |
| `powerlink/show_artwork` | Optional on-demand Plex poster for an exact tracked `show_id`. Only available when Plex credentials are already configured in PowerLink. Images are served as bounded base64 data through the authenticated HA socket. |

The `show_id` returned by `powerlink/dashboard` identifies the exact master
rotation by Plex profile, show GUID and server. It avoids accidentally combining
profiles with identical show names. It is not a Plex rating key.

A dashboard custom card can use a normal Home Assistant connection:

```javascript
const snapshot = await hass.connection.sendMessagePromise({
  type: "powerlink/dashboard", offset: 0, limit: 100
});
const show = snapshot.shows.find((entry) => entry.title === "King of the Hill");
const history = await hass.connection.sendMessagePromise({
  type: "powerlink/show_details", show_id: show.id, offset: 0, limit: 50
});
// The normal HA frontend subscribeMessage API can subscribe to
// type: "powerlink/subscribe_dashboard" for push updates.
```

For explicit launch actions, prefer the stable `show_id` instead of a
title/selector pair:

```yaml
action: powerlink.powershuffle_launch
data:
  show_id: "PASTE_THE_ID_RETURNED_BY_POWERLINK_DASHBOARD"
  destination: media_player.game_room_fire_tv_stick_lite
```

This still runs the destination's **existing registered PowerLink wake
routine**, including any protected TV power script, and uses the existing
first-frame-verified handoff receiver. When another Fire Stick owns a live
session, the action transfers that same shared queue rather than forking a
new rotation.

**Session-status semantics:** `recently_playing` means PowerLink received a
recent progress/receiver event from the Fire Stick, not a promise that
playback is advancing at this exact moment. `stale` indicates that event
confirmation aged out; `starting` indicates an unconfirmed HA/PowerPlay
launch; `transferring` indicates a PowerLink handoff has been prepared but
has not yet received a first-frame acknowledgment.
`idle` and `stopped` are not an invented paused-state signal. To avoid
additional device traffic, 0.4.0 does not add a background pause probe.

**Artwork:** PowerLink makes targeted Plex show metadata requests only for
posters actually requested by the dashboard, checks immutable Plex show
GUIDs, follows no redirects, transcodes to a small image, and caches results
in RAM for up to six hours (15 minutes for misses). It does not scan your
library, return Plex tokens, or load poster data on Fire TV.

### Performance policy

- **Zero new Fire TV timers, polling, sensors or RPCs.** PowerPlay's current
  12-second progress events and on-action handoffs remain unchanged.
- Only Home Assistant performs dashboard subscriptions and expiry checks;
  those checks exist while a browser is subscribed.
- Large episode ledgers remain in the HA master store; episode history and
  posters load on demand instead of expanding sensor attributes.
- This version exposes the backend for a future custom frontend card. It does
  **not** automatically replace your existing Lovelace dashboard YAML.

</details>

## Home Assistant actions

Common device, queue and PowerShuffle operations are available as Home Assistant actions; the integration UI handles ordinary setup.

<details>
<summary><strong>Full Home Assistant action reference</strong></summary>

| Action | Purpose |
| --- | --- |
| `powerlink.discover_devices` | Show supported entities already connected to Home Assistant. |
| `powerlink.register_device` | Register or update a device's policy. |
| `powerlink.open_device` | Execute its wake routine and open PowerPlay without changing playback. |
| `powerlink.capture_handoff` | Capture current playback from a source and transfer to a destination. |
| `powerlink.prepare_handoff` / `powerlink.handoff` | Advanced ordered-queue preparation and launch. |
| `powerlink.powershuffle_list` | Return tracked PowerShuffle show summaries. |
| `powerlink.powershuffle_manage` | Reset a stopped rotation or clear five-day cooldowns. |
| `powerlink.powershuffle_launch` | Start or hand off an existing tracked rotation using an exact `show_id` or legacy show/room selectors. |

Normal device and PowerShuffle setup is available through the UI. The actions above are mainly for dashboards, automation and advanced workflows.

</details>

## Architecture & security

PowerLink uses Home Assistant's existing device integrations, scoped pairing and validated Plex media identity. It does **not** scan the LAN, create a tunnel or run another ADB connection.

<details>
<summary><strong>Performance and security safeguards</strong></summary>

- **No LAN scan, extra ADB connection or background Fire TV polling.** The existing Home Assistant integrations handle device communication.
- **Queue identity is verified.** Episodes are matched using Plex identifiers and season/episode identity, not a title-only guess. HD/4K copies are chosen per destination.
- **Work stays on Home Assistant.** The complete PowerShuffle rotation, completion history and settings live in Home Assistant's persistent storage. PowerPlay carries only the active playback window and scoped events.
- **Bounded playback transfers.** Handoff manifests are limited in size, sent in windows (up to 32 entries), and authorized by short-lived per-transfer tokens.
- **No raw Plex or Home Assistant admin credentials in handoff URLs.** Use HTTPS for externally reachable endpoints; keep pairing and handoff links private.
- **Failures stay recoverable.** Home Assistant does not count an episode as completed simply because it was queued, and the existing source is not deliberately paused before the destination acknowledges playback.

PowerLink is a controller, **not a Plex server, a remote-access tunnel, or an ADB replacement**.

</details>

## Releases and development

Use [the latest stable release](https://github.com/The-Power-0/PowerLink/releases/latest) for installation. Expand the history for older milestones and local test commands.

<details>
<summary><strong>Full release history and developer validation</strong></summary>

| Version | Milestone |
| --- | --- |
| **[1.0.0](https://github.com/The-Power-0/PowerLink/releases/tag/v1.0.0)** | **Brand launch:** official cyan-blue link/bolt identity, light/dark Home Assistant icons and coordinated PowerPlay design; no change to device pairing or queue APIs. |
| [0.4.0](https://github.com/The-Power-0/PowerLink/releases/tag/v0.4.0) | **Dashboard backend:** authenticated WebSocket master catalogue, session status, on-demand episode history and cached Plex posters. No extra Fire TV work. |
| [0.3.1](https://github.com/The-Power-0/PowerLink/releases/tag/v0.3.1) | **Home Assistant launch:** start an existing PowerShuffle rotation directly from a dashboard, with safe receiver handoffs and a library summary sensor. |
| [0.3.0](https://github.com/The-Power-0/PowerLink/releases/tag/v0.3.0) | **PowerShuffle**: persistent per-show/profile history, two skip choices, cycles, sensors, configurable global settings and handoff ownership. |
| [0.2.1](https://github.com/The-Power-0/PowerLink/releases/tag/v0.2.1) | Destination wake and screensaver-dismiss reliability. |
| [0.2.0](https://github.com/The-Power-0/PowerLink/releases/tag/v0.2.0) | Player pairing, device UI and Fire TV-initiated transfers. |
| **0.1.x · early development** | Initial standalone Home Assistant controller and remote handoff support, before the published 0.2.x releases. |

PowerLink is maintained separately from the [PowerPlay Fire TV app](https://github.com/The-Power-0/PowerPlay). Use [Latest releases](https://github.com/The-Power-0/PowerLink/releases/latest) for the current Marketplace / HACS-compatible integration.

Local validation:

~~~bash
python -m compileall -q custom_components/powerlink tests
python -m unittest discover -s tests -p 'test_*.py' -v
~~~

GitHub Actions validates changes before release. Automated tests cannot prove the behavior of every physical Fire Stick, HDMI chain, custom wake routine or Plex library mapping.

</details>

## License

PowerLink is distributed under the [GNU General Public License v3](LICENSE). PowerPlay is a separate project with independent releases, attribution and source archives.

<div align="center">

**PowerLink + PowerPlay**

*Start in one room. Continue in another. Make every shuffle count.*

[PowerPlay](https://github.com/The-Power-0/PowerPlay) · [Latest PowerLink](https://github.com/The-Power-0/PowerLink/releases/latest) · [Report an issue](https://github.com/The-Power-0/PowerLink/issues)

</div>

