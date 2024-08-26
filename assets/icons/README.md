# Regenerate Icons

You can regenerate the icons based on `sol-mark-bordered.png` with:

```sh
convert assets/icons/sol-mark-bordered.png -define icon:auto-resize=256,128,64,48,32,16 assets/icons/appicon.ico
sips -z 512 512 assets/icons/sol-mark-bordered.png --out assets/icons/appicon512.png
sips -s format icns assets/icons/appicon512.png --out assets/icons/appicon.icns
```
