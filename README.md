# <img src='icon.png' card_color='#0058A3' width='50' height='50' style='vertical-align:bottom'/> ovos-home-plugin-dirigera

> **Concept** – an idea being tried out: built, but not yet used day to day.
> It may change a lot, or be dropped. Not in the Emkay store yet.

IKEA's [DIRIGERA](https://www.ikea.com/) hub as one brand of the one home for OpenVoiceOS, [ovos-PHAL-plugin-home](https://github.com/emkay-voice/ovos-PHAL-plugin-home): IKEA lights, outlets, blinds, air purifiers, sensors and remotes, with the rooms and scenes from the IKEA Home smart app.

Made for [Emkay](https://emkay.ai), and works on any OVOS with the home plugin.

**All in the house.** DIRIGERA needs no internet connection, and nothing here leaves the LAN: the hub is the one host the brand talks to.

## Pairing

In the control panel's page **Home**, under Brands: **Find and pair**. The house finds the hub on the network (mDNS), says *press the button on the hub now*, and keeps the token it gets – readable only by the user OVOS runs as, never in `mycroft.conf`. Without the panel:

```json
"PHAL": {
  "ovos-PHAL-plugin-home": {
    "brands": {
      "dirigera": {"host": "192.168.1.50"}
    }
  }
}
```

and send `ovos.home.brand.pair` `{"brand": "dirigera", "hub": "192.168.1.50"}`, then press the button.

## What comes along

| DIRIGERA | The home |
|---|---|
| lights | on/off, brightness, warmth and colour as the lamp can |
| outlets | on/off, with power and energy where the outlet measures them (INSPELNING) |
| blinds | by position (FYRTUR, KADRILJ, PRAKTLYSING …) |
| air purifiers | on/off and auto/low/medium/high, with PM2.5 (STARKVIND) |
| environment sensors | temperature, humidity, PM2.5, CO₂, VOC (VINDSTYRKA, ALPSTUGA) |
| door/window, motion, water sensors | readings and events: a door opened, someone moved, **water** (PARASOLL, VALLHORN, BADRING) |
| remotes | buttons: pressed, double, long (STYRBAR, RODRET, SOMRIG) |
| rooms and scenes | from the IKEA Home smart app |

## Good to know

- DIRIGERA's local API isn't documented by IKEA. It is the one the community has worked out, spoken here through the [`dirigera`](https://github.com/Leggin/dirigera) library. A firmware update could change it.
- **Tested** against JSON as dumped from real hubs, not yet against a hub of our own. If you have a DIRIGERA, reports are very welcome in the issues – especially about blinds (which way is up) and remotes.

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.

The IKEA logo is a trademark of Inter IKEA Systems B.V. It is shown only to say what this plugin works with, taken from [Home Assistant's brands](https://github.com/home-assistant/brands); this plugin is not made or endorsed by them.
