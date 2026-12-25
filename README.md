# Easy Cameras

**Add a camera to Home Assistant without knowing its brand, its protocol or its address.**

> [!NOTE]
> Early days: there is nothing to install yet. This page describes what is being built.

## The problem

Home Assistant and Frigate handle cameras well once everything is set up. Getting there is the hard
part. You have to know which protocol your camera speaks, find the matching integration, type an
address, do it again in Frigate, then build a dashboard.

## What Easy Cameras will do

You install one integration, then press **Add camera**:

1. It looks for cameras on your network.
2. You pick one and type its password.
3. You check the picture.

The camera is then in Home Assistant, in Frigate if you use it, and on a ready-made **Cameras** page.

Everything happens inside Home Assistant, with its own screens. There is no separate app, no
embedded web page and no extra account.

## How it works

Easy Cameras does not replace what already works. It sets it up for you and connects the pieces.

| For | It relies on |
|---|---|
| ONVIF cameras | Home Assistant's own ONVIF integration |
| Tapo cameras | [Tapo: Cameras Control](https://github.com/JurajNyiri/HomeAssistant-Tapo-Control) |
| iCSee cameras | [ICSee](https://github.com/dbuezas/icsee-ptz) |
| V380 cameras | A separate integration, to be written |
| Live video | Home Assistant itself: it reads the camera's RTSP stream, with no Frigate or go2rtc to install |
| Recording and detection, if you want them | [Frigate](https://frigate.video) and [its integration](https://github.com/blakeblackshear/frigate-hass-integration) |
| Schedules, scenarios, notifications, remote access | Home Assistant itself |

## Roadmap

- [x] Test bench: Home Assistant, Frigate and a simulated camera
- [ ] Add an ONVIF camera from start to finish
- [ ] V380 cameras
- [ ] iCSee and Tapo cameras
- [ ] Release on the Home Assistant Marketplace

## Tested for real

What Easy Cameras does is written in plain sentences in [`specs/`](specs/). Each one is played on a
real Home Assistant, with a real Frigate and a simulated camera that replays the answers recorded on
a real one. You only need Docker:

```sh
docker compose -f bench/compose.yml up --build --exit-code-from tests
```

[How a change is made](CONTRIBUTING.md) says the rest.

## Privacy

Easy Cameras will talk to your cameras over your own network. It will send no image, password or
usage data anywhere.

## Where it comes from

Easy Cameras follows [Vyzio](https://github.com/KelianS/vyzio), a standalone app with the same goal,
if you are curious.

## License

[Apache 2.0](LICENSE). This project is not affiliated with Home Assistant, Frigate or any camera
maker.
