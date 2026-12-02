#!/usr/bin/env python3
"""random insult gen. peak energy, zero malice."""

import random
import sys

ADJECTIVES = [
    "lint-covered", "mystery-meat", "crusty", "damp", "wobbly",
    "unlicensed", "recycled", "overcooked", "soggy", "glitchy",
    "half-baked", "dusty", "flimsy", "lukewarm", "squishy",
    "defective", "bootleg", "stale", "tangled", "slightly-wet"
]

NOUNS = [
    "toaster", "sock", "spoon", "potato", "cable",
    "remote", "napkin", "mousepad", "keycap", "lightbulb",
    "stapler", "mug", "sponge", "cord", "eraser",
    "flashlight", "binder", "coaster", "plug", "shoe"
]

VERBS = [
    "mishandles", "misunderstands", "misplaces", "misaligns",
    "misfires", "mispronounces", "misallocates", "misbehaves"
]

SUFFIXES = [
    "with extra steps", "in 4k", "on a good day", "probably",
    "according to my aunt", "with confidence", "by accident"
]


def insult():
    return (
        f"you {random.choice(ADJECTIVES)} {random.choice(NOUNS)} "
        f"{random.choice(VERBS)} {random.choice(SUFFIXES)}"
    )


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    for _ in range(count):
        print(insult())


if __name__ == "__main__":
    main()
