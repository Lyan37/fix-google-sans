#!/usr/bin/env python3
import copy
import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables
from fontTools.ttLib.tables._g_l_y_f import Glyph

# ============================================================
# Configure these paths before running
# ============================================================
INPUT_DIR = Path.home() / "Downloads" / "Google_Sans" / "static"
OUTPUT_DIR = Path(__file__).parent / "output"
# ============================================================


def _create_glyph(font, name, clone_from=None):
    """Create a new glyph, optionally cloning from an existing one."""
    if name in font.getGlyphOrder():
        return
    order = font.getGlyphOrder() + [name]
    font.setGlyphOrder(order)
    glyf = font["glyf"]
    glyf.glyphOrder = order
    if clone_from:
        glyf.glyphs[name] = copy.deepcopy(glyf[clone_from])
        font["hmtx"].metrics[name] = font["hmtx"].metrics[clone_from]
    else:
        empty = Glyph()
        empty.numberOfContours = 0
        glyf.glyphs[name] = empty
        font["hmtx"].metrics[name] = (0, 0)


def fix_font(input_path, output_path):
    print(f"\nProcessing: {input_path}")
    font = TTFont(input_path)
    gsub = font["GSUB"]

    # Step 1: Clone the two broken vowel glyphs
    # ooSignkhmer = font's glyph name for ោ (U+17C4)
    # uni17C5 = font's glyph name for ៅ (U+17C5)
    print("  [1] Cloning broken vowel glyphs...")
    _create_glyph(font, "ooSignkhmer.full", "ooSignkhmer")  # clone ោ (U+17C4)
    _create_glyph(font, "uni17C5.full", "uni17C5")          # clone ៅ (U+17C5)

    # Step 2: ccmp SingleSubst — replace broken vowels with clones
    # CoreText won't decompose the clones (different glyph IDs)
    print("  [2] Adding ccmp substitution...")
    single_sub = otTables.SingleSubst()
    single_sub.mapping = {
        "ooSignkhmer": "ooSignkhmer.full",  # ោ (U+17C4) → clone
        "uni17C5": "uni17C5.full",          # ៅ (U+17C5) → clone
    }
    lookup = otTables.Lookup()
    lookup.LookupType = 1
    lookup.LookupFlag = 0
    lookup.SubTable = [single_sub]
    lookup.SubTableCount = 1

    lookup_idx = len(gsub.table.LookupList.Lookup)
    gsub.table.LookupList.Lookup.append(lookup)
    gsub.table.LookupList.LookupCount = len(gsub.table.LookupList.Lookup)

    # Add to ccmp feature for khmr script
    for sr in gsub.table.ScriptList.ScriptRecord:
        if sr.ScriptTag == "khmr":
            if sr.Script.DefaultLangSys:
                for fi in sr.Script.DefaultLangSys.FeatureIndex:
                    feat = gsub.table.FeatureList.FeatureRecord[fi]
                    if feat.FeatureTag == "ccmp":
                        feat.Feature.LookupListIndex.append(lookup_idx)
                        feat.Feature.LookupCount = len(feat.Feature.LookupListIndex)
                        print(f"    Added ccmp lookup {lookup_idx}")
                        break

    # Save
    print(f"  Saving to {output_path}...")
    font.save(output_path)
    print("  Done!")


def main():
    input_dir = INPUT_DIR
    output_dir = OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    font_files = sorted(input_dir.glob("GoogleSans*.ttf"))
    if not font_files:
        print("No font files found!")
        sys.exit(1)

    print(f"Found {len(font_files)} font files to process")
    for f in font_files:
        out = output_dir / f.name.replace("GoogleSans", "GoogleSans-Patched")
        try:
            fix_font(str(f), str(out))
        except Exception as e:
            print(f"  ERROR: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()
