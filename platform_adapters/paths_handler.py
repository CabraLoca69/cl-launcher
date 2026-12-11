import os
import subprocess


class PathWalker:
    def goto_folder(self, path):
        raise NotImplementedError

    def _folder(self, path: str) -> str:
        if os.path.isdir(path):
            return path

        return os.path.dirname(path)


# ____________WINDOWS______________
class WindowsGoToFolder(PathWalker):
    def goto_folder(self, path: str) -> None:
        os.startfile(self._folder(path))  # type: ignore[attr-defined]


# __________LINUX__________
class LinuxGoToFolder(PathWalker):
    def goto_folder(self, path: str) -> None:
        subprocess.Popen(["xdg-open", self._folder(path)])
