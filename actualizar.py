"""Actualización del propio instalador desde los Releases de GitHub.

Cada versión se publica como un Release con la etiqueta vN (publicar.bat) y dos archivos:
  "SC2 Mod Instalador.exe"   el programa empaquetado (lo baja quien usa el .exe)
  sc2_mod_instalador.zip     los .py/.pyw (lo baja quien abre el instalador con Python, abrir_sin_exe.bat)
Al abrir, el instalador pregunta por el último Release; si su número es mayor que VERSION ofrece actualizar.
"""
import json, os, re, shutil, subprocess, sys, tempfile, urllib.request, zipfile

REPO = "KyriosZephyros/sc2_mod_instalador_v1"
API = "https://api.github.com/repos/%s/releases/latest"
ASSET_EXE = "SC2 Mod Instalador.exe"
ASSET_ZIP = "sc2_mod_instalador.zip"


def _pedir(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "sc2-mod-instalador",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def empaquetado():
    return bool(getattr(sys, "frozen", False))


def ultima(repo=REPO, api=None):
    """{"version": N, "etiqueta", "notas", "url" (del archivo que sirve para esta forma de correr)} o None
    (sin internet, sin Releases, repo privado...: no se avisa nada)."""
    try:
        with _pedir((api or API) % repo) as r:
            d = json.load(r)
    except Exception:
        return None
    m = re.search(r"(\d+)", d.get("tag_name") or "")
    if not m:
        return None
    buscado = ASSET_EXE if empaquetado() else ASSET_ZIP
    url = next((a.get("browser_download_url") for a in d.get("assets", []) if a.get("name") == buscado), None)
    if not url:
        return None
    return {"version": int(m.group(1)), "etiqueta": d.get("tag_name"), "notas": (d.get("body") or "").strip(),
            "url": url, "pagina": d.get("html_url")}


def bajar(url, destino, avance=None):
    with _pedir(url, timeout=30) as r, open(destino, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        hecho = 0
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            f.write(b)
            hecho += len(b)
            if avance and total:
                avance(hecho / total)
    return destino


def limpiar_viejo():
    """Borra el .exe viejo que quedó de la última actualización (no se puede borrar mientras corre)."""
    if empaquetado():
        viejo = sys.executable + ".viejo"
        try:
            if os.path.exists(viejo):
                os.remove(viejo)
        except OSError:
            pass


def aplicar(info, avance=None):
    """Baja la versión nueva, reemplaza este programa y lo vuelve a abrir. Devuelve el comando para abrirlo
    (quien llama cierra la ventana y lo ejecuta)."""
    if empaquetado():
        actual = sys.executable
        nuevo = actual + ".nuevo"
        bajar(info["url"], nuevo, avance)
        if os.path.getsize(nuevo) < 1_000_000:
            os.remove(nuevo)
            raise RuntimeError("el archivo bajado es demasiado chico: no lo uso")
        viejo = actual + ".viejo"
        if os.path.exists(viejo):
            os.remove(viejo)
        os.replace(actual, viejo)   # (Windows deja renombrar un .exe en uso, no borrarlo)
        os.replace(nuevo, actual)
        return [actual]
    carpeta = os.path.dirname(os.path.abspath(sys.argv[0]))
    tmp = os.path.join(tempfile.gettempdir(), "sc2mod_actualizacion.zip")
    bajar(info["url"], tmp, avance)
    with zipfile.ZipFile(tmp) as z:
        nombres = z.namelist()
        if "instalador_mods.pyw" not in [n.rsplit("/", 1)[-1] for n in nombres]:
            raise RuntimeError("el zip bajado no trae instalador_mods.pyw")
        for n in nombres:
            if n.endswith("/") or ".." in n or os.path.isabs(n):
                continue
            destino = os.path.join(carpeta, n.rsplit("/", 1)[-1])
            with z.open(n) as src, open(destino + ".nuevo", "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.replace(destino + ".nuevo", destino)
    os.remove(tmp)
    return [sys.executable, os.path.join(carpeta, "instalador_mods.pyw")]


def reabrir(comando):
    flags = 0x00000008 if os.name == "nt" else 0   # (DETACHED_PROCESS)
    subprocess.Popen(comando, close_fds=True, creationflags=flags)
