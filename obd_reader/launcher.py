"""Create a launcher with the app icon that points at this project folder.

Run on each start by InstallLinux.sh and InstallWindows.bat, so the launcher always matches
wherever the project was downloaded to.
"""

import os
import subprocess
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox

APP_NAME = "MINI R56 OBD Reader"
LINUX_FILENAME = "mini-r56-obd-reader.desktop"
ROOT_LINK_DESCRIPTION = "a shortcut in the application folder"
PROJECT_DIR = Path(__file__).resolve().parent.parent


def quote_exec(path: Path) -> str:
    escaped = str(path)
    for char in ('\\', '"', '`', '$'):
        escaped = escaped.replace(char, '\\' + char)
    return f'"{escaped}"'


def desktop_entry(project_dir: Path) -> str:
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={APP_NAME}",
        f"Exec={quote_exec(project_dir / 'InstallLinux.sh')}",
        f"Path={project_dir}",
        f"Icon={project_dir / 'assets' / 'icon.png'}",
        "Terminal=false",
        "Categories=Utility;",
    ]
    return "\n".join(lines) + "\n"


def write_linux_launcher(project_dir: Path, applications_dir: Path) -> Path:
    applications_dir.mkdir(parents=True, exist_ok=True)
    target = applications_dir / LINUX_FILENAME
    target.write_text(desktop_entry(project_dir), encoding="utf-8")
    trust_desktop_file(target)
    return target


_WINDOWS_SHORTCUT_SCRIPT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:OBD_LNK);"
    "$s.TargetPath = $env:OBD_TARGET;"
    "$s.WorkingDirectory = $env:OBD_DIR;"
    "$s.IconLocation = $env:OBD_ICON;"
    "$s.Save()"
)


def windows_special_folder(name: str) -> Path:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{name}')"],
        capture_output=True, text=True, check=True,
    )
    return Path(result.stdout.strip())


def write_windows_shortcut(project_dir: Path, target_dir: Path) -> Path:
    shortcut = target_dir / f"{APP_NAME}.lnk"
    env = {
        **os.environ,
        "OBD_LNK": str(shortcut),
        "OBD_TARGET": str(project_dir / "InstallWindows.bat"),
        "OBD_DIR": str(project_dir),
        "OBD_ICON": str(project_dir / "assets" / "icon.ico"),
    }
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", _WINDOWS_SHORTCUT_SCRIPT],
        env=env, check=True,
    )
    return shortcut


def linux_desktop_dir() -> Path:
    try:
        result = subprocess.run(
            ["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, check=True,
        )
        return Path(result.stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return Path.home() / "Desktop"


def trust_desktop_file(path: Path) -> None:
    path.chmod(0o755)
    try:
        subprocess.run(["gio", "set", str(path), "metadata::trusted", "true"], capture_output=True)
    except OSError:
        pass


def confirm(question: str) -> bool:
    root = tk.Tk()
    root.withdraw()
    try:
        return messagebox.askyesno(APP_NAME, question, parent=root)
    except tk.TclError:
        return False
    finally:
        root.destroy()


def offer_link(
    description: str,
    path: Path,
    expected_text: str | None,
    write: Callable[[], Path],
    ask: Callable[[str], bool],
) -> Path | None:
    if path.exists() and (expected_text is None or path.read_text(encoding="utf-8") == expected_text):
        return path
    if not ask(f"Create {description} for MINI R56 OBD Reader?"):
        return None
    return write()


def create_launcher(project_dir: Path = PROJECT_DIR, ask: Callable[[str], bool] = confirm) -> list[Path]:
    if os.name == "nt":
        links = [offer_link(
            ROOT_LINK_DESCRIPTION, project_dir / f"{APP_NAME}.lnk", None,
            lambda: write_windows_shortcut(project_dir, project_dir), ask,
        )]
        for folder, description in (("Desktop", "a Desktop shortcut"), ("Programs", "a Start Menu entry")):
            target_dir = windows_special_folder(folder)
            links.append(offer_link(
                description, target_dir / f"{APP_NAME}.lnk", None,
                lambda target_dir=target_dir: write_windows_shortcut(project_dir, target_dir), ask,
            ))
    else:
        applications_dir = Path.home() / ".local/share/applications"
        desktop_dir = linux_desktop_dir()
        expected = desktop_entry(project_dir)
        links = [
            offer_link(
                ROOT_LINK_DESCRIPTION, project_dir / LINUX_FILENAME, expected,
                lambda: write_linux_launcher(project_dir, project_dir), ask,
            ),
            offer_link(
                "an application menu entry", applications_dir / LINUX_FILENAME, expected,
                lambda: write_linux_launcher(project_dir, applications_dir), ask,
            ),
            offer_link(
                "a Desktop icon", desktop_dir / LINUX_FILENAME, expected,
                lambda: write_linux_launcher(project_dir, desktop_dir), ask,
            ),
        ]
    return [path for path in links if path is not None]


def main() -> None:
    try:
        for path in create_launcher():
            print(f"Launcher created: {path}")
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Could not create launcher (the app will still start): {error}")


if __name__ == "__main__":
    main()
