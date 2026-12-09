# Item rarity colors

Use these hex values when coloring item rarity text in PersistPal guides and tools. The tier names follow the client's `ItemQuality` enum.

| Client tier | Color | Hex |
| --- | --- | --- |
| Poor | Grey | `#9E9E9E` |
| Common | White | `#FFFFFF` |
| Good | Green | `#13A300` |
| Remarkable | Blue | `#0070DE` |
| Excellent | Purple | `#A336ED` |
| Superior | Gold | `#FFD000` |

## Verification after a patch

Verified against Windows client `0.7.0.11`. In `GameAssembly.dll`, `CharacterDataInventoryItem.GetColor` and `LocalizationHelper.GetItemQualityHintInColor` both call `StaticColors.GetColorForQuality`. The `ColorManager` constructor initializes its six foreground quality fields with the same values.

For a new build, use `ItemQuality` from `global-metadata.dat` to identify the tiers. Follow `StaticColors.GetColorForQuality` to the corresponding fields and read their RGBA constants from the `StaticColors` initializer. Convert the first three channels by multiplying each by 255, rounding to the nearest integer, and writing two hex digits per channel, as the client does for colored quality hints. All six source colors have alpha 1 in the verified build.
