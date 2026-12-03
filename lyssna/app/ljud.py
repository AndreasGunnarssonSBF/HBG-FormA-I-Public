"""Ljudfångst: PulseAudio null-sink in, färdiga WAV-segment ut.

Servern har inget ljudkort. Lösningen är en **null-sink** i PulseAudio: Chromium
spelar upp mötesljudet i den, och ffmpeg spelar in sinkens `.monitor`. Det är
samma grepp de kommersiella mötesbottarna använder, och det är också varför boten
bara hör *mötet* — inte något annat på maskinen.

Segmentlängden är samma resonemang som i webbläsarklienten: varje segment blir en
KOMPLETT WAV-fil med egna headers. Skickar man i stället råa strömfragment svarar
whisper 415 (mätt 2026-09-08), och det gäller oavsett vem som är avsändare.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess

from .config import settings

_SEGMENT_RE = re.compile(r"^seg-(\d{5})\.wav$")


def sink_finns(sink: str | None = None) -> bool:
    """Är null-sinken uppe? Utan den spelar ffmpeg in tystnad, vilket ser ut som
    ett tyst möte i stället för ett trasigt ljudlager."""
    sink = sink or settings.sink
    try:
        ut = subprocess.run(["pactl", "list", "short", "sinks"],
                            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return any(rad.split("\t")[1:2] == [sink] for rad in ut.stdout.splitlines() if "\t" in rad)


def segmentfiler(mapp: str) -> list[str]:
    """Segmenten i nummerordning. Filnamnen kommer från ffmpegs `-f segment`."""
    try:
        namn = os.listdir(mapp)
    except OSError:
        return []
    tal = sorted(n for n in namn if _SEGMENT_RE.match(n))
    return [os.path.join(mapp, n) for n in tal]


def fardiga_segment(mapp: str, spelar_in: bool) -> list[str]:
    """Segment som är helt skrivna och säkra att skicka.

    ffmpeg skriver sekventiellt: när `seg-00002.wav` finns är `seg-00001.wav`
    färdig. Det SISTA segmentet skrivs fortfarande så länge inspelningen pågår —
    skickas det får whisper en avhuggen fil. När inspelningen stoppat är även det
    sista färdigt.
    """
    filer = segmentfiler(mapp)
    if spelar_in and filer:
        return filer[:-1]
    return filer


def segmentnummer(sokvag: str) -> int:
    m = _SEGMENT_RE.match(os.path.basename(sokvag))
    return int(m.group(1)) if m else 0


class Inspelning:
    """ffmpeg som spelar in sinkens monitor i segment. Startas när boten är inne
    i mötet och stoppas när mötet är slut."""

    def __init__(self, mapp: str, sink: str | None = None, segment_sek: int | None = None) -> None:
        self.mapp = mapp
        self.sink = sink or settings.sink
        self.segment_sek = segment_sek or settings.segment_sek
        self.proc: subprocess.Popen | None = None

    def kommando(self) -> list[str]:
        return [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "pulse", "-i", f"{self.sink}.monitor",
            "-ac", "1", "-ar", "16000",           # 16 kHz mono = det whisper vill ha
            "-f", "segment", "-segment_time", str(self.segment_sek),
            "-reset_timestamps", "1",
            os.path.join(self.mapp, "seg-%05d.wav"),
        ]

    def starta(self) -> None:
        os.makedirs(self.mapp, exist_ok=True)
        self.proc = subprocess.Popen(self.kommando(), stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE)

    @property
    def spelar_in(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stoppa(self, timeout: float = 10.0) -> None:
        """SIGINT, inte SIGKILL — ffmpeg måste få stänga den sista filen, annars
        är det sista halvminuten av mötet som blir oläsbart."""
        if not self.proc:
            return
        if self.proc.poll() is None:
            try:
                self.proc.send_signal(signal.SIGINT)
                self.proc.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    self.proc.kill()
                except OSError:
                    pass
        self.proc = None
