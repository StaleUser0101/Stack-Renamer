pkgname=stack-renamer
pkgver=0.2.0
pkgrel=1
pkgdesc='Desktop bulk file renamer with a live preview'
arch=('any')
url='https://github.com/StaleUser0101/stack-renamer'
license=('MIT')
depends=('glibc' 'python' 'pyside6' 'hicolor-icon-theme')
options=('!strip' '!debug')

check() {
  cd "$startdir"
  /usr/bin/python3 -c 'from PySide6 import QtWidgets'
  QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME= PYTHONDONTWRITEBYTECODE=1 \
    /usr/bin/python3 -m unittest discover -s tests -v
}

package() {
  local appdir="$pkgdir/usr/lib/$pkgname"
  local icons="$pkgdir/usr/share/icons/hicolor"
  local window_icon="256x256/apps/$pkgname.png"
  local size

  install -d "$appdir" "$pkgdir/usr/bin" "$pkgdir/usr/share/applications"
  sed '1c#!/usr/bin/python3' "$startdir/bulk_file_renamer.py" > "$appdir/bulk_file_renamer.py"
  chmod 755 "$appdir/bulk_file_renamer.py"
  ln -s "../lib/$pkgname/bulk_file_renamer.py" "$pkgdir/usr/bin/$pkgname"

  for size in 32 48 64 128 256; do
    install -Dm644 "$startdir/icons/hicolor/${size}x${size}/apps/$pkgname.png" \
      "$icons/${size}x${size}/apps/$pkgname.png"
  done
  install -d "$appdir/icons/hicolor/${window_icon%/*}"
  ln -s "../../../../../../share/icons/hicolor/$window_icon" \
    "$appdir/icons/hicolor/$window_icon"
  install -Dm644 "$startdir/LICENSE" "$pkgdir/usr/share/licenses/$pkgname/LICENSE"

  # Use system paths so the packaged menu entry resolves its own command and icon.
  sed -e "s|^Exec=.*|Exec=/usr/bin/$pkgname|" \
      -e "s|^TryExec=.*|TryExec=/usr/bin/$pkgname|" \
      -e "s|^Icon=.*|Icon=/usr/share/icons/hicolor/$window_icon|" \
      "$startdir/$pkgname.desktop" > "$pkgdir/usr/share/applications/$pkgname.desktop"
}
