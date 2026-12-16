# Stack Renamer

![Stack Renamer banner with a stacked-file icon and the tagline “Bulk file renaming for Linux”](docs/images/stack-renamer-banner.png)

Stack Renamer is a Linux desktop app for renaming files in batches. Combine
rules and inspect the proposed names before applying them.

## Screenshots

![Fullscreen Stack Renamer with all rename modules across the top and a live preview below showing draft- replaced with review- in 12 filenames](docs/images/stack-renamer-wide.png)

![Stack Renamer tiled on the left half of the display, with a teal horizontal scrollbar under the rename modules and the white 12-file preview below](docs/images/stack-renamer-narrow.png)

## Requirements

- Linux with glibc. The destination filesystem must support
  `renameat2` with `RENAME_NOREPLACE` for safe renaming.
- Python 3.10 or newer and PySide6 for the Qt 6 desktop interface. PySide6 is a
  separate runtime dependency supplied by your distribution or Python
  environment under its own license. Python 3.10 also requires `tomli` to read
  Omarchy palettes.
- The Arch package also depends on `hicolor-icon-theme` for its launcher icons.

## Run the Linux archive

With Python 3.10 or newer and PySide6 installed for the `python3` on your PATH
(plus `tomli` on Python 3.10), extract the archive and run the included launcher.

```bash
tar -xzf stack-renamer-0.2.1-linux.tar.gz
cd stack-renamer-0.2.1-linux
./stack-renamer
```

If you have already extracted the archive, run `./stack-renamer` from the
extracted directory.

## Install the Python source distribution

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./stack_renamer-0.2.1.tar.gz
stack-renamer
```

pip installs PySide6 and, on Python 3.10, tomli into the virtual environment.

## Build and install on Arch Linux

With Arch's `devtools` installed, prepare the local source archive and build
in a clean chroot from the project directory. The PKGBUILD checks the archive
checksum and runs the tests.

```bash
mkdir -p dist
cp PKGBUILD stack-renamer.install dist/
tar --sort=name --mtime=@0 --owner=0 --group=0 --mode=644 \
  -cf dist/stack-renamer.tar LICENSE bulk_file_renamer.py stack-renamer.desktop \
  icons/stack-renamer.svg.tpl icons/hicolor/256x256/apps/stack-renamer.png tests/*.py
(cd dist && extra-x86_64-build -- -l stack-renamer -T)
sudo pacman -U ./dist/stack-renamer-0.2.1-2-any.pkg.tar.zst
```

Open **Stack Renamer** from the app menu or run `stack-renamer`. To remove the
package, run `sudo pacman -R stack-renamer`.

### Launcher icon

On Omarchy 4.6, the Arch package follows the active palette with the Arcade
and Papercraft icon sets. Change themes or icon sets normally. Omarchy
refreshes the launcher automatically and keeps user overrides. Original,
sets without a Stack Renamer icon, and other desktops use the full-color
icon by default. The app window always uses the original PNG.

## Preview and rename

1. Select **Add Files** or **Add Folder**. Add Folder loads files in the chosen
   folder without recursing into subfolders. Clear a row's **Use** checkbox
   to skip it.
2. Set a rule, such as a prefix in **Add**, and wait for the **Preview** and
   **Status** columns to update. Review the proposed names and fix any invalid
   names, duplicate destinations, or conflicts with existing files.
3. Select **Rename Files** and confirm. Stack Renamer checks the destinations
   again before confirmation and uses atomic no-overwrite moves when applying
   the batch.

## License and artwork

The project code is licensed under the [MIT License](LICENSE). The launcher
icon was generated with ChatGPT. No claim of exclusive copyright is made in
the icon artwork.
