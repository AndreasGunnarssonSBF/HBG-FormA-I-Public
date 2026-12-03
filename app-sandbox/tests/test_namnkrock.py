"""Namnkrock: komponenten heter samma som något den importerar.

Bakgrund (uppmätt 2026-09-10): dashboard-mallen föll i `vite-build` **3 av 3** körningar,
alltid identiskt — modellen skriver `import { BarChart } from 'recharts'` och döper sitt
eget omslag till `BarChart`. esbuild: *"The symbol BarChart has already been declared"*.
Samma sak i `LineChart.jsx`. Det är ett stabilt mönster, inte otur i en körning.

Fixen byter namn på den lokala DEFAULT-exporten. Det är tryggt just för default-exporter:
de namnges av den som importerar dem, så det lokala namnet syns ingen annanstans.

Testerna nedan låser lika mycket vad fixen INTE får göra. En omdöpning som träffar en
namngiven export byter namn på något andra filer importerar — och då byter vi ett tydligt
byggfel mot en tyst trasig app, vilket är sämre än att inte göra något alls.
"""
from __future__ import annotations

from app.appcheck import _byt_namn_pa_krockande_default, _importerade_namn

RECHARTS = (
    "import {\n"
    "  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,\n"
    "} from 'recharts';\n"
    "import { categoryLabels } from '../data/testData.js';\n"
    "\n"
    "export default function BarChart({ data }) {\n"
    "  return (\n"
    "    <ResponsiveContainer width=\"100%\" height={320}>\n"
    "      <BarChart data={data}>\n"
    "        <XAxis dataKey=\"month\" />\n"
    "      </BarChart>\n"
    "    </ResponsiveContainer>\n"
    "  );\n"
    "}\n"
)


def test_hittar_importerade_namn():
    namn = _importerade_namn(RECHARTS)
    assert {"BarChart", "Bar", "XAxis", "ResponsiveContainer", "categoryLabels"} <= namn


def test_doper_om_default_exporten_och_later_importen_vara():
    res = _byt_namn_pa_krockande_default(RECHARTS)
    assert res is not None
    ny, gammalt, nytt = res
    assert gammalt == "BarChart"
    assert nytt == "BarChartWrapper"
    assert "export default function BarChartWrapper(" in ny
    # Importen är orörd — det är den JSX-taggen inne i komponenten ska binda till.
    assert "  BarChart, Bar, XAxis" in ny
    # Och JSX:en är orörd: <BarChart> pekar nu på recharts, precis som modellen menade.
    assert "<BarChart data={data}>" in ny


def test_const_variant_med_separat_default_export():
    kod = (
        "import { LineChart, Line } from 'recharts';\n"
        "\n"
        "const LineChart = ({ data }) => <LineChart data={data}><Line /></LineChart>;\n"
        "\n"
        "export default LineChart;\n"
    )
    res = _byt_namn_pa_krockande_default(kod)
    assert res is not None
    ny, gammalt, nytt = res
    assert gammalt == "LineChart" and nytt == "LineChartWrapper"
    assert "const LineChartWrapper = " in ny
    assert "export default LineChartWrapper;" in ny


def test_ror_inte_en_fil_utan_krock():
    kod = (
        "import { Bar } from 'recharts';\n"
        "export default function Diagram({ data }) { return <Bar data={data} />; }\n"
    )
    assert _byt_namn_pa_krockande_default(kod) is None


def test_ror_inte_en_namngiven_export():
    """Här importerar någon annan fil `{ BarChart }`. Byter vi namn går den importen
    sönder tyst. Bättre att bygget faller med ett begripligt fel."""
    kod = (
        "import { BarChart } from 'recharts';\n"
        "export function BarChart({ data }) { return <BarChart data={data} />; }\n"
    )
    assert _byt_namn_pa_krockande_default(kod) is None


def test_ror_inte_export_klammer_med_samma_namn():
    kod = (
        "import { BarChart } from 'recharts';\n"
        "export default function BarChart({ data }) { return <BarChart data={data} />; }\n"
        "export { BarChart };\n"
    )
    assert _byt_namn_pa_krockande_default(kod) is None


def test_undviker_namn_som_redan_finns():
    kod = (
        "import { BarChart } from 'recharts';\n"
        "function BarChartWrapper() { return null; }\n"
        "export default function BarChart() { return <BarChart />; }\n"
    )
    res = _byt_namn_pa_krockande_default(kod)
    assert res is not None
    _ny, _gammalt, nytt = res
    assert nytt != "BarChartWrapper", "namnet var upptaget — måste välja ett annat"


def test_idempotent():
    """Körs preflighten två gånger ska andra varvet inte hitta något att göra."""
    ny, _g, _n = _byt_namn_pa_krockande_default(RECHARTS)
    assert _byt_namn_pa_krockande_default(ny) is None
