pkgname=stack-renamer
pkgver=0.2.1
pkgrel=2
install=stack-renamer.install
pkgdesc='Desktop bulk file renamer with a live preview'
arch=('any')
url='https://github.com/StaleUser0101/stack-renamer'
license=('MIT')
depends=('glibc' 'python' 'pyside6' 'hicolor-icon-theme')
options=('!strip' '!debug')

source=('stack-renamer.tar')
sha256sums=('6e192dfe51725180060d72377db0e99d99b97e64c635cff708c511846cdfbd8e')

check() {
  cd "$srcdir"
  /usr/bin/python3 -c 'from PySide6 import QtWidgets'
  QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME= PYTHONDONTWRITEBYTECODE=1 \
    /usr/bin/python3 -m unittest discover -s tests -v
}

package() {
  local appdir="$pkgdir/usr/lib/$pkgname"
  local icons="$pkgdir/usr/share/icons/hicolor"
  local window_icon="256x256/apps/$pkgname.png"
  local set

  install -d "$appdir" "$pkgdir/usr/bin" "$pkgdir/usr/share/applications"
  sed '1c#!/usr/bin/python3' "$srcdir/bulk_file_renamer.py" > "$appdir/bulk_file_renamer.py"
  chmod 755 "$appdir/bulk_file_renamer.py"
  ln -s "../lib/$pkgname/bulk_file_renamer.py" "$pkgdir/usr/bin/$pkgname"

  # Exact-size launcher PNGs can take priority over the scalable theme icon.
  install -Dm644 "$srcdir/icons/hicolor/$window_icon" "$icons/$window_icon"
  for set in arcade papercraft; do
    install -Dm644 "$srcdir/icons/$pkgname.svg.tpl" \
      "$pkgdir/usr/share/omarchy/icons/$set/$pkgname.svg.tpl"
  done
  install -d "$appdir/icons/hicolor/${window_icon%/*}"
  ln -s "../../../../../../share/icons/hicolor/$window_icon" \
    "$appdir/icons/hicolor/$window_icon"
  install -Dm644 "$srcdir/LICENSE" "$pkgdir/usr/share/licenses/$pkgname/LICENSE"

  # Keep the icon name for theme lookup and pin the packaged executable.
  sed -e "s|^Exec=.*|Exec=/usr/bin/$pkgname|" \
      -e "s|^TryExec=.*|TryExec=/usr/bin/$pkgname|" \
      "$srcdir/$pkgname.desktop" > "$pkgdir/usr/share/applications/$pkgname.desktop"
}
