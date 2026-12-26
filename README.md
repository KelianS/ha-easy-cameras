# Easy Cameras

**Add a camera to Home Assistant without knowing its brand, its protocol or its address.**

<p align="center">
  <img width="30%" align="top" alt="The cameras found on the network" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/add.png">
  <img width="30%" align="top" alt="The picture of the camera, to check" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/check.png">
  <img width="30%" align="top" alt="The Cameras page" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/cameras.png">
  <br><sub>Photographed on the test bench at every change. Its simulated camera shows a test pattern.</sub>
</p>

> [!NOTE]
> Early version: it adds ONVIF cameras, and is installed by hand. The rest of this page is what is
> being built.

## The problem

Home Assistant and Frigate handle cameras well once everything is set up. Getting there is the hard
part. You have to know which protocol your camera speaks, find the matching integration, type an
address, do it again in Frigate, then build a dashboard.

## What Easy Cameras does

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
- [x] Add an ONVIF camera from start to finish
- [ ] Tapo and iCSee cameras, and hide the picture where the camera itself can
- [x] Every day, from the Cameras page: turn the camera, last person seen, clips, recording
- [ ] V380 cameras
- [ ] Release on the Home Assistant Marketplace

## Install

Until the Marketplace has it, from the folder of your Home Assistant configuration:

```sh
rm -rf custom_components/easy_cameras
curl -L https://github.com/KelianS/ha-easy-cameras/archive/main.tar.gz |
  tar xz --strip-components=1 ha-easy-cameras-main/custom_components/easy_cameras
```

Restart Home Assistant, then go to **Settings > Devices & services > Add integration** and pick
**Easy Cameras**.

To update: the same command and a restart. Your cameras stay.

To remove it: delete your cameras and Easy Cameras on that same page, delete the folder, restart.

## Tested for real

[`specs/`](specs/) says what works. Every line of it is played on a real Home Assistant, with a real
Frigate and a simulated camera:

```sh
docker compose -f bench/compose.yml up --build --exit-code-from tests
```

## Privacy

Easy Cameras will talk to your cameras over your own network. It will send no image, password or
usage data anywhere.

## Where it comes from

Easy Cameras follows [Vyzio](https://github.com/KelianS/vyzio), a standalone app with the same goal,
if you are curious.

## License

[Apache 2.0](LICENSE). This project is not affiliated with Home Assistant, Frigate or any camera
maker.
