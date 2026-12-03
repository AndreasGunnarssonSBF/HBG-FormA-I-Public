"""Interaktiva kartor i öppen lane (2026-10-08, skolskjutskartan).

Utan recept bäddade byggmodellen in en OSM-iframe eller ritade en statisk bild, så det
gick inte att klicka ut hållplatser. Receptet pekar på Leaflet + OSM-rutor som <img>.
Testerna vaktar att receptet bara når öppen lane och att det håller sig innanför
förkontrollen (ingen CDN, ingen extern inbäddning).
"""
from __future__ import annotations

from app import appcheck, generate

LEAFLET_KOD = """
import 'leaflet/dist/leaflet.css'
import L from 'leaflet'
import { MapContainer, TileLayer, Marker, useMapEvents } from 'react-leaflet'
const ikon = L.divIcon({className:'', html:'<div></div>', iconSize:[16,16]})
export default function Karta(){
  return <MapContainer center={[62.387, 16.325]} zoom={12} style={{height:'70vh'}}>
    <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="&copy; OpenStreetMap"/>
    <Marker position={[56.05, 12.7]} icon={ikon} draggable/>
  </MapContainer>
}
"""


def test_receptet_finns_bara_i_oppen_lane():
    assert "react-leaflet" in generate._system_prompt(open_lane=True)
    assert "tile.openstreetmap.org" in generate._system_prompt(open_lane=True)
    assert "react-leaflet" not in generate._system_prompt(open_lane=False)


def test_receptet_varnar_for_cdn_ikonen_och_iframe():
    recept = generate._KARTRECEPT
    assert "INTE en <iframe>" in recept
    assert "ALDRIG Leaflets standardikon" in recept
    assert "./data" in recept


def test_receptets_kod_klarar_forkontrollen():
    """Kartrutor är <img> → varken CDN-spärren eller inbäddningsspärren ska slå till."""
    assert not appcheck.CDN_HOSTS.search(LEAFLET_KOD)
    assert not appcheck.EXTERNAL_EMBED.search(LEAFLET_KOD)


def test_leaflet_ar_tillatna_paket():
    assert appcheck._dep_allowed("leaflet")
    assert appcheck._dep_allowed("react-leaflet")
