# Home Inventory

An app for Home Assistant OS that keeps track of what a household owns.

- **Clothes**: photos, outfit ideas, laundry and a shopping list.
- **Storage**: rooms, boxes, what is in them and printable labels.
- **Food** is planned.

To install, add this repository's address in Home Assistant under **Settings > Apps > Install app > Repositories**. See the [setup steps](home_inventory/DOCS.md).

Photos, belongings and settings stay on your Home Assistant device. Never add passwords, API keys or backups to this repository.

Background removal uses the "silueta" version of [U-2-Net](https://github.com/xuebinqin/U-2-Net) (Apache 2.0), downloaded from [rembg](https://github.com/danielgatis/rembg) during installation. The label scanner uses [jsQR](https://github.com/cozmo/jsQR) (Apache 2.0). Its licence is in `home_inventory/static`.
