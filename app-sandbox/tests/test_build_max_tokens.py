"""Svarstaket vid bygge är modellberoende.

Bakgrund (2026-10-14/15, app-0d69934d): en App.tsx på 56k tecken rymdes inte i 16k
tokens. Svaret höggs av mitt i filen, inget fil-block blev komplett och ändringen
försvann tyst — sju körningar i rad. Molnmodellerna ska ha plats för en vuxen app.
"""
from app import generate


def test_molnmodellerna_far_plats_for_en_stor_fil():
    # 56k tecken ≈ 16k tokens — taket måste ligga klart över det, med marginal för
    # gpt-5.5:s resonemang som dras från samma budget.
    assert generate.build_max_tokens("formai-cloud") >= 32768
    assert generate.build_max_tokens("formai-frontier") >= 32768


def test_lokala_modellen_behaller_sitt_tak():
    # 65k-fönstret delas med prompten — ett högre tak här tränger ut användarinnehållet.
    assert generate.build_max_tokens("formai-coder") == generate.BUILD_MAX_TOKENS


def test_okand_modell_far_det_sakra_taket():
    assert generate.build_max_tokens("nagot-nytt") == generate.BUILD_MAX_TOKENS
    assert generate.build_max_tokens("") == generate.BUILD_MAX_TOKENS


def test_avhuggen_fil_raknas_inte_som_fil():
    # Ett fil-block som aldrig stängs får inte bli en halv fil i bygget.
    text = ('<boltArtifact id="app" title="x">'
            '<boltAction type="file" filePath="src/App.tsx">export default function App() {')
    assert generate.parse_files(text) == []
