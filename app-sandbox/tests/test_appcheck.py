"""Enhetstester för preflight-härdningen (PLAN_studio_harden, GAP 1-3).

Offline & synkrona: testar auto-fix (källimport-deklaration), de beroende-baserade
hårda blocken (native/Expo/backend) och specifier-guarderna. Den nätverksberoende
existens-checken (_validate steg 4) testas inte här."""
import json
import os
import tempfile

from app.appcheck import (
    Report,
    _autofix,
    _blocked_dep_errors,
    _pkg_name_from_specifier,
)


def _project(pkg: dict, files: dict[str, str]) -> str:
    """Skapa ett temporärt projekt på disk; returnera src_dir."""
    d = tempfile.mkdtemp(prefix="appcheck-test-")
    with open(os.path.join(d, "package.json"), "w", encoding="utf-8") as fh:
        json.dump(pkg, fh)
    for rel, body in files.items():
        full = os.path.join(d, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(body)
    return d


# ---- GAP 1: odeklarerade allowlist-källimporter auto-deklareras -------------

def test_autofix_declares_undeclared_pdfjs():
    pkg = {"name": "pdf-app", "type": "module",
           "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"}}
    src = _project(pkg, {
        "index.html": '<div id="root"></div><script type="module" src="/src/main.jsx"></script>',
        "src/main.jsx": "import App from './App';\n",
        "src/App.jsx": "import * as pdfjsLib from 'pdfjs-dist';\nexport default function App(){return <div/>;}\n",
    })
    _autofix(src, pkg, Report())
    assert pkg["dependencies"].get("pdfjs-dist") == "^4.7.76"  # pinnad via VERSION_MAP


def test_autofix_ignores_alias_and_non_allowlist():
    pkg = {"name": "app", "type": "module", "dependencies": {"react": "^18.3.1"}}
    src = _project(pkg, {
        "index.html": '<div id="root"></div><script type="module" src="/src/main.jsx"></script>',
        "src/main.jsx": "import App from './App';\n",
        "src/App.jsx": (
            "import Foo from '@/components/Foo';\n"          # Vite-alias -> ej paket
            "import bar from 'totally-made-up-xyz-lib';\n"   # icke-allowlist -> rör ej
            "import './App.css';\n"                          # relativ -> ej paket
            "export default function App(){return <Foo/>;}\n"
        ),
    })
    _autofix(src, pkg, Report())
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert "@/components/Foo" not in deps and "@/components" not in deps
    assert "totally-made-up-xyz-lib" not in deps  # icke-allowlist auto-läggs ej


# ---- GAP 2/3: hårda block (native / Expo / backend) ------------------------

def test_blocked_native_dep():
    errs = _blocked_dep_errors({"sharp": "^0.33.0", "react": "^18.3.1"})
    assert any("native" in e.lower() and "sharp" in e for e in errs)


def test_blocked_expo_dep_direct_and_scope():
    assert any("Expo" in e for e in _blocked_dep_errors({"react-native": "*"}))
    assert any("Expo" in e for e in _blocked_dep_errors({"expo-camera": "*"}))  # scope-prefix


def test_blocked_backend_dep():
    assert any("backend" in e.lower() for e in _blocked_dep_errors({"express": "^4.19.0"}))


def test_clean_deps_not_blocked():
    assert _blocked_dep_errors({"react": "^18.3.1", "lucide-react": "^0.460.0"}) == []


# ---- specifier-guards -------------------------------------------------------

def test_pkg_name_from_specifier_guards():
    assert _pkg_name_from_specifier("pdfjs-dist/build/pdf.worker.min.mjs?url") == "pdfjs-dist"
    assert _pkg_name_from_specifier("@scope/pkg/sub") == "@scope/pkg"
    assert _pkg_name_from_specifier("react") == "react"
    assert _pkg_name_from_specifier("@/components/Foo") is None   # Vite-alias
    assert _pkg_name_from_specifier("./local") is None            # relativ
    assert _pkg_name_from_specifier("node:fs") is None            # node-builtin
    assert _pkg_name_from_specifier("virtual:my-mod") is None     # virtuell modul
    assert _pkg_name_from_specifier("@") is None                  # naket scope
