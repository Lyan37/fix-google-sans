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
EMPTY_GLYPH = "khmer.vowel.empty"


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


def _make_coverage(font, glyphs):
    cov = otTables.Coverage()
    cov.glyphs = sorted(set(glyphs), key=font.getGlyphID)
    return cov


def _make_single_subst_lookup(mapping, lookup_flag=0):
    sub = otTables.SingleSubst()
    sub.mapping = dict(mapping)
    lkp = otTables.Lookup()
    lkp.LookupType = 1
    lkp.LookupFlag = lookup_flag
    lkp.SubTable = [sub]
    lkp.SubTableCount = 1
    return lkp


def _make_chain_ctx_subtable(font, bt_lists, inp_lists, la_lists, subst_lookup_idx):
    st = otTables.ChainContextSubst()
    st.Format = 3
    st.BacktrackCoverage = [_make_coverage(font, g) for g in bt_lists]
    st.BacktrackGlyphCount = len(st.BacktrackCoverage)
    st.InputCoverage = [_make_coverage(font, g) for g in inp_lists]
    st.InputGlyphCount = len(st.InputCoverage)
    st.LookAheadCoverage = [_make_coverage(font, g) for g in la_lists]
    st.LookAheadGlyphCount = len(st.LookAheadCoverage)
    rec = otTables.SubstLookupRecord()
    rec.SequenceIndex = 0
    rec.LookupListIndex = subst_lookup_idx
    st.SubstLookupRecord = [rec]
    st.SubstCount = 1
    return st


def _extract_vowel_ligature_maps(gsub_table):
    """
    Read the existing Khmer consonant + ា (uni17B6) and consonant + ៅ (uni17C5)
    ligature mappings from the font's GSUB LigatureSubst tables.

    Returns (aa_map, au_map) where:
      aa_map: {consonant_glyph: consonant_aa_ligature_glyph}
      au_map: {consonant_glyph: consonant_au_ligature_glyph}
    """
    aa_map = {}
    au_map = {}
    for lkp in gsub_table.LookupList.Lookup:
        for st in lkp.SubTable:
            real = st.ExtSubTable if lkp.LookupType == 7 else st
            ltype = real.LookupType if lkp.LookupType == 7 else lkp.LookupType
            if ltype != 4:
                continue
            for first, ligs in real.ligatures.items():
                for lig in ligs:
                    if lig.Component == ["uni17B6"]:
                        aa_map[first] = lig.LigGlyph
                    elif lig.Component == ["uni17C5"]:
                        au_map[first] = lig.LigGlyph
    return aa_map, au_map


def _extend_abvs_oo_context(gsub_table):
    """
    Allow abvs contextual rules (e.g. រ៉ោ / វ៉ោ -> uni17C9.roLiga) to match
    ooSignkhmer.full in their lookahead coverage. This is a SingleSubst on
    the mark glyph, not a ligature, so it is safe on iOS CoreText.
    """
    updated = 0
    for sr in gsub_table.ScriptList.ScriptRecord:
        if sr.ScriptTag != "khmr" or not sr.Script.DefaultLangSys:
            continue
        for fi in sr.Script.DefaultLangSys.FeatureIndex:
            feat = gsub_table.FeatureList.FeatureRecord[fi]
            if feat.FeatureTag != "abvs":
                continue
            for li in feat.Feature.LookupListIndex:
                lkp = gsub_table.LookupList.Lookup[li]
                if lkp.LookupType != 6:
                    continue
                for st in lkp.SubTable:
                    for cov in getattr(st, "LookAheadCoverage", []) or []:
                        if "ooSignkhmer" in cov.glyphs and "ooSignkhmer.full" not in cov.glyphs:
                            cov.glyphs.append("ooSignkhmer.full")
                            updated += 1
    return updated


def _add_non_ligature_clig_rules(font, gsub_table, aa_map, au_map):
    """
    Reproduce all consonant + ោ (ooSignkhmer.full) and consonant + ៅ (uni17C5.full)
    ligature forms WITHOUT using LigatureSubst.

    Why: On iOS CoreText, any LigatureSubst that merges a base consonant with
    the right half of a split vowel (ោ U+17C4 / ៅ U+17C5) corrupts CoreText's
    split-vowel tracking and turns the left half (េ) into tofu (□).

    Instead, we use two ChainContextSubst + SingleSubst passes (1-to-1 glyph
    count preserved, no ligature merge):
      Pass 1 (IgnoreMarks): consonant before ooSignkhmer.full -> consonant+ា glyph
                            consonant before uni17C5.full     -> consonant+ៅ glyph
      Pass 2 (IgnoreMarks): ooSignkhmer.full after consonant+ា -> khmer.vowel.empty
                            uni17C5.full     after consonant+ៅ -> khmer.vowel.empty
    """
    lookups = gsub_table.LookupList.Lookup

    # Helper SingleSubst lookups (referenced by ChainContextSubst, not in FeatureList)
    aa_sub_idx = len(lookups)
    lookups.append(_make_single_subst_lookup(aa_map, lookup_flag=0))

    au_sub_idx = len(lookups)
    lookups.append(_make_single_subst_lookup(au_map, lookup_flag=0))

    hide_sub_idx = len(lookups)
    lookups.append(
        _make_single_subst_lookup(
            {"ooSignkhmer.full": EMPTY_GLYPH, "uni17C5.full": EMPTY_GLYPH},
            lookup_flag=0,
        )
    )

    # Pass 1: Replace consonant with its joined consonant+vowel glyph
    pass1 = otTables.Lookup()
    pass1.LookupType = 6
    pass1.LookupFlag = 0x0008  # IgnoreMarks (skips ៉, ៊, below-base coengs, etc.)
    pass1.SubTable = [
        _make_chain_ctx_subtable(font, [], [aa_map.keys()], [["ooSignkhmer.full"]], aa_sub_idx),
        _make_chain_ctx_subtable(font, [], [au_map.keys()], [["uni17C5.full"]], au_sub_idx),
    ]
    pass1.SubTableCount = len(pass1.SubTable)
    pass1_idx = len(lookups)
    lookups.append(pass1)

    # Pass 2: Replace the now-redundant trailing vowel glyph with a 0-width empty glyph
    pass2 = otTables.Lookup()
    pass2.LookupType = 6
    pass2.LookupFlag = 0x0008  # IgnoreMarks
    pass2.SubTable = [
        _make_chain_ctx_subtable(font, [set(aa_map.values())], [["ooSignkhmer.full"]], [], hide_sub_idx),
        _make_chain_ctx_subtable(font, [set(au_map.values())], [["uni17C5.full"]], [], hide_sub_idx),
    ]
    pass2.SubTableCount = len(pass2.SubTable)
    pass2_idx = len(lookups)
    lookups.append(pass2)

    gsub_table.LookupList.LookupCount = len(lookups)

    # Append Pass 1 & Pass 2 to khmr clig feature
    for sr in gsub_table.ScriptList.ScriptRecord:
        if sr.ScriptTag == "khmr" and sr.Script.DefaultLangSys:
            for fi in sr.Script.DefaultLangSys.FeatureIndex:
                feat = gsub_table.FeatureList.FeatureRecord[fi]
                if feat.FeatureTag == "clig":
                    feat.Feature.LookupListIndex.extend([pass1_idx, pass2_idx])
                    feat.Feature.LookupCount = len(feat.Feature.LookupListIndex)
                    return pass1_idx, pass2_idx

    return None, None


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


def _has_non_ligature_clig_rules(gsub_table):
    """Check if Pass 2 (EMPTY_GLYPH substitution) is already present."""
    for lkp in gsub_table.LookupList.Lookup:
        if lkp.LookupType == 1:
            for st in lkp.SubTable:
                if st.mapping.get("ooSignkhmer.full") == EMPTY_GLYPH:
                    return True
    return False


def fix_font(input_path, output_path):
    print(f"\nProcessing: {input_path}")
    font = TTFont(input_path)
    gsub = font["GSUB"]

    # Step 1: Clone the two broken vowel glyphs + create 0-width empty glyph
    # ooSignkhmer = font's glyph name for ោ (U+17C4)
    # uni17C5 = font's glyph name for ៅ (U+17C5)
    print("  [1] Cloning broken vowel glyphs & creating empty helper glyph...")
    for orig, clone in CLONES.items():
        _create_glyph(font, clone, orig)
    _create_glyph(font, EMPTY_GLYPH, clone_from=None)

    # Step 2: ccmp SingleSubst — replace broken vowels with clones
    # Keeps them out of psts & LigatureSubst so iOS CoreText never corrupts េ into tofu
    print("  [2] Ensuring ccmp substitution...")
    lookup_idx = _find_existing_ccmp_clone_lookup(gsub.table, CLONES)
    if lookup_idx is not None:
        print(f"    Existing ccmp lookup {lookup_idx} found (reusing)")
    else:
        lookup = _make_single_subst_lookup(CLONES, lookup_flag=0)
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

    # Step 3: Update abvs lookahead for រ៉ោ / វ៉ោ
    abvs_updated = _extend_abvs_oo_context(gsub.table)
    print(f"  [3] Updated abvs lookahead rules: {abvs_updated}")

    # Step 4: Add non-ligature clig contextual SingleSubst rules for all 50 consonants
    # (fixes បោ/បោះ/បៅ and all other consonant+ោ/ៅ forms without triggering CoreText tofu)
    print("  [4] Adding non-ligature clig contextual SingleSubst rules...")
    if _has_non_ligature_clig_rules(gsub.table):
        print("    Already present (skipping)")
    else:
        aa_map, au_map = _extract_vowel_ligature_maps(gsub.table)
        p1, p2 = _add_non_ligature_clig_rules(font, gsub.table, aa_map, au_map)
        print(
            f"    Added clig lookups {p1} & {p2} "
            f"(consonant+ោ: {len(aa_map)}, consonant+ៅ: {len(au_map)})"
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
