"""Check every distributed face, its layout cases and the variable contours."""
import json
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory

from fontTools.misc.roundTools import otRound
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from build import FAMILY, GLYPH, OUT, PAIR_WIDTH, SOURCES, VERSION, strokes


def shape(path, text, *options):
    return json.loads(check_output(["hb-shape", "--output-format=json", *options, path, text]))


def glyphs(path, text, *options):
    return [item["g"] for item in shape(path, text, *options)]


def outline(font, name):
    gs = font.getGlyphSet()
    pen = RecordingPen()
    gs[name].draw(pen)
    return pen.value


def verify_menu_names(font):
    names = font["name"]
    assert names.getDebugName(5) == "Version " + VERSION
    ids = {1, 2, 4, 16, 17}
    if "fvar" in font:
        ids.update(instance.subfamilyNameID for instance in font["fvar"].instances)
        stat = font["STAT"].table
        ids.update(axis.AxisNameID for axis in stat.DesignAxisRecord.Axis)
        ids.update(value.ValueNameID for value in stat.AxisValueArray.AxisValue)
    for name_id in ids:
        english = names.getName(name_id, 3, 1, 0x409)
        german = names.getName(name_id, 3, 1, 0x407)
        assert english and german and english.toUnicode() == german.toUnicode(), name_id


def verify_face(path, original, temp):
    font = TTFont(path)
    source = TTFont(original)
    assert font.getBestCmap() == source.getBestCmap()
    assert font.getGlyphOrder() == [*source.getGlyphOrder(), GLYPH]
    assert outline(font, "slash") == outline(source, "slash")
    web = TTFont(OUT / "woff2" / (path.stem + ".woff2"))
    verify_menu_names(font)
    verify_menu_names(web)
    for face in (font, web):
        family = FAMILY + {3: " Condensed", 5: "", 7: " Expanded"}[source["OS/2"].usWidthClass]
        assert face["name"].getDebugName(16) == family
        if "CFF " in face:
            assert face["CFF "].cff.topDictIndex[0].FamilyName == family.replace("ÜBERSCHRIFTEN", "Ueberschriften")
            style = source["name"].getDebugName(17) or source["name"].getDebugName(2)
            assert face["name"].getDebugName(17) == style
            assert face["name"].getDebugName(4) == f"{family} {style}"
    web.flavor = None
    restored = temp / ("restored" + path.suffix)
    web.save(restored)
    for p in (path, restored):
        for engine in ("ot", "coretext"):
            shaper = "--shapers=" + engine
            assert glyphs(p, "//", shaper) == [GLYPH]
            assert glyphs(p, "//", shaper, "--features=liga=0") == ["slash", "slash"]
            assert glyphs(p, "/", shaper) == ["slash"]
            assert glyphs(p, "A/B", shaper) == glyphs(original, "A/B", shaper)
            for text in ("Nr. 8", "Nr. 942", "ÜBERSCHRIFTEN", "fi"):
                assert shape(p, text, shaper) == shape(original, text, shaper)
            for text in ("TEXT //", "ÜBERSCHRIFTEN //", "ТЕКСТ //"):
                assert glyphs(p, text, shaper)[-1] == GLYPH
                assert glyphs(p, text, shaper, "--features=liga=0")[-2:] == ["slash", "slash"]
        assert shape(p, "//")[0]["ax"] == font["hmtx"][GLYPH][0]
    return font["name"].getDebugName(6)


def verify_variations(path):
    font = TTFont(path)
    locations = [i.coordinates for i in font["fvar"].instances]
    assert len(locations) == 42
    locations.extend(({"wdth":88, "wght":625, "slnt":-5}, {"wdth":119,"wght":830,"slnt":-9}))
    for loc in locations:
        instance = instantiateVariableFont(font, loc)
        expected = RecordingPen()
        strokes(instance, expected)
        actual = outline(instance, GLYPH)
        assert len(expected.value) == len(actual)
        for (op1, pts1), (op2, pts2) in zip(expected.value, actual):
            assert op1 == op2
            for a, b in zip(pts1, pts2):
                assert max(abs(v-w) for v,w in zip(a,b)) <= 3, (loc,a,b)
        expected_width = otRound(instance["hmtx"]["slash"][0] * PAIR_WIDTH)
        axes = "--variations=" + ",".join(f"{k}={v}" for k,v in loc.items())
        for engine in ("ot", "coretext"):
            shaped, = shape(path, "//", axes, "--shapers=" + engine)
            assert shaped["g"] == GLYPH and abs(shaped["ax"] - expected_width) <= 3, (loc,shaped)


def main():
    paths = sorted((OUT / "otf").glob("*.otf"))
    assert len(paths) == 42
    assert len(list((OUT / "woff2").glob("*.woff2"))) == 43
    by_name = {p.stem:p for p in (SOURCES / "otf").rglob("*.otf")}
    names = set()
    families = {}
    with TemporaryDirectory() as folder:
        for path in paths:
            menu = TTFont(path)["name"]
            ps = menu.getDebugName(6)
            families.setdefault(menu.getDebugName(16), set()).add(menu.getDebugName(17))
            names.add(verify_face(path, by_name[ps.replace("Ueberschriften","DINish")], Path(folder)))
        variable = OUT / "ttf/ueberschriften-variable.ttf"
        verify_face(variable, next((SOURCES / "ttf/variable").glob("*.ttf")), Path(folder))
        verify_variations(variable)
    assert len(names) == 42
    assert set(families) == {FAMILY, FAMILY + " Condensed", FAMILY + " Expanded"}
    assert all(len(styles) == 14 and styles == families[FAMILY] for styles in families.values())
    print("42 OTFs, 43 WOFF2s and the variable TTF passed.")


if __name__ == "__main__":
    main()
