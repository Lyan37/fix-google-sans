# Fix Google Sans Khmer Two-Part Vowel Rendering on iOS

> This script was written with the help of Claude Code. It has been tested on iOS and Android.

## The Problem

Google Sans renders Khmer two-part vowels **ោ** (U+17C4) and **ៅ** (U+17C5) incorrectly on iOS. A tofu box (□) appears where the left part (េ) should be.

| Before                | After               |
| --------------------- | ------------------- |
| ![Before](before.png) | ![After](after.png) |

```
Expected:  នោ  (េ + ន + ា)
iOS shows: □នា  (tofu + ន + ា)
```

Other two-part vowels like **ៀ** (U+17C0) and **ឿ** (U+17BF) render correctly on iOS.

## Root Cause

On iOS, CoreText's Khmer shaper decomposes two-part vowels **ោ** (U+17C4) and **ៅ** (U+17C5) into left (`េ`) and right components. When an OpenType `LigatureSubst` lookup merges a base consonant with the right half of a split vowel, it corrupts CoreText's split-vowel tracking and turns the left half (`េ`) into tofu (`□`).

The working vowels **ៀ** (U+17C0) and **ឿ** (U+17BF) do not trigger this issue. On HarfBuzz (Android/web/desktop), shaping is handled correctly without any problem.

## The Fix

**Bypass `LigatureSubst` on the split vowels** using glyph clones, then restore all joined consonant + vowel forms with non-ligature contextual substitutions (preserving 1-to-1 glyph count so CoreText never loses track of `េ`):

1. **Clone vowel glyphs & add an empty helper glyph**:
   - Clone `ooSignkhmer` (ោ, U+17C4) → `ooSignkhmer.full`
   - Clone `uni17C5` (ៅ, U+17C5) → `uni17C5.full`
   - Create a 0-width empty glyph `khmer.vowel.empty`
2. **Substitute via `ccmp`** (`khmr` script):
   - Add a `SingleSubst` lookup mapping `ooSignkhmer` → `ooSignkhmer.full` and `uni17C5` → `uni17C5.full` so they bypass `psts` / `LigatureSubst`.
3. **Preserve `abvs` contextual rules**:
   - Extend `abvs` lookahead coverage to also match `ooSignkhmer.full` so above-base mark forms (e.g. រ៉ោ, វ៉ោ) continue to work.
4. **Restore consonant + ោ/ៅ ligature forms via `clig` (without `LigatureSubst`)**:
   - Read the font's existing consonant + ា and consonant + ៅ ligature mappings and reproduce them using two `ChainContextSubst` + `SingleSubst` passes (`IgnoreMarks`):
     - **Pass 1**: Replace a consonant before `ooSignkhmer.full` / `uni17C5.full` with its joined consonant+vowel glyph (preserving forms like បោ, បោះ, បៅ, etc.).
     - **Pass 2**: Replace the trailing `ooSignkhmer.full` / `uni17C5.full` after the joined glyph with `khmer.vowel.empty`.

## Usage

```bash
# Requires Python 3 + fonttools
pip install fonttools
```

Edit the default paths at the top of `fix_khmer_vowels.py`:

```python
INPUT_DIR = Path.home() / "Downloads" / "Google_Sans" / "static"
OUTPUT_DIR = Path(__file__).parent / "output"
```

Then run (or pass custom input/output directories as arguments):

```bash
python fix_khmer_vowels.py
# or
python fix_khmer_vowels.py /path/to/Google_Sans/static /path/to/output
```

Patched fonts are saved as `GoogleSans-Patched*.ttf` in the output directory.

## Buy me a coffee?

<img src="qr.png" alt="ABA KHQR" width="240" />
