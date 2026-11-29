"""Aktivitätsanzeige: zählt Bytes (bzw. Dateien), berechnet Tempo und Restzeit.

Reine Logik ohne tkinter – die GUI zeichnet daraus Zähler und ein Live-Diagramm
(ein Balken je halbe Sekunde, die letzten 30 s). Bleiben Daten aus, sinken die
Balken auf null und der Text zeigt, seit wann nichts mehr kommt – so sieht man
den Unterschied zwischen „langsam“ und „hängt“.
"""
from __future__ import annotations

import math
import time
from collections import deque
from typing import Callable

BUCKET = 0.5      # Sekunden je Balken
HISTORY = 60      # Balken im Diagramm (= 30 s)
WINDOW = 5.0      # Sekunden, über die das Tempo gemittelt wird
STALL = 5.0       # ab so vielen Sekunden ohne Daten: „wartet auf Daten“
MB = 1_000_000


def _num(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def _mb(n: float) -> str:
    return _num(n / MB, 1 if n < 100 * MB else 0)


def _eta(seconds: float) -> str:
    if seconds < 60:
        return f"noch ca. {max(5, math.ceil(seconds / 5) * 5)} s"
    return f"noch ca. {math.ceil(seconds / 60)} min"


class Activity:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.active = False
        self._reset(clock(), "", "bytes", 0, 0)

    def _reset(self, now: float, label: str, unit: str, total: int, done: int) -> None:
        # done als Ausgangswert: der erste Zählerstand ist keine Übertragung „in 0 s“
        self.label, self.unit, self.total, self.done = label, unit, total, done
        self.started = self.last_data = self.bucket_start = now
        self.buckets: deque[float] = deque([0.0] * HISTORY, maxlen=HISTORY)

    def _roll(self, now: float) -> None:
        n = int((now - self.bucket_start) / BUCKET)
        if n > 0:
            for _ in range(min(n, HISTORY)):
                self.buckets.append(0.0)
            self.bucket_start += n * BUCKET

    def update(self, done: int, total: int, label: str = "", unit: str = "bytes") -> None:
        now = self.clock()
        if (not self.active or label != self.label or unit != self.unit
                or total != self.total or done < self.done):
            self._reset(now, label, unit, total, done)   # neuer Download bzw. neuer Schritt
            self.active = True
        self._roll(now)
        if done > self.done:
            self.buckets[-1] += done - self.done
            self.last_data = now
        self.done = done

    def stop(self) -> None:
        self.active = False

    def speed(self) -> float:
        now = self.clock()
        self._roll(now)
        n = int(WINDOW / BUCKET)   # volle Balken + der angefangene aktuelle
        span = min(n * BUCKET + (now - self.bucket_start), now - self.started)
        return sum(list(self.buckets)[-(n + 1):]) / span if span > 0 else 0.0

    def complete(self) -> bool:
        return bool(self.total) and self.done >= self.total

    def stalled(self) -> float:
        """Sekunden seit den letzten Daten (0, wenn fertig oder beim Zählen von Dateien)."""
        if self.complete() or self.unit != "bytes":
            return 0.0
        return self.clock() - self.last_data

    def bars(self) -> list[float]:
        """Balkenhöhen 0…1 für das Diagramm (ältester zuerst)."""
        self._roll(self.clock())
        top = max(self.buckets) or 1.0
        return [b / top for b in self.buckets]

    def text(self) -> str:
        name = self.label if len(self.label) <= 32 else self.label[:31] + "…"
        prefix = f"{name}: " if name else ""
        speed, idle = self.speed(), self.stalled()
        if self.unit == "bytes":
            amount = f"{_mb(self.done)} / {_mb(self.total)} MB" if self.total else f"{_mb(self.done)} MB"
            if self.complete():
                return f"{prefix}{amount} · fertig"
            if idle >= STALL:
                return f"{prefix}{amount} · wartet auf Daten ({int(idle)} s)"
            parts = [amount, f"{_num(speed / MB)} MB/s"]
            if self.total and speed > 0:
                parts.append(_eta((self.total - self.done) / speed))
            return prefix + " · ".join(parts)
        amount = f"{self.done} / {self.total} Dateien" if self.total else f"{self.done} Dateien"
        if self.complete():
            return f"{prefix}{amount} · fertig"
        return f"{prefix}{amount} · {int(speed)} Dateien/s"
