"""Pokérus, from the byte the games keep in each Pokémon (Gen 2 to 5).

The byte (pokecrystal box_struct MON_PKRUS; pokeemerald PokemonSubstruct3.pokerus; pokeplatinum block D
MON_DATA_POKERUS): the strain in the high 4 bits, the days left in the low 4 bits.
- 0: never had it;
- days left > 0: infected. The days go down when the game's clock passes midnight, only for the team's Pokémon (a
  Pokémon in a PC box keeps its days: the way to keep a carrier). It spreads after battles to the team's neighbours;
- a strain and no days left: cured. It cannot catch it again and keeps the effect.
The effect, infected or cured: the effort points (EVs) a battle gives are doubled. Nothing harmful; a Pokémon Center
does not remove it (its nurse says the first time a team has it). The summary page writes "POKéRUS" / "PKRS" while
infected; from Gen 3 a small smiling face once cured. The window's team cards show the same ("pokerus": the state).
"""
DAYS_MASK = 0x0F   # the low 4 bits: days left
STRAIN_SHIFT = 4   # the high 4 bits: the strain


def state(byte):
    """"infected", "cured" or None (never had it) from a Pokémon's Pokérus byte (None when it is not read)."""
    if not byte:
        return None
    return "infected" if byte & DAYS_MASK else "cured"
