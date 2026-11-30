IGNORE_KEYWORDS = (
    "vc_redist",
    "unins",
    "setup",
    "install",
    "dxsetup",
    "report",
    "dotnet",
    "readme",
    "helper",
    "support",
    "launcher",
    "win64",
)

IGNORE_DIRS = {
    "_commonredist",
    "redist",
    "__pycache__",
    ".git",
    "node_modules",
    "shadercache",
    "compatdata",  # prefijos de Proton: llenos de .exe de Windows
    "downloading",
    "temp",
    "workshop",
}


def keyword(key: str) -> bool:
    # para keywords: true si hay que skipear, false si no
    return any(k in key.lower() for k in IGNORE_KEYWORDS)
