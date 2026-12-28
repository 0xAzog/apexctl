"""Accès au clavier par /dev/hidraw*, sans dépendance externe."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import select
import time
from pathlib import Path

from . import protocol as P

SYSFS = Path("/sys/class/hidraw")
GAP = 0.013  # pause observée entre deux commandes de GG

# Autres versions, au protocole différent : on les nomme, on ne leur envoie rien.
COUSINS = {
    0x1614: "Apex Pro TKL (2019)", 0x1630: "Apex Pro TKL Wireless (2023), dongle",
    0x1632: "Apex Pro TKL Wireless (2023), câble",
    0x1644: "Apex Pro TKL Wireless Gen 3, dongle", 0x1646: "Apex Pro TKL Wireless Gen 3, câble",
}


class DeviceError(Exception):
    """Message lisible par l'utilisateur."""


class NotFound(DeviceError):
    pass


class NoPermission(DeviceError):
    pass


def _hidioc(number: int, length: int) -> int:
    """Numéro d'ioctl : 0x06 = HIDIOCSFEATURE, 0x07 = HIDIOCGFEATURE."""
    return (3 << 30) | (length << 16) | (ord("H") << 8) | number


def steelseries_products(sysfs: Path = SYSFS) -> set[int]:
    found = set()
    for node in sysfs.glob("hidraw*"):
        try:
            m = re.search(r"HID_ID=\w+:0*1038:0*(\w+)", (node / "device/uevent").read_text(), re.I)
        except OSError:
            continue
        if m:
            found.add(int(m[1], 16))
    return found


def find(sysfs: Path = SYSFS) -> tuple[str, P.Model]:
    """Nœud de commande (interface 1, usage constructeur FFC0) et modèle, ou NotFound."""
    for node in sorted(sysfs.glob("hidraw*")):
        try:
            uevent = (node / "device/uevent").read_text()
            descriptor = (node / "device/report_descriptor").read_bytes()
        except OSError:
            continue
        for model in P.MODELS.values():
            if re.search(rf"HID_ID=\w+:0*{P.VENDOR:X}:0*{model.pid:X}\b", uevent, re.I) \
                    and descriptor.startswith(b"\x06\xc0\xff"):
                return node.name, model
    others = [COUSINS[p] for p in sorted(steelseries_products(sysfs)) if p in COUSINS]
    if others:
        raise NotFound(f"{others[0]} détecté : ce modèle n'est pas pris en charge.")
    raise NotFound("Clavier non détecté (attendu : 1038:1628 ou 1038:1642, version filaire).")


class Hidraw:
    """Les quatre échanges possibles avec /dev/hidrawN. Le clavier simulé (sim.py) offre les mêmes."""

    def __init__(self, path: str) -> None:
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except PermissionError:
            raise NoPermission(f"Accès refusé à {path} : règle udev absente, ou clavier à rebrancher.") from None

    def output(self, data: bytes) -> None:
        os.write(self.fd, data)

    def set_feature(self, data: bytes) -> None:
        fcntl.ioctl(self.fd, _hidioc(0x06, len(data)), bytearray(data), True)

    def get_feature(self, length: int) -> bytes:
        buf = bytearray(length)  # l'octet 0 demande le rapport 0
        got = fcntl.ioctl(self.fd, _hidioc(0x07, length), buf, True)
        return bytes(buf[:got])

    def read(self, timeout: float) -> bytes | None:
        if not select.select([self.fd], [], [], max(0.0, timeout))[0]:
            return None
        try:
            return os.read(self.fd, 64)
        except BlockingIOError:
            return None

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


LOCKED = "Écriture pas encore vérifiée sur ce clavier : lance d'abord `apexctl memoire` dans un terminal."
GONE = (errno.ENODEV, errno.EIO, errno.ENOENT, errno.ESHUTDOWN, errno.EBADF)


class Keyboard:
    def __init__(self, port=None, model: P.Model = P.TKL_2023) -> None:
        try:
            if port is None:
                node, model = find()
                port = Hidraw(f"/dev/{node}")
            self.port, self.model = port, model
            self.flash = model.flash  # levé aussi quand `apexctl memoire` a réussi sur ce clavier
        except OSError as e:
            raise DeviceError(f"Ouverture du clavier impossible : {e.strerror}") from e
        self._next = 0.0

    def close(self) -> None:
        self.port.close()

    def _io(self, what: str, call, *args):
        try:
            return call(*args)
        except OSError as e:
            if e.errno in GONE:
                raise NotFound("Clavier débranché.") from e
            raise DeviceError(f"Le clavier a refusé {what} : {e.strerror}") from e

    def send(self, report: P.Report) -> None:
        time.sleep(max(0.0, self._next - time.monotonic()))
        call = self.port.set_feature if report.feature else self.port.output
        try:
            self._io(f"la commande {report.data[1]:02x}", call, report.data)
        finally:
            self._next = time.monotonic() + GAP

    def ask(self, report: P.Report, parse, timeout: float):
        """Envoie une commande et attend la réponse que `parse` reconnaît ; None sinon."""
        while self._io("la lecture", self.port.read, 0) is not None:
            pass
        self.send(report)
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            data = self._io("la lecture", self.port.read, left)
            if data is not None and (value := parse(data)) is not None:
                return value
        return None

    def fetch(self, report: P.Report, parse):
        """Commande dont la réponse se lit par un rapport « feature »."""
        for _ in range(3):
            self.send(report)
            time.sleep(GAP)
            if (value := parse(self._io("la lecture", self.port.get_feature, P.FEATURE_LEN))) is not None:
                return value
        return None

    def firmware(self) -> str | None:
        return self.ask(P.firmware_query(), P.parse_firmware, 0.5)

    def sensors(self, hids) -> dict[int, int] | None:
        """Capteurs de quelques touches. L'aller-retour cadence déjà l'échange : pas de pause en plus."""
        value = self.ask(P.sensor_query(hids), lambda r: P.parse_sensors(r, hids), 0.06)
        self._next = 0.0
        return value

    def mappings(self, layer: int) -> dict[int, tuple[int, ...]] | None:
        return self.fetch(P.mappings_query(layer), lambda r: P.parse_mappings(r, layer))

    # --- configurations internes ---------------------------------------------------------------
    def slot_start(self, slot: int) -> bytes | None:
        """Premier bloc d'une configuration : il contient son nom."""
        return self.fetch(P.slot_query(slot, 0), P.parse_slot)

    def read_slot(self, slot: int) -> bytes:
        out = b""
        for offset in range(0, P.SLOT_LEN, P.CHUNK):
            part = self.fetch(P.slot_query(slot, offset), P.parse_slot)
            if part is None:
                raise DeviceError(f"Configuration {slot + 1} illisible (bloc {offset}).")
            out += part
        return out

    def _confirm(self, report: P.Report, step: str) -> None:
        code = report.data[1]

        def parse(r: bytes):
            r = r[1:] if r[:1] == b"\0" else r
            return r[1] if len(r) > 1 and r[0] == code else None
        status = self.ask(report, parse, 5.0)
        if status != 0:
            raise DeviceError(f"{step} : " + ("pas de réponse" if status is None else f"erreur {status}"))

    def write_slot(self, slot: int, blob: bytes) -> None:
        """Remplace une configuration en flash, puis la relit. L'appelant a déjà sauvegardé l'ancienne."""
        if len(blob) != P.SLOT_LEN:
            raise ValueError("configuration incomplète")
        if not self.flash:
            raise DeviceError(LOCKED)
        self._confirm(P.slot_erase(slot), "Effacement")
        for offset in range(0, P.SLOT_LEN, P.CHUNK):
            self.send(P.slot_chunk(slot, offset, blob[offset:offset + P.CHUNK]))
        self._confirm(P.slot_commit(slot), "Enregistrement")
        if self.read_slot(slot) != blob:
            raise DeviceError("La relecture ne correspond pas à ce qui a été écrit.")

    def load_slot(self, slot: int) -> None:
        self._confirm(P.slot_load(slot), "Activation")
        self.send(P.slot_loaded())
