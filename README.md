# Easy Cameras

**Add a camera to Home Assistant without knowing its brand, its protocol or its address.**

<p align="center">
  <img width="30%" align="top" alt="The cameras found on the network" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/add.png">
  <img width="30%" align="top" alt="The picture of the camera, to check" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/check.png">
  <img width="30%" align="top" alt="The Cameras page" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/cameras.png">
  <br><sub>The simulated camera shows a stock photograph.</sub>
</p>

> [!NOTE]
> Early version: it adds ONVIF cameras, and recognises the V380 among them. What is still being built is marked so.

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

Everything happens inside Home Assistant, with its own screens and one card of Easy Cameras, to look
at a camera. There is no separate app, no embedded web page and no extra account.

## Features

<p align="center">
  <img width="30%" align="top" alt="One camera: live, with its arrows and its recording" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/view.png">
  <img width="30%" align="top" alt="What the camera saw, by day" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/detections.png">
  <img width="30%" align="top" alt="Choosing what Frigate looks for" src="https://raw.githubusercontent.com/KelianS/ha-easy-cameras/screens/main/en/looks-for.png">
</p>

- The **Cameras** page shows each camera live, with one fact beside its name: when something was
  last seen, **Not recorded** or **Does not answer**.
- Press a camera to watch it: zoom in (press twice to see it whole again) or go **Full screen**.
  If it can turn, press an arrow for one step, or hold it to go on.
- With [Frigate](https://frigate.video), you choose what each camera looks for: people, cars,
  cats... A new one is not recorded until you do. Those Frigate already had stay as they were.
- **Detections** lists what was last seen, by day. Press one to play its video in place of the live
  picture, or open **All its videos**.
- **Record and detect** pauses a camera. It is a switch in Home Assistant too: an automation can
  stop recording when you are home.
- An automation can also start when **Something is seen**, on the camera and for the kinds you
  choose.

## How it works

Easy Cameras does not replace what already works. It sets it up for you and connects the pieces.

| For | It relies on |
|---|---|
| ONVIF cameras | Home Assistant's own ONVIF integration |
| Tapo cameras (being built) | Home Assistant's own [TP-Link integration](https://www.home-assistant.io/integrations/tplink/), to hide the picture |
| iCSee cameras (being built) | [Frigate](https://frigate.video) |
| V380 cameras | Home Assistant's own ONVIF integration, and [V380 Local](https://github.com/KelianS/ha-v380-local) to turn them |
| Live video | Home Assistant itself: it reads the camera's RTSP stream, with no Frigate or go2rtc to install |
| Recording and detection, if you want them | [Frigate](https://frigate.video) and [its integration](https://github.com/blakeblackshear/frigate-hass-integration) |
| Schedules, scenarios, notifications, remote access | Home Assistant itself |

Easy Cameras signs in to Frigate with the account you give it if Frigate asks for one, has
Frigate's integration start again after a camera is added, removed or looks for something else, and
hides one of the two pictures of a camera that Frigate has, so that you see it once.

## Roadmap

- [x] Test bench: Home Assistant, Frigate and a simulated camera
- [x] Add an ONVIF camera from start to finish
- [ ] Tapo and iCSee cameras, and hide the picture where the camera itself can
- [x] The Cameras page: turn the camera, last thing seen, clips, recording, what to look for
- [x] Recognise V380 cameras, and turn them with V380 Local
- [ ] Release on the Home Assistant Marketplace

## Install

Search **Easy Cameras** in the Marketplace (HACS), then download. Until it is listed there,
[open this repository in it](https://my.home-assistant.io/redirect/hacs_repository/?owner=KelianS&repository=ha-easy-cameras&category=integration).

Or from the folder of your Home Assistant configuration:

```sh
rm -rf custom_components/easy_cameras
curl -L https://github.com/KelianS/ha-easy-cameras/archive/main.tar.gz |
  tar xz --strip-components=1 ha-easy-cameras-main/custom_components/easy_cameras
```

Restart Home Assistant, then go to **Settings > Devices & services > Add integration** and pick
**Easy Cameras**.

The **Cameras** page is yours to add, once: reload Home Assistant in your browser, then
**Settings > Dashboards > Add dashboard**, pick **Easy Cameras**, then **Create**. It follows your
cameras from then on.

On a dashboard of your own, add the **Easy Cameras** card. If the camera turns only with buttons that
Easy Cameras does not know, name them in its code editor:

```yaml
type: custom:easy-cameras-camera
entity: camera.garage
turn:
  left: button.garage_left
  right: button.garage_right
```

To update: the same, and a restart. Your cameras stay.

To remove it: delete your cameras and Easy Cameras where you added them, delete the **Cameras** page
in **Settings > Dashboards**, delete the folder, restart.

## Tested for real

[`specs/`](specs/) says what works. Every line of it is played on a real Home Assistant, with a real
Frigate and a simulated camera:

```sh
docker compose -f bench/compose.yml up --build --exit-code-from tests
```

## Privacy

Easy Cameras talks to your cameras over your own network. It gives a camera's address and password to
your own Frigate, if you use one, and sends no image, password or usage data anywhere else.

## Where it comes from

Easy Cameras follows [Vyzio](https://github.com/KelianS/vyzio), a standalone app with the same goal,
if you are curious.

## License

[Apache 2.0](LICENSE). This project is not affiliated with Home Assistant, Frigate or any camera
maker.
