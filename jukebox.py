"""Jukebox del mod: qué canción suena en cada escenario de SoulCalibur II Recomp.

Fuentes de canciones:
  sc2     el bgm.afs de TU disco de SC2 (la ISO o la carpeta con Default.xbe): el exe las toca directo del disco
  sc3     el bgm.afs de TU SoulCalibur III: se copian a guest\\jukebox\\jukebox.afs
  propia  los .wav de tu carpeta de música propia: se convierten a ADX (el formato del juego) y van al mismo jukebox.afs

Lo que lee el exe (v94 o más nuevo): guest\\jukebox\\jukebox.txt, una línea por escenario y variante:
  escenario variante fuente pista nombre      (fuente: sc2 = bgm.afs del disco, jk = jukebox.afs)
"""
import math, os, re, struct, tempfile, wave

SECTOR = 2048
# las variantes de cada escenario de SC2 (1-16; tabla del exe en 0x1a236c, como escenarios_instalar.py)
VARIANTES = (1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 4, 11, 11)
NOMBRES_SC2 = {4: "Capilla (Chapel)", 6: "Cripta egipcia"}   # (los que el código del recomp nombra; el resto, por número)
# la pista de bgm.afs que el juego toca en cada escenario (0xF0360): 1-10 desde 0x1B, 11-14 desde 0x28;
# 15 y 16 eligen según la variante
PISTA_ORIGINAL = {e: 0x1a + e for e in range(1, 11)}
PISTA_ORIGINAL.update({11: 0x28, 12: 0x29, 13: 0x2a, 14: 0x2b})
# las pistas de bgm.afs de SC2 que son música de escenario (de 0xF0360): pista -> (escenario, versión o 0)
PISTAS_SC2 = {pista: (e, 0) for e, pista in PISTA_ORIGINAL.items()}
PISTAS_SC2.update({pista: (15, k) for k, pista in enumerate((0x31, 0x2d, 0x2e, 0x30, 0x2f), 1)})
PISTAS_SC2.update({pista: (16, k) for k, pista in enumerate((0x36, 0x33, 0x34, 0x35), 1)})
# los escenarios de SC3 que ya sé por su música (bgm_stgXXX, el número en hexadecimal)
ESCENARIOS_SC3 = {0x08: "Ling Sheng-Su Temple Ruin", 0x14: "Jyurakudai", 0x18: "Silk Road Ruins"}


def nombre_escenario_sc2(e, nombres=None):
    """El nombre de un escenario de SC2: el que le puso el usuario, el que sé, o su número."""
    n = (nombres or {}).get(str(e)) or NOMBRES_SC2.get(e)
    return ("%d. %s" % (e, n)) if n else "Escenario %d de SC2" % e


def nombre_visible(p, nombres=None):
    """Cómo se muestra una pista. SC2: por su escenario. SC3: por su escenario (número hexadecimal del nombre)."""
    if p.fuente == "sc2" and p.indice in PISTAS_SC2:
        e, k = PISTAS_SC2[p.indice]
        return "Música de " + nombre_escenario_sc2(e, nombres) + (" (versión %d)" % k if k else "")
    if p.fuente == "sc3":
        m = re.search(r"stg([0-9a-f]{2,3})", p.nombre, re.I)
        if m:
            n = int(m.group(1), 16)
            base = os.path.splitext(os.path.basename(p.nombre))[0]
            extra = re.search(r"_v(\d+)$", base)
            version = " (versión %d)" % (int(extra.group(1)) + 1) if extra and extra.group(1) != "0" else ""
            if n in ESCENARIOS_SC3:
                return "%s%s" % (ESCENARIOS_SC3[n], version)
            return "Escenario %d de SC3%s  · %s" % (n, version, base)
    if p.fuente == "propia":
        return os.path.splitext(p.nombre)[0]
    return os.path.splitext(os.path.basename(p.nombre))[0]


# ---------------------------------------------------------------- AFS (también dentro de la ISO de Xbox)

def _xiso_buscar(f, nombre):
    """(offset, tamaño) de un archivo de la raíz de una ISO de Xbox (XDVDFS), o None."""
    base = None
    for b in (0, 0x18300000, 0xFD90000, 0x2080000):
        f.seek(b + 32 * SECTOR)
        if f.read(20) == b"MICROSOFT*XBOX*MEDIA":
            base = b
            break
    if base is None:
        return None
    sector, tam = struct.unpack("<II", f.read(8))
    f.seek(base + sector * SECTOR)
    datos = f.read(tam)
    pila = [0]
    while pila:
        off = pila.pop()
        if off * 4 + 14 > len(datos):
            continue
        izq, der, ini, ftam, attr, nlen = struct.unpack_from("<HHIIBB", datos, off * 4)
        if izq == 0xFFFF and der == 0xFFFF:
            continue
        n = datos[off * 4 + 14: off * 4 + 14 + nlen].decode("latin-1")
        if n.lower() == nombre.lower() and not attr & 0x10:
            return base + ini * SECTOR, ftam
        if izq:
            pila.append(izq)
        if der:
            pila.append(der)
    return None


def ubicar_bgm(ruta):
    """(archivo, offset) del bgm.afs: ruta puede ser el bgm.afs, una carpeta (se busca adentro) o una ISO de Xbox."""
    if not ruta:
        return None
    if os.path.isfile(ruta):
        if ruta.lower().endswith(".afs"):
            return ruta, 0
        if ruta.lower().endswith(".xbe"):
            return ubicar_bgm(os.path.dirname(ruta))
        with open(ruta, "rb") as f:   # (una ISO)
            r = _xiso_buscar(f, "bgm.afs")
        return (ruta, r[0]) if r else None
    if os.path.isdir(ruta):
        for raiz, dirs, archivos in os.walk(ruta):
            if raiz[len(ruta):].count(os.sep) > 4:
                dirs[:] = []
            for a in archivos:
                if a.lower() == "bgm.afs":
                    return os.path.join(raiz, a), 0
            for a in archivos:
                if a.lower().endswith(".iso"):
                    r = ubicar_bgm(os.path.join(raiz, a))
                    if r:
                        return r
    return None


class Pista:
    def __init__(self, fuente, indice, nombre, archivo, offset, tam):
        self.fuente, self.indice, self.nombre = fuente, indice, nombre
        self.archivo, self.offset, self.tam = archivo, offset, tam
        self.segundos = None
        self.titulo = nombre   # (lo que se muestra)

    def leer(self, n=None):
        if self.fuente == "propia":
            return open(self.archivo, "rb").read() if n is None else open(self.archivo, "rb").read(n)
        with open(self.archivo, "rb") as f:
            f.seek(self.offset)
            return f.read(self.tam if n is None else min(n, self.tam))

    @property
    def clave(self):
        return "%s:%s" % (self.fuente, self.nombre) if self.fuente == "propia" else \
            "%s:%d:%s" % (self.fuente, self.indice, self.nombre)


def pistas_afs(fuente, archivo, base=0, filtro=None, indices=None):
    """Las pistas ADX de un AFS (con su nombre si el AFS trae la tabla de nombres). filtro: solo las que lo tienen
    en el nombre (p. ej. "stg": las de los escenarios)."""
    out = []
    with open(archivo, "rb") as f:
        f.seek(base)
        h = f.read(8)
        if h[:3] != b"AFS":
            raise ValueError("%s no es un AFS" % archivo)
        n, = struct.unpack_from("<I", h, 4)
        if not 0 < n < 100000:
            raise ValueError("AFS con %d pistas: raro" % n)
        tabla = f.read(8 * n)
        no, ns = struct.unpack("<II", f.read(8))
        nombres = b""
        if 0 < no and 0 < ns < 10 ** 7:
            f.seek(base + no)
            nombres = f.read(ns)
        for i in range(n):
            o, s = struct.unpack_from("<II", tabla, 8 * i)
            if s < 0x40:
                continue
            nombre = nombres[48 * i:48 * i + 32].split(b"\0")[0].decode("latin1") if len(nombres) >= 48 * (i + 1) else ""
            if filtro and filtro not in nombre.lower():
                continue
            if indices is not None and i not in indices:
                continue
            p = Pista(fuente, i, nombre or "pista_%03d" % i, archivo, base + o, s)
            p.titulo = nombre_visible(p)
            cab = p.leer(0x20)
            if cab[:2] != b"\x80\x00":
                continue
            rate, total = struct.unpack(">II", cab[8:16])
            if rate:
                p.segundos = total / rate
            out.append(p)
    return out


def pistas_propias(carpeta):
    out = []
    if not carpeta or not os.path.isdir(carpeta):
        return out
    for n in sorted(os.listdir(carpeta), key=str.lower):
        if n.lower().endswith(".wav"):
            r = os.path.join(carpeta, n)
            p = Pista("propia", -1, n, r, 0, os.path.getsize(r))
            p.titulo = nombre_visible(p)
            try:
                with wave.open(r) as w:
                    p.segundos = w.getnframes() / w.getframerate()
            except (wave.Error, EOFError, ZeroDivisionError):
                continue   # (no es un WAV PCM que se pueda leer)
            out.append(p)
    return out


# ---------------------------------------------------------------- ADX

def _coefs(hp, rate):
    a = math.sqrt(2) - math.cos(2 * math.pi * hp / rate)
    b = math.sqrt(2) - 1
    c = (a - math.sqrt((a + b) * (a - b))) / b
    return int(c * 8192), int(c * c * -4096)


def adx_a_wav(d, ruta, segundos=40.0):
    """Los primeros segundos de un ADX a un WAV (para escuchar). None si se pudo, o el motivo si no."""
    if d[:2] != b"\x80\x00":
        return "no es ADX"
    off = struct.unpack(">H", d[2:4])[0] + 4
    tipo, bs, bits, ch = d[4], d[5], d[6], d[7]
    rate, total = struct.unpack(">II", d[8:16])
    hp = struct.unpack(">H", d[16:18])[0]
    if tipo not in (3, 4) or bits != 4 or not 1 <= ch <= 2:
        return "ADX tipo %d" % tipo
    if d[0x13] & 8:
        return "ADX cifrado (el juego sí lo toca)"
    k1, k2 = _coefs(hp, rate)
    n = min(total, int(segundos * rate))
    spb = (bs - 2) * 2
    hist = [[0, 0] for _ in range(ch)]
    canales = [[] for _ in range(ch)]
    p, hecho = off, 0
    while hecho < n and p + bs * ch <= len(d):
        for c in range(ch):
            esc = ((d[p] << 8) | d[p + 1]) & 0x1fff
            s1, s2 = hist[c]
            m = canales[c]
            for byte in d[p + 2:p + bs]:
                for nib in (byte >> 4, byte & 15):
                    if nib > 7:
                        nib -= 16
                    v = nib * esc + ((k1 * s1 + k2 * s2) >> 12)
                    v = -32768 if v < -32768 else 32767 if v > 32767 else v
                    m.append(v)
                    s2, s1 = s1, v
            hist[c] = [s1, s2]
            p += bs
        hecho += spb
    n = min(n, len(canales[0]))
    if ch == 1:
        datos = struct.pack("<%dh" % n, *canales[0][:n])
    else:
        mezcla = [0] * (2 * n)
        mezcla[0::2], mezcla[1::2] = canales[0][:n], canales[1][:n]
        datos = struct.pack("<%dh" % (2 * n), *mezcla)
    with wave.open(ruta, "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(rate); w.writeframes(datos)
    return None


def leer_wav(ruta):
    """(canales, rate, [muestras por canal]) de un WAV PCM de 8, 16, 24 o 32 bits."""
    with wave.open(ruta) as w:
        ch, ancho, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        crudo = w.readframes(n)
    if ch > 2:
        raise ValueError("%s tiene %d canales: usa mono o estéreo" % (os.path.basename(ruta), ch))
    if ancho == 2:
        v = struct.unpack("<%dh" % (len(crudo) // 2), crudo)
    elif ancho == 1:
        v = [(b - 128) << 8 for b in crudo]
    elif ancho == 3:
        v = [int.from_bytes(crudo[i + 1:i + 3], "little", signed=True) for i in range(0, len(crudo), 3)]
    elif ancho == 4:
        v = [x >> 16 for x in struct.unpack("<%di" % (len(crudo) // 4), crudo)]
    else:
        raise ValueError("WAV de %d bytes por muestra" % ancho)
    return ch, rate, [list(v[c::ch]) for c in range(ch)]


def codificar_adx(canales, rate, avance=None):
    """ADX (tipo 3, bloques de 18 bytes, versión 3) con bucle de toda la canción, como las pistas del juego."""
    ch, hp, bs, spb = len(canales), 500, 18, 32
    k1, k2 = _coefs(hp, rate)
    total = len(canales[0])
    bloques = (total + spb - 1) // spb
    datos_at = 0x800   # (cabecera de 0x800: el (c)CRI justo antes de los datos)
    cab = bytearray(datos_at)
    cab[0:2] = b"\x80\x00"
    struct.pack_into(">H", cab, 2, datos_at - 4)
    cab[4], cab[5], cab[6], cab[7] = 3, bs, 4, ch
    struct.pack_into(">IIHBB", cab, 8, rate, total, hp, 3, 0)
    fin_bytes = datos_at + bloques * bs * ch
    struct.pack_into(">HHIIIII", cab, 0x14, 0, 1, 1, 0, datos_at, total, fin_bytes)
    cab[datos_at - 6:datos_at] = b"(c)CRI"
    out = bytearray(cab)
    hist = [[0, 0] for _ in range(ch)]
    for b in range(bloques):
        for c in range(ch):
            src = canales[c][b * spb:(b + 1) * spb]
            if len(src) < spb:
                src = src + [0] * (spb - len(src))
            s1, s2 = hist[c]
            # la escala: el error más grande de la predicción (con la historia sin cuantizar, como aproximación)
            t1, t2, mx = s1, s2, 0
            for x in src:
                e = x - ((k1 * t1 + k2 * t2) >> 12)
                if abs(e) > mx:
                    mx = abs(e)
                t2, t1 = t1, x
            esc = min(0x1fff, max(1, (mx + 6) // 7)) if mx else 0
            for _ in range(4):   # (con la historia ya cuantizada el error puede pasarse: se sube la escala)
                a1, a2, nibs, peor = s1, s2, [], 0.0
                for x in src:
                    pred = (k1 * a1 + k2 * a2) >> 12
                    if esc:
                        r = (x - pred) / esc
                        peor = max(peor, abs(r))
                        q = int(round(r))
                        q = -8 if q < -8 else 7 if q > 7 else q
                    else:
                        q = 0
                    v = q * esc + pred
                    v = -32768 if v < -32768 else 32767 if v > 32767 else v
                    nibs.append(q & 15)
                    a2, a1 = a1, v
                if peor <= 7.5 or esc >= 0x1fff:
                    break
                esc = min(0x1fff, int(esc * peor / 7.0) + 1)
            s1, s2 = a1, a2
            hist[c] = [s1, s2]
            out += struct.pack(">H", esc)
            out += bytes((nibs[i] << 4) | nibs[i + 1] for i in range(0, spb, 2))
        if avance and b % 2000 == 0:
            avance(b / bloques)
    out += b"\x80\x01\x00\x0e" + bytes(14)   # (el bloque de fin)
    out += bytes((-len(out)) % 0x800)
    return bytes(out)


def wav_a_adx(ruta, cache, avance=None):
    """El ADX de un WAV propio, guardado en cache (solo se convierte otra vez si el WAV cambia)."""
    st = os.stat(ruta)
    os.makedirs(cache, exist_ok=True)
    clave = "%s_%d_%d.adx" % (os.path.splitext(os.path.basename(ruta))[0][:40], st.st_size, int(st.st_mtime))
    destino = os.path.join(cache, clave)
    if os.path.exists(destino):
        return open(destino, "rb").read()
    ch, rate, canales = leer_wav(ruta)
    if not 8000 <= rate <= 96000:
        raise ValueError("%s: frecuencia rara (%d Hz)" % (os.path.basename(ruta), rate))
    adx = codificar_adx(canales, rate, avance)
    open(destino, "wb").write(adx)
    return adx


def escribir_afs(ruta, pistas):
    """Un AFS con las pistas (nombre, datos): cabecera, tabla, datos cada 0x800 y la tabla de nombres."""
    n = len(pistas)
    at = (8 + 8 * n + 8 + 0x7ff) & ~0x7ff
    tabla, partes, pos = [], [], at
    for nombre, d in pistas:
        tabla.append((pos, len(d)))
        partes.append(d + bytes((-len(d)) % 0x800))
        pos += len(partes[-1])
    nombres = b"".join(nombre.encode("latin1", "replace")[:31].ljust(32, b"\0") + bytes(12) + struct.pack("<I", len(d))
                       for nombre, d in pistas)
    cab = b"AFS\0" + struct.pack("<I", n) + b"".join(struct.pack("<II", o, z) for o, z in tabla)
    cab += struct.pack("<II", pos, len(nombres))
    with open(ruta, "wb") as f:
        f.write(cab + bytes(at - len(cab)))
        for p in partes:
            f.write(p)
        f.write(nombres + bytes((-len(nombres)) % 0x800))


# ---------------------------------------------------------------- escenarios y lo elegido

def escenarios(carpeta_guest, nombres=None):
    """[(clave, nombre, [(escenario, variante), ...])]: los 16 de SC2 (todas sus variantes) y los nuevos de SC3."""
    out = []
    for e in range(1, 17):
        nombre = nombre_escenario_sc2(e, nombres)
        if VARIANTES[e] > 1:
            nombre += " (%d variantes)" % VARIANTES[e]
        out.append(("sc2:%d" % e, nombre, [(e, v) for v in range(VARIANTES[e])]))
    lista = os.path.join(carpeta_guest, "escenarios", "escenarios.txt")
    if os.path.exists(lista):
        for linea in open(lista, encoding="utf-8", errors="replace"):
            if linea.startswith("#"):
                continue
            p = linea.split(None, 4)
            if len(p) == 5:
                host, var = int(p[0]), int(p[1])
                out.append(("nuevo:%d:%d" % (host, var), "SC3: " + p[4].strip(), [(host, var)]))
    return out


def aplicar(carpeta_guest, elegidos, pistas, cache, log=print, avance=None):
    """Escribe guest\\jukebox (jukebox.afs y jukebox.txt). elegidos: {clave de escenario: clave de pista}.
    pistas: {clave de pista: Pista}. Sin nada elegido, borra el jukebox (cada escenario vuelve a su música)."""
    carpeta = os.path.join(carpeta_guest, "jukebox")
    esc = {k: lugares for k, _, lugares in escenarios(carpeta_guest)}
    validos = {k: v for k, v in elegidos.items() if k in esc and v in pistas}
    if not validos:
        if os.path.isdir(carpeta):
            for n in os.listdir(carpeta):
                os.remove(os.path.join(carpeta, n))
            os.rmdir(carpeta)
        log("Jukebox vacío: cada escenario toca su música de siempre.")
        return
    os.makedirs(carpeta, exist_ok=True)
    propias, en_afs = [], {}
    for clave_p in dict.fromkeys(validos.values()):
        p = pistas[clave_p]
        if p.fuente == "sc2":
            continue
        if p.fuente == "sc3":
            datos = p.leer()
        else:
            log("Convirtiendo %s a ADX (la primera vez tarda; queda guardado)..." % p.nombre)
            datos = wav_a_adx(p.archivo, cache, avance)
        en_afs[clave_p] = len(propias)
        propias.append((os.path.splitext(p.nombre)[0], datos))
    ruta_afs = os.path.join(carpeta, "jukebox.afs")
    if propias:
        escribir_afs(ruta_afs, propias)
        log("jukebox.afs: %d canciones (%.1f MB)" % (len(propias), os.path.getsize(ruta_afs) / 1e6))
    elif os.path.exists(ruta_afs):
        os.remove(ruta_afs)
    lineas = ["# jukebox (instalador del mod): escenario variante fuente pista nombre"]
    for k, clave_p in validos.items():
        p = pistas[clave_p]
        fuente, pista = ("sc2", p.indice) if p.fuente == "sc2" else ("jk", en_afs[clave_p])
        for host, var in esc[k]:
            lineas.append("%d %d %s %d %s" % (host, var, fuente, pista, p.nombre[:40].replace("\n", " ")))
        log("  %s -> %s" % (k, p.nombre))
    open(os.path.join(carpeta, "jukebox.txt"), "w", encoding="utf-8").write("\n".join(lineas) + "\n")
    log("Jukebox listo: %d escenario(s) con canción elegida (necesita el exe v94 o más nuevo)." % len(validos))


def preparar_escucha(p, segundos=40.0):
    """Un WAV temporal para escuchar la pista (los primeros segundos). (ruta, None) o (None, motivo)."""
    if p.fuente == "propia":
        return p.archivo, None
    tmp = os.path.join(tempfile.gettempdir(), "sc2mod_escucha.wav")
    d = p.leer(0x800 + int(segundos * 48000 * 2 * 18 / 32) + 0x1000)
    motivo = adx_a_wav(d, tmp, segundos)
    return (None, motivo) if motivo else (tmp, None)
