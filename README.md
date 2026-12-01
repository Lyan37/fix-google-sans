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

iOS CoreText's Khmer shaper internally decomposes the vowel glyphs for ោ (U+17C4) and ៅ (U+17C5) into left + right components. The left-part glyph it generates renders as tofu.

The working vowels for ៀ (U+17C0) and ឿ (U+17BF) are not decomposed by CoreText — they already contain both visual parts in a single glyph outline.

On HarfBuzz (Android/web/desktop), the decomposition is handled correctly by the shaping engine, so there is no issue.

## The Fix

**Bypass CoreText's broken decomposition** by substituting the two problematic glyphs with clones via the `ccmp` (Composition/Decomposition) OpenType feature.

1. Clone the glyph for ោ (U+17C4) → `.full` variant (identical glyph data, different glyph ID)
2. Clone the glyph for ៅ (U+17C5) → `.full` variant (identical glyph data, different glyph ID)
3. Add a `ccmp` SingleSubst rule for the Khmer script:
   - ោ (U+17C4) glyph → `.full` clone
   - ៅ (U+17C5) glyph → `.full` clone

CoreText does not recognize the `.full` clones as two-part vowels (they have different glyph IDs), so it skips the internal decomposition entirely. The rest of the OpenType shaping pipeline (`psts`, `clig`, etc.) processes the clones identically to the originals since they have the same glyph data.

## Usage

```bash
# Requires Python 3 + fonttools
pip install fonttools
```

Edit the paths at the top of `fix_khmer_vowels.py`:

```python
INPUT_DIR = Path.home() / "Downloads" / "Google_Sans" / "static"
OUTPUT_DIR = Path(__file__).parent / "output"
```

Then run:

```bash
python fix_khmer_vowels.py
```

## Buy me a coffee?

<img src="qr.png" alt="ABA KHQR" width="240" />

https://pay.ababank.com/oRF8/6jnel5nw
