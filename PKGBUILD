pkgname=apexctl
pkgver=1.6.2
pkgrel=1
pkgdesc="Éclairage, actuation, macros et écran OLED du SteelSeries Apex Pro TKL filaire (2023 et Gen 3), by Azog"
arch=('any')
license=('MIT')
depends=('python' 'python-pillow' 'pyside6' 'ttf-dejavu' 'inter-font')
optdepends=('dbus: notifications (Discord et autres)'
            'libpulse: visualiseur audio'
            'polkit: ouvrir l’accès des macros depuis la fenêtre'
            'playerctl: morceau en cours sur l’écran OLED'
            'nvidia-utils: charge et température du GPU NVIDIA')
install=apexctl.install

package() {
  cd "$startdir"
  install -Dm644 -t "$pkgdir/usr/lib/apexctl/apexctl" apexctl/*.py
  python3 -m compileall -q -s "$pkgdir" "$pkgdir/usr/lib/apexctl"
  install -Dm755 packaging/apexctl.sh "$pkgdir/usr/bin/apexctl"
  install -Dm755 packaging/macros-access "$pkgdir/usr/lib/apexctl/macros-access"
  install -Dm644 -t "$pkgdir/usr/lib/udev/rules.d" packaging/70-apexctl.rules
  install -Dm644 -t "$pkgdir/usr/lib/systemd/user" packaging/apexctl.service
  install -Dm644 -t "$pkgdir/usr/share/applications" packaging/apexctl.desktop
  install -Dm644 -t "$pkgdir/usr/share/icons/hicolor/scalable/apps" packaging/apexctl.svg
  install -Dm644 -t "$pkgdir/usr/share/licenses/apexctl" LICENSE
  install -Dm644 -t "$pkgdir/usr/share/doc/apexctl" README.md
}
