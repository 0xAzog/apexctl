"""Ligne de commande."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, oled, onboard
from . import protocol as P
from .config import EFFECTS, OLED_MODES, Store, rgb
from .device import DeviceError, Keyboard, find, steelseries_products
from .engine import Engine, Lock, analog_reports, backup, backup_dir, memory_key, read_status
from .inputs import event_nodes
from .sensors import Sensors


def percent(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("attendu : 0 à 100")
    return value


def color(text: str) -> str:
    try:
        return "#%02x%02x%02x" % rgb(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def millimetres(text: str) -> int:
    tenths = round(float(text.replace(",", ".")) * 10)
    if not 1 <= tenths <= 40:
        raise argparse.ArgumentTypeError("attendu : 0.1 à 4.0")
    return tenths


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="apexctl", description="Contrôle des Apex Pro TKL 2023 et Gen 3 filaires sous Linux.")
    p.add_argument("--version", action="version", version=f"apexctl {__version__}")
    s = p.add_subparsers(dest="cmd")
    s.add_parser("gui", help="ouvre la fenêtre (par défaut)")
    s.add_parser("status", help="état du clavier et du moteur")
    s.add_parser("daemon", help="moteur en avant-plan (utilisé par le service)")
    s.add_parser("demo", help="ouvre la fenêtre avec un clavier simulé, sans toucher à tes réglages")
    x = s.add_parser("test", help="contrôle toutes les fonctions sur ton clavier et écrit un rapport")
    x.add_argument("--auto", action="store_true", help="sans les questions")
    x.add_argument("--ecran", action="store_true", help="cherche pourquoi l'écran du clavier n'affiche rien")
    s.add_parser("memoire", help="essaie l'écriture dans la configuration interne 5, puis la remet comme avant")
    s.add_parser("gamesense", help="active GameSense et le déclare aux jeux Steam/Proton")
    r = s.add_parser("rgb", help="éclairage")
    r.add_argument("effect", choices=EFFECTS)
    r.add_argument("--color", type=color, metavar="#RRGGBB", help="couleur de base ; efface les couleurs par touche")
    r.add_argument("--brightness", type=percent, metavar="0-100")
    a = s.add_parser("actuation", help="point d'actuation de toutes les touches")
    a.add_argument("mm", type=millimetres, help="0.1 à 4.0")
    a.add_argument("--dry-run", action="store_true", help="affiche les trames sans rien envoyer ni enregistrer")
    o = s.add_parser("oled", help="écran OLED")
    o.add_argument("mode", choices=OLED_MODES)
    o.add_argument("value", nargs="?", help="texte (mode text) ou fichier (mode image)")
    q = s.add_parser("profile", help="liste les profils, ou en active un")
    q.add_argument("name", nargs="?")
    return p


OLED_STATUS = {"off": "affichage d'origine du clavier", "text": "texte envoyé", "clock": "horloge envoyée",
               "monitor": "système envoyé", "media": "musique envoyée", "image": "image envoyée"}


def connected_model() -> P.Model:
    try:
        return find()[1]
    except DeviceError:
        return P.TKL_2023


def dump(report: P.Report) -> str:
    used = max(4, len(report.data.rstrip(b"\0")))
    return f"{'feature' if report.feature else 'output '} {report.data[:used].hex(' ')}"


def status() -> int:
    st = read_status()
    if st:
        print(f"Moteur   : actif ({'service' if st['role'] == 'service' else 'fenêtre'}, pid {st['pid']})")
        if st.get("connected"):
            print(f"Clavier  : {st.get('model')} connecté, firmware {st.get('firmware') or 'inconnu'}")
            if st.get("warning"):
                print(f"Alerte   : {st['warning']}")
            print(f"Écran    : {OLED_STATUS.get(st.get('oled'), 'inconnu')}")
            if st.get("paused"):
                print("Mode     : configuration interne du clavier")
        else:
            print(f"Clavier  : {st.get('error')}")
        ok = bool(st.get("connected"))
    else:
        print("Moteur   : arrêté (lance `apexctl gui` ou `systemctl --user start apexctl`)")
        try:
            kb = Keyboard()
            print(f"Clavier  : {kb.model.name} connecté, firmware {kb.firmware() or 'inconnu'}")
            kb.close()
            ok = True
        except DeviceError as e:
            print(f"Clavier  : {e}")
            ok = False
    found = ", ".join(f"1038:{p:04x}" for p in sorted(steelseries_products()))
    print(f"USB      : {found or 'aucun périphérique SteelSeries'}")
    print(f"Profil   : {st.get('profile') or Store().state()['profile']}")
    return 0 if ok else 1


def guided_test(automatic: bool = False) -> int:
    """Contrôle réel, sur le clavier branché. N'écrit rien en mémoire flash et remet tout en place."""
    lock = Lock()
    paused = not lock.acquire() and read_status().get("role") == "service"
    if paused:  # le daemon tient le clavier : on le suspend le temps de l'essai
        subprocess.run(["systemctl", "--user", "stop", "apexctl"], check=False)
    if not lock.acquire():
        print("La fenêtre apexctl utilise le clavier : ferme-la, puis recommence.", file=sys.stderr)
        return 1
    lines: list[str] = []
    failed: list[str] = []

    def note(name: str, ok: bool, detail: str = "") -> None:
        lines.append(f"[{'OK' if ok else 'ÉCHEC'}] {name}{' : ' + detail if detail else ''}")
        print("  " + lines[-1])
        if not ok:
            failed.append(name)

    def ask(question: str) -> None:
        if not automatic:
            note(question, input(f"  {question} [o/n] ").strip().lower().startswith("o"))

    kb = None
    try:
        kb = Keyboard()
        print("Lecture")
        lines.append(f"[INFO] Modèle : {kb.model.name} (1038:{kb.model.pid:04x})")
        print("  " + lines[-1])
        version = kb.firmware()
        note("Firmware", version is not None,
             (version or "pas de réponse")
             + ("" if version in kb.model.firmwares else f", essayé jusqu'ici sur {', '.join(kb.model.firmwares)}"))
        base, fn = kb.mappings(P.BASE), kb.mappings(P.FN)
        note("Lecture des touches", base is not None)
        note("Lecture de la couche Fn", fn is not None)
        for slot in range(P.SLOTS):
            blob = kb.read_slot(slot)
            at = onboard.find_checksum(blob)
            known = "" if onboard.valid(blob) else ", ancien format, lecture seule" if at else ", lecture incohérente"
            note(f"Configuration interne {slot + 1}", at is not None, onboard.name(blob) + known)
            lines.append(f"[INFO]   format {blob[0]}, somme à {at}, début {blob[:80].hex()}, "
                         f"milieu {blob[1076:1096].hex()}, fin {(blob[at - 20:at + 8] if at else blob[-28:]).hex()}")
        sensors = Sensors(kb.model)
        note("Capteurs de pression", sensors.read(kb), f"{len(sensors.depth)} touches")
        if base:
            print("Écriture, avec relecture")
            changed = {**base, 0x39: (P.KEYBOARD, 0x29, 0, 0, 0)}
            kb.send(P.key_mappings({}, base=changed))
            note("Verr Maj devient Échap", kb.mappings(P.BASE) == changed)
            kb.send(P.key_mappings({}, base=base))
            note("Touches remises comme avant", kb.mappings(P.BASE) == base)
        print("Accès facultatifs")
        nodes = event_nodes()
        lines.append(f"[INFO] Frappe : {sum(os.access(n, os.R_OK) for n in nodes)}/{len(nodes)} lisibles ; "
                     f"macros : {'ouvert' if os.access('/dev/uinput', os.W_OK) else 'fermé'}")
        print("  " + lines[-1])
        if not automatic:
            print("À toi de regarder")
        for name, c in (("rouge", (255, 0, 0)), ("vert", (0, 255, 0)), ("bleu", (0, 0, 255))):
            kb.send(P.lighting(dict.fromkeys(kb.model.lights, c), kb.model.lights))
            ask(f"Toutes les touches sont en {name} ?")
        kb.send(P.lighting({0x1A: (255, 255, 255)}, kb.model.lights))
        ask("Seule la touche Z (W en QWERTY) est allumée, en blanc ?")
        kb.send(P.oled(oled.pack(oled.text("apexctl OK")), kb.model.oled_columns))
        ask("L'écran affiche « apexctl OK » ?")
        if not automatic:
            print("  Pendant 6 secondes, enfonce lentement la touche Z jusqu'au fond, puis relâche…")
            deepest, raw_max, end = 0.0, 0, time.monotonic() + 6
            while time.monotonic() < end and sensors.read(kb):
                depth = sensors.depth[0x1A]
                deepest, raw_max = max(deepest, depth), max(raw_max, sensors.raw[0x1A])
                print(f"\r  {depth / 10:3.1f} mm  {'█' * round(depth):<40}", end="", flush=True)
            print()
            note("Pression lue sur Z", deepest >= 25, f"{deepest / 10:.1f} mm au plus profond")
            lines.append(f"[INFO]   capteur Z : repos {sensors.rest[0x1A]:.0f}, maximum brut {raw_max}")
        kb.send(P.oled_release())
        kb.send(P.lighting_release())
        ask("Le clavier est revenu à son éclairage et à son écran par défaut ?")
    except DeviceError as e:
        note("Communication", False, str(e))
    except (KeyboardInterrupt, EOFError):
        note("Essai interrompu", False)
    finally:
        if kb is not None:
            try:
                kb.send(P.oled_release())
                kb.send(P.lighting_release())
            except DeviceError:
                pass
            kb.close()
        lock.release()
        if paused:
            subprocess.run(["systemctl", "--user", "start", "apexctl"], check=False)
    path = Path.home() / "apexctl-rapport.txt"
    path.write_text(f"apexctl {__version__}\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{'Tout fonctionne.' if not failed else str(len(failed)) + ' point(s) à signaler.'} Rapport : {path}")
    return 1 if failed else 0


TRIAL = "Essai apexctl"


def rewrite(kb: Keyboard, slot: int, blob: bytes, tries: int = 3) -> None:
    """Remet une configuration en insistant : après un effacement, il ne faut pas en rester là."""
    for left in reversed(range(tries)):
        try:
            return kb.write_slot(slot, blob)
        except DeviceError:
            if not left:
                raise
            time.sleep(1)


def try_memory(kb: Keyboard, store: Store, say=print) -> None:
    """Écrit dans la configuration 5, relit, puis remet l'original. Lève DeviceError au premier écart."""
    slot = P.SLOTS - 1
    before = [kb.read_slot(i) for i in range(P.SLOTS)]
    if not onboard.valid(before[slot]) or onboard.name(before[slot]) == TRIAL:  # essai précédent interrompu
        good = [b for p in sorted(backup_dir(store).glob(f"*_config{slot + 1}.bin"), reverse=True)
                if onboard.valid(b := p.read_bytes()) and onboard.name(b) != TRIAL]
        if not good or not all(map(onboard.valid, before[:slot])):
            raise DeviceError("Format des configurations inconnu : rien n'a été écrit.")
        say("  Configuration 5 abîmée : la dernière sauvegarde va être remise.")
        before[slot] = good[0]
    elif not all(map(onboard.valid, before)):
        raise DeviceError("Format des configurations inconnu : rien n'a été écrit.")
    for i, blob in enumerate(before):
        backup(store, i, blob)
    say(f"  [OK] Les 5 configurations sont sauvegardées dans {backup_dir(store)}")
    original = before[slot]
    renamed = onboard.build(original, TRIAL, None, None, {}, None, None, kb.model)
    kb.flash = True
    try:
        kb.write_slot(slot, original)
        say("  [OK] Réécriture à l'identique, relue sans écart")
        kb.write_slot(slot, renamed)
        say("  [OK] Nom changé, relu sans écart")
    finally:
        try:
            rewrite(kb, slot, original)
            say("  [OK] Configuration 5 remise comme avant")
        finally:
            kb.flash = kb.model.flash
    if [kb.read_slot(i) for i in range(P.SLOTS)] != before:
        raise DeviceError("Une autre configuration a changé pendant l'essai : utilise les sauvegardes.")
    say("  [OK] Les 4 autres n'ont pas bougé")


def memory_test() -> int:
    print("Cet essai écrit trois fois dans la configuration 5 du clavier, puis la remet comme elle était.\n"
          "Les configurations 1 à 4 et le firmware ne sont pas modifiés. Durée : moins d'une minute.\n"
          "Ne débranche pas le clavier et n'éteins pas le PC pendant ce temps.")
    try:
        if input("Tape « oui » pour commencer : ").strip().lower() != "oui":
            print("Annulé, rien n'a été écrit.")
            return 1
    except (KeyboardInterrupt, EOFError):
        print("\nAnnulé, rien n'a été écrit.")
        return 1
    lock, store = Lock(), Store()
    paused = not lock.acquire() and read_status().get("role") == "service"
    if paused:
        subprocess.run(["systemctl", "--user", "stop", "apexctl"], check=False)
    if not lock.acquire():
        print("La fenêtre apexctl utilise le clavier : ferme-la, puis recommence.", file=sys.stderr)
        if paused:
            subprocess.run(["systemctl", "--user", "start", "apexctl"], check=False)
        return 1
    kb = None
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C ne doit pas couper une écriture
    try:
        kb = Keyboard()
        firmware = kb.firmware()
        if firmware not in kb.model.firmwares:
            raise DeviceError(f"Firmware {firmware or 'inconnu'} jamais essayé : rien n'a été écrit.")
        try_memory(kb, store)
        store.set_state(memory_ok=memory_key(kb.model, firmware))
        print("\nRéussi. L'enregistrement est débloqué : page Clavier, « Enregistrer ici ».")
        return 0
    except (DeviceError, OSError) as e:
        print(f"\n[ÉCHEC] {e}\nL'enregistrement reste bloqué. Relance `apexctl memoire` pour remettre la "
              "configuration 5 si elle est abîmée, et envoie ce message.", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGINT, old)
        if kb is not None:
            kb.close()
        lock.release()
        if paused:
            subprocess.run(["systemctl", "--user", "start", "apexctl"], check=False)


def screen_test() -> int:
    """Isole la panne d'écran : envois directs dans plusieurs états, puis par le daemon. Rien n'est écrit en flash."""
    store = Store()
    st, state, profile = read_status(), store.state(), store.load()
    lines = [f"apexctl {__version__}",
             f"[INFO] moteur : {({k: st.get(k) for k in ('role', 'connected', 'profile', 'paused', 'oled', 'warning', 'error')})}",
             f"[INFO] réglages : profil {state['profile']}, pause {state['paused']}, écran {profile['oled']['mode']}, "
             f"éclairage {profile['lighting']['effect']}, actuation {profile['analog']['managed']}, "
             f"touches {profile['remap']['managed']}, dossier {store.root}"]
    print("Regarde le petit écran du CLAVIER, en haut à droite, à côté de la molette.")

    def ask(name: str, question: str) -> bool:
        seen = input(f"  {name} : {question} [o/n] ").strip().lower().startswith("o")
        lines.append(f"[{'VU' if seen else 'RIEN'}] {name}")
        return seen

    lock, kb = Lock(), None
    service = not lock.acquire() and st.get("role") == "service"
    if service:
        subprocess.run(["systemctl", "--user", "stop", "apexctl"], check=False)
    if not lock.acquire():
        print("La fenêtre apexctl utilise le clavier : ferme-la, puis recommence.", file=sys.stderr)
        return 1
    try:
        lines.append("[INFO] écran au départ : " + input("  Que montre cet écran maintenant (rien, un logo, du texte…) ? ").strip())
        kb = Keyboard()
        lines.append(f"[INFO] {kb.model.name}, firmware {kb.firmware()}")

        def show(im) -> None:
            kb.send(P.oled(oled.pack(im), kb.model.oled_columns))
        show(oled.text("TEST 1"))
        ask("Envoi simple", "tu vois « TEST 1 » ?")
        kb.send(P.oled_release())
        time.sleep(0.5)
        show(oled.text("TEST 2"))
        ask("Après retour à l'écran d'origine", "tu vois « TEST 2 » ?")
        for _ in range(10):
            show(oled.text("TEST 3"))
            time.sleep(0.3)
        ask("Envoi répété", "tu vois « TEST 3 » ?")
        kb.send(P.lighting(dict.fromkeys(kb.model.lights, (0, 0, 255)), kb.model.lights))
        show(oled.text("TEST 4"))
        ask("Avec l'éclairage pris en main (touches bleues)", "tu vois « TEST 4 » ?")
        frame, d = oled.blank()
        d.rectangle((0, 0, 127, 39), outline=1)
        d.line((0, 0, 127, 39), fill=1)
        show(frame)
        ask("Résolution", "tu vois un cadre collé aux 4 bords, avec une diagonale bien nette ?")
        kb.send(P.oled(oled.pack(oled.text("INVERSE"), True), kb.model.oled_columns))
        ask("Inversion", "tu vois « INVERSE » en noir sur fond blanc ?")
        white, d = oled.blank()
        d.rectangle((0, 0, 127, 39), fill=1)
        show(white)
        ask("Écran tout blanc", "l'écran est entièrement allumé ?")
        kb.send(P.oled_release())
        kb.send(P.lighting_release())
        ask("Écran d'origine", "tu vois l'affichage normal du clavier (logo ou image) ?")
    except DeviceError as e:
        lines.append(f"[ÉCHEC] {e}")
        print(e, file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        lines.append("[INFO] essai interrompu")
    finally:
        if kb is not None:
            kb.close()
        lock.release()
        if service:
            subprocess.run(["systemctl", "--user", "start", "apexctl"], check=False)
    if service and "[INFO] essai interrompu" not in lines:
        before, paused = profile["oled"], state["paused"]
        try:
            store.save({**profile, "oled": {**before, "mode": "text", "text": "DAEMON"}})
            store.set_state(paused=False)
            time.sleep(4)
            ask("Par le daemon", "tu vois « DAEMON » ?")
            now = read_status()
            lines.append(f"[INFO] daemon : écran {now.get('oled')}, erreur {now.get('error')}, alerte {now.get('warning')}")
        except (KeyboardInterrupt, EOFError):
            lines.append("[INFO] essai interrompu")
        finally:
            store.save({**store.load(), "oled": before})
            store.set_state(paused=paused)
        log = subprocess.run(["journalctl", "--user", "-u", "apexctl", "-n", "15", "--no-pager", "-o", "cat"],
                             capture_output=True, text=True, check=False).stdout.strip()
        lines.append("[JOURNAL]\n" + (log or "vide"))
    path = Path.home() / "apexctl-ecran.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines) + f"\n\nCopie-colle tout ce bloc. Il est aussi dans {path}")
    return 0


def gamesense() -> int:
    from .gamesense import link, steam_prefixes
    Store().set_state(gamesense=True)
    done = [link(p) for p in steam_prefixes()]
    print(f"GameSense activé. Fichier placé pour {len(done)} jeu(x) Steam/Proton.")
    return 0


def daemon() -> int:
    engine = Engine(role="service")
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: engine.stop())
    engine.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = parser()
    a = p.parse_args(argv)
    if a.cmd in (None, "gui", "demo"):
        try:
            from .gui import main as gui
        except ImportError as e:
            print(f"Interface indisponible ({e}). Installe pyside6.", file=sys.stderr)
            return 1
        return gui(demo=a.cmd == "demo")
    if a.cmd == "status":
        return status()
    if a.cmd == "daemon":
        return daemon()
    if a.cmd == "test":
        return screen_test() if a.ecran else guided_test(a.auto)
    if a.cmd == "memoire":
        return memory_test()
    if a.cmd == "gamesense":
        return gamesense()

    store = Store()
    profile = store.load()
    if a.cmd == "profile":
        if a.name is None:
            current = store.state()["profile"]
            print("\n".join(("* " if n == current else "  ") + n for n in store.names()))
            return 0
        if a.name not in store.names():
            p.error(f"profil inconnu : {a.name}")
        store.set_state(profile=a.name)
    elif a.cmd == "rgb":
        li = profile["lighting"]
        li["effect"] = a.effect
        if a.color:
            li["base"], li["keys"] = a.color, {}
        if a.brightness is not None:
            li["brightness"] = a.brightness
        store.save(profile)
    elif a.cmd == "actuation":
        an = profile["analog"]
        an["managed"] = True
        an["default"]["act"] = a.mm
        for k in an["keys"].values():
            k["act"] = a.mm
        if a.dry_run:
            print("\n".join(map(dump, analog_reports(an, connected_model()))))
            return 0
        store.save(profile)
    elif a.cmd == "oled":
        o = profile["oled"]
        o["mode"] = a.mode
        if a.mode == "text" and a.value is not None:
            o["text"] = a.value
        elif a.mode == "image":
            path = Path(a.value or o["image"]).expanduser().resolve()
            if not path.is_file():
                p.error("indique un fichier image existant")
            o["image"] = str(path)
        store.save(profile)
    if store.state()["paused"]:  # un réglage demandé doit se voir
        store.set_state(paused=False)
    if not read_status():
        print("Enregistré. Le daemon est arrêté : lance `systemctl --user start apexctl` pour l'appliquer.")
    else:
        time.sleep(0.4)
        st = read_status()
        if a.cmd == "oled" and st.get("connected") and st.get("profile") != store.state()["profile"]:
            print(f"Enregistré, mais le profil « {st['profile']} » est actif à la place (page Jeux).")
        elif a.cmd == "oled" and st.get("connected") and a.mode not in ("off", "rotate") and st.get("oled") != a.mode:
            print("Enregistré, mais le daemon ne l'a pas envoyé à l'écran : lance `apexctl test --ecran`.")
        else:
            print("Appliqué." if st.get("connected") else f"Enregistré. {st.get('error', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
