"""Tolkningen av modellens fil-block (generate.parse_files).

Bakgrund (modellprovet på testservern, 2026-12-11): Gemma 4 stängde ofta en fil med </boltArtifact>
i stället för </boltAction>. Med krav på </boltAction> försvann sista filen (App.jsx) och ett
ostängt package.json slukade nästa fil — 16 av 22 byggen föll trots att all kod fanns i svaret.
"""
from app import generate


def _fil(path, innehall, slut="</boltAction>"):
    return f'<boltAction type="file" filePath="{path}">\n{innehall}{slut}'


def test_vanliga_block():
    text = ('<boltArtifact id="app" title="App">' + _fil("package.json", "{}") +
            _fil("src/App.jsx", "export default 1") + "</boltArtifact>")
    assert generate.parse_files(text) == [
        {"path": "package.json", "content": "{}"},
        {"path": "src/App.jsx", "content": "export default 1"},
    ]


def test_sista_filen_stangd_med_artefakten():
    text = ('<boltArtifact id="app" title="App">' + _fil("package.json", "{}") +
            _fil("src/App.jsx", "export default 1\n", slut="</boltArtifact>\n\nKlart!"))
    filer = {f["path"]: f["content"] for f in generate.parse_files(text)}
    assert filer == {"package.json": "{}", "src/App.jsx": "export default 1\n"}


def test_ostangd_fil_slukar_inte_nasta():
    text = (_fil("package.json", '{"name": "x"}\n', slut="") +
            _fil("src/index.css", "body{}\n", slut="</boltArtifact>\n") +
            _fil("src/App.jsx", "export default 1\n", slut="</boltArtifact>"))
    filer = {f["path"]: f["content"] for f in generate.parse_files(text)}
    assert filer == {"package.json": '{"name": "x"}\n', "src/index.css": "body{}\n",
                     "src/App.jsx": "export default 1\n"}


def test_skal_block_efter_ostangd_fil_hor_inte_till_filen():
    text = _fil("src/App.jsx", "x\n", slut="") + '<boltAction type="shell">npm i</boltAction>'
    assert generate.parse_files(text) == [{"path": "src/App.jsx", "content": "x\n"}]


def test_avhugget_svar_ger_ingen_halv_fil():
    text = _fil("package.json", "{}") + _fil("src/App.jsx", "export default function App() {", slut="")
    assert generate.parse_files(text) == [{"path": "package.json", "content": "{}"}]


# ---- Markdown-reserven (modellprovet 2026-12-11) ---------------------------------------
from app.generate import parse_files as _pf

_MD_PROJEKT = (
    "Här är appen.\n\n```jsx\n// src/App.jsx\nexport default function App(){return <div/>;}\n```\n\n"
    "```jsx\n// src/App.css\n.a{color:red}\n```\n\n"
    "```jsx\n// src/main.jsx\nimport App from './App';\n```\n\n"
    "```html\n<!-- index.html -->\n<!doctype html><html><body><div id=\"root\"></div></body></html>\n```\n\n"
    "```json\n{\n  \"name\": \"x\",\n  \"dependencies\": {\"react\": \"^18.3.1\"}\n}\n```\n"
)


def test_markdown_projekt_blir_filer():
    filer = {f["path"]: f["content"] for f in _pf(_MD_PROJEKT)}
    assert set(filer) == {"src/App.jsx", "src/App.css", "src/main.jsx", "index.html", "package.json"}
    assert filer["src/App.css"] == ".a{color:red}\n"          # sökvägskommentaren tas bort
    assert filer["index.html"].startswith("<!doctype html>")
    assert '"dependencies"' in filer["package.json"]


def test_markdown_kodsnutt_blir_ingen_fil():
    svar = "Så här kan du göra:\n\n```jsx\n// src/App.jsx\nconst x = 1;\n```\n\nVill du att jag ändrar?"
    assert _pf(svar) == []


def test_markdown_anvands_inte_nar_boltaction_finns():
    svar = '<boltAction type="file" filePath="src/App.jsx">x</boltAction>\n' + _MD_PROJEKT
    assert [f["path"] for f in _pf(svar)] == ["src/App.jsx"]
