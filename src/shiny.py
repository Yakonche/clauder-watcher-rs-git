"""Is a Pokémon shiny ("chromatique")? The games' own tests, for the boxes, the team and the opponent.

- Gen 1: no shiny Pokémon.
- Gen 2 (pokecrystal engine/gfx/color.asm CheckShininess): from its DVs, a big-endian word of four 4-bit values
  (attack, defence, speed, special): defence, speed and special all 10, and the attack DV with its bit 1 set (2, 3,
  6, 7, 10, 11, 14 or 15). 1 chance in 8192.
- Gen 3 to 5 (pokeemerald src/pokemon.c IsShinyOtIdPersonality; the DS games test the same): its original trainer's
  ids (otId: the trainer id in the low 16 bits, the secret id in the high 16) and its personality value (32 bits):
  shiny when (otId high ^ otId low ^ personality high ^ personality low) < 8. 1 chance in 8192. A wild Pokémon is
  given the player's ids when it appears, so the test holds on it before it is caught (in battle, from its battle
  struct's otId and personality).
"""

SHINY_DV = 10              # Gen 2: the defence, speed and special DVs of a shiny
SHINY_ATTACK_DV_BIT = 1    # Gen 2: the attack DV's bit that must be set
SHINY_ODDS = 8             # Gen 3-5: the xor of the four halves below this


def gen2(dvs):
    """Gen 2: shiny from the DVs word (attack << 12 | defence << 8 | speed << 4 | special)."""
    attack, defence, speed, special = dvs >> 12 & 15, dvs >> 8 & 15, dvs >> 4 & 15, dvs & 15
    return defence == speed == special == SHINY_DV and bool(attack >> SHINY_ATTACK_DV_BIT & 1)


def from_ids(ot_id, personality):
    """Gen 3-5: shiny from the original trainer's ids (u32) and the personality value (u32)."""
    return (ot_id >> 16 ^ ot_id & 0xFFFF ^ personality >> 16 ^ personality & 0xFFFF) < SHINY_ODDS
