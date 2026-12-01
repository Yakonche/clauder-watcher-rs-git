# rom/

Put your own ROM dumps here (none are distributed). Any file name works: Game Boy and Game Boy Advance ROMs are
recognised by their SHA-1, else by their header; Nintendo DS ROMs by their game code.

| console | games | versions |
|---|---|---|
| Game Boy | Red, Blue, Yellow | US / Europe, French |
| Game Boy | Green | Japanese 1.0 / 1.1 |
| Game Boy Color | Gold, Silver, Crystal | US (Crystal 1.1), French |
| Game Boy Advance | Ruby, Sapphire, Emerald | US, French |
| Game Boy Advance | FireRed / LeafGreen | US FireRed, French FireRed and LeafGreen |
| Game Boy Advance | Ultra Violet | FireRed romhack 1.21 |
| Game Boy Advance | Mystery Dungeon: Red Rescue Team | Europe |
| Nintendo DS | Diamond, Pearl, Platinum | US, French |
| Nintendo DS | HeartGold, SoulSilver | US, French |
| Nintendo DS | Black, White, Black 2, White 2 | English, French |
| Nintendo DS | Mystery Dungeon: Explorers of Sky | Europe |

Box art for the game menu goes next to each ROM with the same name: `<rom name>.png`, else `.jpg`, else `.jpeg`.
Missing ones are fetched (or drawn) in the background; see `runtime/covers.log`.
Game Boy and Game Boy Advance battery saves (`.sav`, `.ram`) are written here too; a DS game's cartridge save is
in `states/<game>/battery/`.
