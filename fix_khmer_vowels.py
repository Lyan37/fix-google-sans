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


CLONES = {
    "ooSignkhmer": "ooSignkhmer.full",  # ោ (U+17C4) → clone
    "uni17C5": "uni17C5.full",          # ៅ (U+17C5) → clone
}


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
        if "GDEF" in font and font["GDEF"].table.GlyphClassDef:
            class_defs = font["GDEF"].table.GlyphClassDef.classDefs
            if clone_from in class_defs:
                class_defs[name] = class_defs[clone_from]
    else:
        empty = Glyph()
        empty.numberOfContours = 0
        glyf.glyphs[name] = empty
        font["hmtx"].metrics[name] = (0, 0)


def _extend_coverage(cov, clones):
    """Add clone glyph(s) to a Coverage table wherever their originals appear."""
    if cov is None or not hasattr(cov, "glyphs"):
        return 0
    added = 0
    for orig, clone in clones.items():
        if orig in cov.glyphs and clone not in cov.glyphs:
            cov.glyphs.append(clone)
            added += 1
    return added


def _extend_class_def(class_def, clones):
    """Copy ClassDef entries from original glyphs to their clones."""
    if class_def is None or not hasattr(class_def, "classDefs"):
        return 0
    added = 0
    for orig, clone in clones.items():
        if orig in class_def.classDefs and clone not in class_def.classDefs:
            class_def.classDefs[clone] = class_def.classDefs[orig]
            added += 1
    return added


def _propagate_clones_in_gsub(gsub_table, clones, skip_lookup_idx):
    """
    Update downstream GSUB lookups so that cloned glyphs participate in all
    rules (psts, abvs, clig, ligatures, etc.) that originally matched the
    uncloned vowels.

    Without this:
    - psts (ooSignkhmer -> uni17B6) never fires on ooSignkhmer.full
    - abvs (រ៉ោ / វ៉ោ context) never matches ooSignkhmer.full
    - clig (consonant + ា/ៅ ligatures, e.g. បា/បោ/បោះ/បៅ) never matches
      ooSignkhmer.full or uni17C5.full, causing បោះ to render as េ+ប+ា+ះ
      (visually identical to ហោះ).
    """
    stats = {"single": 0, "multiple": 0, "ligature": 0, "context": 0}

    for li, lkp in enumerate(gsub_table.LookupList.Lookup):
        if li == skip_lookup_idx:
            continue
        for st in lkp.SubTable:
            real = st.ExtSubTable if lkp.LookupType == 7 else st
            ltype = real.LookupType if lkp.LookupType == 7 else lkp.LookupType

            if ltype == 1:  # SingleSubst
                for orig, clone in clones.items():
                    if orig in real.mapping and clone not in real.mapping:
                        # Avoid propagating if this is an already-existing ccmp clone lookup
                        if real.mapping[orig] == clone:
                            continue
                        real.mapping[clone] = real.mapping[orig]
                        stats["single"] += 1

            elif ltype == 2:  # MultipleSubst
                for orig, clone in clones.items():
                    if orig in real.mapping and clone not in real.mapping:
                        real.mapping[clone] = list(real.mapping[orig])
                        stats["multiple"] += 1

            elif ltype == 4:  # LigatureSubst
                for first, ligs in list(real.ligatures.items()):
                    existing_keys = {(tuple(l.Component), l.LigGlyph) for l in ligs}
                    new_ligs = []
                    for lig in ligs:
                        for orig, clone in clones.items():
                            if orig in lig.Component:
                                new_comp = [clone if g == orig else g for g in lig.Component]
                                key = (tuple(new_comp), lig.LigGlyph)
                                if key not in existing_keys:
                                    new_lig = otTables.Ligature()
                                    new_lig.Component = new_comp
                                    new_lig.CompCount = len(new_comp) + 1
                                    new_lig.LigGlyph = lig.LigGlyph
                                    new_ligs.append(new_lig)
                                    existing_keys.add(key)
                                    stats["ligature"] += 1
                    ligs.extend(new_ligs)
                    if first in clones and clones[first] not in real.ligatures:
                        real.ligatures[clones[first]] = copy.deepcopy(ligs)
                        stats["ligature"] += len(ligs)

            elif ltype in (5, 6):  # ContextSubst / ChainContextSubst
                for attr in ("Coverage", "BacktrackCoverage", "InputCoverage", "LookAheadCoverage"):
                    val = getattr(real, attr, None)
                    if isinstance(val, list):
                        for cov in val:
                            stats["context"] += _extend_coverage(cov, clones)
                    elif val is not None:
                        stats["context"] += _extend_coverage(val, clones)
                for attr in ("ClassDef", "BacktrackClassDef", "InputClassDef", "LookAheadClassDef"):
                    stats["context"] += _extend_class_def(getattr(real, attr, None), clones)

    return stats


def _find_existing_ccmp_clone_lookup(gsub_table, clones):
    """Return lookup index if a khmr ccmp lookup already performs the clone mapping."""
    for sr in gsub_table.ScriptList.ScriptRecord:
        if sr.ScriptTag == "khmr" and sr.Script.DefaultLangSys:
            for fi in sr.Script.DefaultLangSys.FeatureIndex:
                feat = gsub_table.FeatureList.FeatureRecord[fi]
                if feat.FeatureTag == "ccmp":
                    for li in feat.Feature.LookupListIndex:
                        lkp = gsub_table.LookupList.Lookup[li]
                        if lkp.LookupType == 1:
                            for st in lkp.SubTable:
                                if all(st.mapping.get(k) == v for k, v in clones.items()):
                                    return li
    return None


def fix_font(input_path, output_path):
    print(f"\nProcessing: {input_path}")
    font = TTFont(input_path)
    gsub = font["GSUB"]

    # Step 1: Clone the two broken vowel glyphs
    # ooSignkhmer = font's glyph name for ោ (U+17C4)
    # uni17C5 = font's glyph name for ៅ (U+17C5)
    print("  [1] Cloning broken vowel glyphs...")
    for orig, clone in CLONES.items():
        _create_glyph(font, clone, orig)

    # Step 2: ccmp SingleSubst — replace broken vowels with clones
    # CoreText won't decompose the clones (different glyph IDs)
    print("  [2] Ensuring ccmp substitution...")
    lookup_idx = _find_existing_ccmp_clone_lookup(gsub.table, CLONES)
    if lookup_idx is not None:
        print(f"    Existing ccmp lookup {lookup_idx} found (reusing)")
    else:
        single_sub = otTables.SingleSubst()
        single_sub.mapping = dict(CLONES)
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

    # Step 3: Propagate clones into all downstream GSUB lookups (psts, abvs, clig, ligatures)
    print("  [3] Propagating clones into downstream GSUB lookups...")
    stats = _propagate_clones_in_gsub(gsub.table, CLONES, skip_lookup_idx=lookup_idx)
    print(
        f"    Updated rules — single: {stats['single']}, multiple: {stats['multiple']}, "
        f"ligature: {stats['ligature']}, context: {stats['context']}"
    )

    # Save
    print(f"  Saving to {output_path}...")
    font.save(output_path)
    print("  Done!")


def main():
    input_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else INPUT_DIR
    output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    font_files = sorted(input_dir.glob("GoogleSans*.ttf"))
    if not font_files:
        print(f"No font files found in {input_dir}!")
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
