#!/usr/bin/env python3
"""Instalador del mod de SoulCalibur II Recomp (Soki + escenarios de SC3 + exe del mod), con ventana.

Reemplaza los comandos de PowerShell: eliges los .zip que te llegan (o la carpeta donde los guardas) y aprietas Instalar.
Reconoce cada zip por lo que trae adentro:
  soulcalibur2.exe          -> exe del mod (se copia a la carpeta del juego, con respaldo del anterior)
  soki_instalar.py          -> Soki (personaje)
  escenarios_instalar.py    -> escenarios de SC3 (la música sale de TU copia de SC3)

Doble clic para abrir. Para hacerlo .exe: crear_exe.bat (una sola vez; los zips nuevos no requieren rehacerlo).
"""
import contextlib, hashlib, importlib.util, json, os, queue, re, shutil, struct, sys, tempfile, threading, time, \
    traceback, zipfile  # (hashlib y struct: los usan los instaladores que se cargan desde los zips)
import actualizar, jukebox

VERSION = 8
TIPOS = {"exe": "Exe del mod", "soki": "Soki", "escenarios": "Escenarios SC3"}
ORDEN = ("exe", "soki", "escenarios")   # Soki rehace el archivo de invitados: los escenarios van después


# ---------------------------------------------------------------- rutas y configuración

def appdata():
    return os.environ.get("APPDATA", os.path.expanduser("~"))


def carpeta_config():
    c = os.path.join(appdata(), "SC2 Mod Instalador")
    os.makedirs(c, exist_ok=True)
    return c


def ruta_olk():
    return os.path.join(appdata(), "Soulcalibur II", "guest", "guests-root.olk")


def cargar_config():
    p = os.path.join(carpeta_config(), "config.json")
    cfg = {"juego": r"A:\Soulcalibur 2 new proyect", "sc3": "", "paquetes": r"A:\Soulcalibur 2 guests proyect\Stages",
           "instalado": {}}
    if os.path.exists(p):
        try:
            cfg.update(json.load(open(p, encoding="utf-8")))
        except (OSError, ValueError):
            pass
    for k, v in (("juego", ""), ("paquetes", os.path.join(os.path.expanduser("~"), "Downloads"))):
        if cfg[k] and not os.path.isdir(cfg[k]):
            cfg[k] = v if os.path.isdir(v) else ""
    return cfg


def guardar_config(cfg):
    json.dump(cfg, open(os.path.join(carpeta_config(), "config.json"), "w", encoding="utf-8"), indent=1,
              ensure_ascii=False)


# ---------------------------------------------------------------- paquetes (zips)

class Paquete:
    """Un zip de una mejora: su tipo (exe / soki / escenarios) y su versión (del nombre, p. ej. escenarios_v77.zip)."""

    def __init__(self, ruta):
        self.ruta = ruta
        self.nombre = os.path.basename(ruta)
        self.tipo, self.dentro = None, None
        with zipfile.ZipFile(ruta) as z:
            for n in z.namelist():
                base = n.rsplit("/", 1)[-1].lower()
                if base == "soulcalibur2.exe":
                    self.tipo, self.dentro = "exe", n
                elif base == "soki_instalar.py":
                    self.tipo, self.dentro = "soki", n
                elif base == "escenarios_instalar.py":
                    self.tipo, self.dentro = "escenarios", n
                if self.tipo:
                    break
        m = re.search(r"v(\d+)", self.nombre, re.I)
        self.version = int(m.group(1)) if m else 0

    def __repr__(self):
        return "%s (%s v%d)" % (self.nombre, self.tipo, self.version)


def leer_paquete(ruta):
    try:
        p = Paquete(ruta)
        return p if p.tipo else None
    except (zipfile.BadZipFile, OSError):
        return None


def buscar_paquetes(carpeta):
    """Todos los zips reconocidos de una carpeta, el más nuevo de cada tipo primero."""
    if not carpeta or not os.path.isdir(carpeta):
        return []
    hallados = []
    for n in os.listdir(carpeta):
        if n.lower().endswith(".zip"):
            p = leer_paquete(os.path.join(carpeta, n))
            if p:
                hallados.append(p)
    hallados.sort(key=lambda p: (ORDEN.index(p.tipo), -p.version, -os.path.getmtime(p.ruta)))
    return hallados


def mas_nuevos(paquetes):
    vistos = {}
    for p in paquetes:
        vistos.setdefault(p.tipo, p)
    return [vistos[t] for t in ORDEN if t in vistos]


def cargar_modulo(ruta_py, nombre):
    """Carga un instalador (soki_instalar.py / escenarios_instalar.py) desde la carpeta donde se extrajo."""
    spec = importlib.util.spec_from_file_location("%s_%d" % (nombre, int(time.time() * 1000)), ruta_py)
    mod = importlib.util.module_from_spec(spec)
    viejo = sys.argv
    sys.argv = [ruta_py]   # (los instaladores leen sus opciones de sys.argv al cargarse)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.argv = viejo
    return mod


# ---------------------------------------------------------------- las acciones

class Instalador:
    """Toda la lógica, sin ventana (así se puede probar sola). Escribe su registro con print."""

    def __init__(self, cfg):
        self.cfg = cfg

    def _olk(self):
        r = ruta_olk()
        if not os.path.exists(r):
            raise SystemExit("No encuentro %s.\nAbre el juego una vez (el launcher arma los invitados) y vuelve a "
                             "intentar." % r)
        return r

    def _guardar_copia(self, p):
        """Una copia del zip instalado, para volver a aplicarlo (p. ej. los escenarios después de reinstalar a Soki)."""
        dest = os.path.join(carpeta_config(), "instalados")
        os.makedirs(dest, exist_ok=True)
        final = os.path.join(dest, p.tipo + ".zip")
        if p.tipo == "exe":
            final = ""   # (el exe tiene su respaldo en la carpeta del juego)
        elif os.path.abspath(p.ruta) != os.path.abspath(final):
            shutil.copyfile(p.ruta, final)
        self.cfg["instalado"][p.tipo] = {"nombre": p.nombre, "version": p.version, "copia": final,
                                         "fecha": time.strftime("%Y-%m-%d %H:%M")}
        guardar_config(self.cfg)

    def instalar(self, p, reponer=True):
        print("\n=== %s: %s ===" % (TIPOS[p.tipo], p.nombre))
        getattr(self, "_instalar_" + p.tipo)(p)
        self._guardar_copia(p)
        if p.tipo == "soki" and reponer:
            self._reponer_escenarios("Soki rehízo el archivo de invitados")

    def _reponer_escenarios(self, motivo):
        """El instalador de Soki parte de su respaldo: los escenarios se van, así que se vuelven a poner."""
        info = self.cfg["instalado"].get("escenarios")
        if info and os.path.exists(info["copia"]):
            print("\n%s: vuelvo a poner los escenarios (%s)." % (motivo, info["nombre"]))
            self._instalar_escenarios(Paquete(info["copia"]))

    def _instalar_exe(self, p):
        juego = self.cfg.get("juego")
        if not juego or not os.path.isdir(juego):
            raise SystemExit("Elige primero la carpeta del juego (donde está soulcalibur2.exe).")
        destino = os.path.join(juego, "soulcalibur2.exe")
        if not os.path.exists(destino):
            raise SystemExit("En %s no está soulcalibur2.exe: ¿es la carpeta correcta?" % juego)
        original = os.path.join(juego, "soulcalibur2.ORIGINAL.exe")
        if not os.path.exists(original):
            shutil.copyfile(destino, original)
            print("Respaldo del exe original:", original)
        else:
            shutil.copyfile(destino, os.path.join(juego, "soulcalibur2.ANTERIOR.exe"))
            print("Respaldo del exe que había: soulcalibur2.ANTERIOR.exe")
        tmp = destino + ".nuevo"
        with zipfile.ZipFile(p.ruta) as z, z.open(p.dentro) as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        try:
            os.replace(tmp, destino)
        except PermissionError:
            os.remove(tmp)
            raise SystemExit("No pude reemplazar soulcalibur2.exe: cierra el juego y vuelve a intentar.")
        print("Listo: exe instalado en", destino)

    def _extraer(self, p, carpeta):
        with zipfile.ZipFile(p.ruta) as z:
            for n in z.namelist():
                limpio = os.path.normpath(n)
                if limpio.startswith("..") or os.path.isabs(limpio):
                    raise SystemExit("El zip %s trae rutas raras: no lo uso." % p.nombre)
            z.extractall(carpeta)
        return os.path.join(carpeta, p.dentro)

    def _instalar_soki(self, p):
        olk = self._olk()
        with tempfile.TemporaryDirectory(prefix="sc2mod_") as tmp:
            mod = cargar_modulo(self._extraer(p, tmp), "soki_instalar")
            mod.instalar(olk)

    def _instalar_escenarios(self, p):
        olk = self._olk()
        sc3 = self.cfg.get("sc3") or None
        if not sc3:
            print("Aviso: sin carpeta de SC3 elegida: si ya había música instalada se conserva; si no, suena la del "
                  "escenario anfitrión.")
        with tempfile.TemporaryDirectory(prefix="sc2mod_") as tmp:
            mod = cargar_modulo(self._extraer(p, tmp), "escenarios_instalar")
            mod.instalar(olk, sc3)

    def quitar(self, tipo):
        print("\n=== Quitar: %s ===" % TIPOS[tipo])
        if tipo == "exe":
            juego = self.cfg.get("juego") or ""
            original = os.path.join(juego, "soulcalibur2.ORIGINAL.exe")
            if not os.path.exists(original):
                raise SystemExit("No hay respaldo del exe original en la carpeta del juego.")
            try:
                shutil.copyfile(original, os.path.join(juego, "soulcalibur2.exe"))
            except PermissionError:
                raise SystemExit("No pude reemplazar soulcalibur2.exe: cierra el juego y vuelve a intentar.")
            print("Listo: volviste al exe original.")
        else:
            info = self.cfg["instalado"].get(tipo)
            if not info or not os.path.exists(info["copia"]):
                raise SystemExit("No tengo registro de %s instalado con este programa." % TIPOS[tipo])
            p = Paquete(info["copia"])
            with tempfile.TemporaryDirectory(prefix="sc2mod_") as tmp:
                mod = cargar_modulo(self._extraer(p, tmp), p.dentro.rsplit("/", 1)[-1][:-3])
                mod.quitar(self._olk())
            if tipo == "soki":
                self._reponer_escenarios("El archivo volvió a como estaba sin Soki")
        self.cfg["instalado"].pop(tipo, None)
        guardar_config(self.cfg)


# ---------------------------------------------------------------- lo que ya está instalado (aunque sea sin este programa)

def carpeta_guest():
    return os.path.join(appdata(), "Soulcalibur II", "guest")


_exe_cache = {}


def version_exe(juego):
    """La versión del exe del mod (lee "exe vNN (" adentro del soulcalibur2.exe), o None."""
    r = os.path.join(juego or "", "soulcalibur2.exe")
    try:
        st = os.stat(r)
    except OSError:
        return None
    clave = (r, st.st_size, st.st_mtime)
    if clave not in _exe_cache:
        with open(r, "rb") as f:
            datos = f.read()
        # (la línea "exe vNN (1.1.0), stages from" del registro; otros textos del exe pueden traer números viejos)
        m = re.search(rb"exe v(\d+) \([^)]*\), stages from", datos)
        versiones = [int(m.group(1))] if m else [int(x) for x in re.findall(rb"exe v(\d+) \(", datos)]
        _exe_cache.clear()
        _exe_cache[clave] = max(versiones) if versiones else 0   # (0: un exe sin escenarios: el original u otro)
    return _exe_cache[clave]


def soki_presente():
    """True si el archivo de invitados tiene a Soki (/4 pasa del bloque 25), None si no hay archivo."""
    try:
        with open(ruta_olk(), "rb") as f:
            h = f.read(0x20)
            if h[4:8] != b"olnk":
                return None
            n, = struct.unpack_from("<I", h, 0)
            cab, = struct.unpack_from("<I", h, 0x10)
            if n < 5:
                return None
            f.seek(0x20 + 16 * 4)
            off, = struct.unpack("<I", f.read(4))
            f.seek(cab + off)
            n4, = struct.unpack("<I", f.read(4))
            return n4 > 46 + 39 * 26
    except OSError:
        return None


def escenarios_instalados():
    """(versión, [nombres]) de los escenarios nuevos instalados, o (None, [])."""
    c = os.path.join(carpeta_guest(), "escenarios")
    try:
        v = json.load(open(os.path.join(c, "instalado.json"))).get("version")
    except (OSError, ValueError):
        return None, []
    nombres = []
    try:
        for linea in open(os.path.join(c, "escenarios.txt"), encoding="utf-8", errors="replace"):
            partes = linea.split(None, 4)
            if not linea.startswith("#") and len(partes) == 5:
                nombres.append(partes[4].strip())
    except OSError:
        pass
    return v, nombres


# ---------------------------------------------------------------- la pestaña Jukebox

def armar_jukebox(tab, cfg, cola, trabajar, todos_botones, pad, ir_a_ajustes, esta_ocupado):
    """Izquierda los escenarios, derecha las canciones (buscar, filtrar por fuente, escuchar). «Usar en el escenario»
    asigna y guarda solo (sin paso aparte)."""
    import tkinter as tk
    from tkinter import messagebox, ttk
    try:
        import winsound
    except ImportError:
        winsound = None
    cfg.setdefault("jukebox", {})
    cfg.setdefault("nombres_sc2", {})
    pistas = {}   # clave -> jukebox.Pista
    cargadas = [False]
    listas_cargadas = []   # [(fuente, titulo, [pistas], aviso)]

    arriba = ttk.Frame(tab)
    arriba.pack(fill="x", padx=10, pady=(8, 2))
    ttk.Label(arriba, text="Marca un escenario, escucha canciones y aprieta «Usar en el escenario». Se guarda solo.\n"
                           "Doble clic en un escenario de SC2 para ponerle su nombre.",
              style="Paso.TLabel").pack(side="left")
    ttk.Button(arriba, text="Carpetas…", command=ir_a_ajustes).pack(side="right")
    ttk.Button(arriba, text="↻ Recargar canciones", command=lambda: cargar()).pack(side="right", padx=6)

    medio = ttk.PanedWindow(tab, orient="horizontal")
    medio.pack(fill="both", expand=True, **pad)
    izq = ttk.LabelFrame(medio, text=" Escenarios ")
    der = ttk.LabelFrame(medio, text=" Canciones ")
    medio.add(izq, weight=1)
    medio.add(der, weight=1)

    # --- escenarios
    esc = ttk.Treeview(izq, columns=("cancion",), show="tree headings", selectmode="extended")
    esc.heading("#0", text="Escenario"); esc.column("#0", width=230)
    esc.heading("cancion", text="Suena"); esc.column("cancion", width=190)
    b1 = ttk.Scrollbar(izq, orient="vertical", command=esc.yview)
    esc.configure(yscrollcommand=b1.set)
    esc.tag_configure("elegida", foreground="#0a5bd8")
    esc.tag_configure("grupo", font=("Segoe UI", 9, "bold"))
    b1.pack(side="right", fill="y")
    esc.pack(side="left", fill="both", expand=True)

    # --- canciones: buscar y filtrar
    filtros = ttk.Frame(der)
    filtros.pack(fill="x", padx=4, pady=4)
    ttk.Label(filtros, text="Buscar:").pack(side="left")
    buscar = tk.StringVar()
    ttk.Entry(filtros, textvariable=buscar, width=18).pack(side="left", padx=(4, 10))
    fuente_v = tk.StringVar(value="todas")
    for valor, texto in (("todas", "Todas"), ("sc2", "SC2"), ("sc3", "SC3"), ("propia", "Tuyas")):
        ttk.Radiobutton(filtros, text=texto, value=valor, variable=fuente_v,
                        command=lambda: mostrar_canciones()).pack(side="left", padx=2)
    lista_can = ttk.Frame(der)
    lista_can.pack(fill="both", expand=True)
    can = ttk.Treeview(lista_can, columns=("dur",), show="tree headings", selectmode="browse")
    can.heading("#0", text="Canción"); can.column("#0", width=280)
    can.heading("dur", text="Duración"); can.column("dur", width=65, anchor="center")
    b2 = ttk.Scrollbar(lista_can, orient="vertical", command=can.yview)
    can.configure(yscrollcommand=b2.set)
    can.tag_configure("grupo", font=("Segoe UI", 9, "bold"))
    can.tag_configure("aviso", foreground="#888")
    can.tag_configure("actual", foreground="#0a5bd8")
    b2.pack(side="right", fill="y")
    can.pack(side="left", fill="both", expand=True)

    # --- reproductor y acciones
    barra = ttk.Frame(tab)
    barra.pack(fill="x", **pad)
    b_esc = ttk.Button(barra, text="▶ Escuchar canción", command=lambda: escuchar())
    b_esc.pack(side="left", padx=(0, 4))
    b_det = ttk.Button(barra, text="■ Detener", command=lambda: detener())
    b_det.pack(side="left")
    b_suya = ttk.Button(barra, text="▶ La del escenario", command=lambda: escuchar_la_del_escenario())
    b_suya.pack(side="left", padx=4)
    sonando_l = ttk.Label(barra, text="", style="Info.TLabel")
    sonando_l.pack(side="left", padx=10)
    b_usar = ttk.Button(barra, text="Usar en el escenario  ✓", style="Grande.TButton", command=lambda: asignar())
    b_usar.pack(side="right")
    b_orig = ttk.Button(barra, text="Volver a la original", command=lambda: original())
    b_orig.pack(side="right", padx=6)
    todos_botones += [b_usar, b_orig]
    estado = ttk.Label(tab, text="", style="Sub.TLabel")
    estado.pack(fill="x", padx=12, pady=(0, 4))

    def etiqueta(clave):
        p = pistas.get(clave)
        if p:
            return {"sc2": "SC2", "sc3": "SC3", "propia": "Tuya"}[p.fuente] + ": " + p.titulo
        return clave.split(":", 2)[-1] + " (no la encuentro)"

    def llenar_escenarios():
        marcados = set(esc.selection())
        esc.delete(*esc.get_children())
        g_sc2 = esc.insert("", "end", text="SoulCalibur II", open=True, tags=("grupo",))
        g_sc3 = None
        for k, nombre, lugares in jukebox.escenarios(carpeta_guest(), cfg["nombres_sc2"]):
            elegido = cfg["jukebox"].get(k)
            if elegido:
                texto, tags = "♪ " + etiqueta(elegido), ("elegida",)
            else:
                texto, tags = "la suya", ()
            if k.startswith("nuevo:") and g_sc3 is None:
                g_sc3 = esc.insert("", "end", text="Nuevos de SoulCalibur III", open=True, tags=("grupo",))
            padre = g_sc3 if k.startswith("nuevo:") else g_sc2
            esc.insert(padre, "end", iid=k, text=nombre.replace("SC3: ", ""), values=(texto,), tags=tags)
        for k in marcados:
            if esc.exists(k):
                esc.selection_add(k)
        n = len(cfg["jukebox"])
        estado.configure(text=("%d escenario(s) con canción elegida." % n) if n else
                         "Ningún escenario con canción elegida: todos tocan la suya.")

    def poner_titulos():
        for p in pistas.values():
            p.titulo = jukebox.nombre_visible(p, cfg["nombres_sc2"])

    def renombrar(_e=None):
        from tkinter import simpledialog
        k = esc.focus()
        if not k.startswith("sc2:"):
            return
        e = int(k.split(":")[1])
        actual = cfg["nombres_sc2"].get(str(e)) or jukebox.NOMBRES_SC2.get(e, "")
        n = simpledialog.askstring("Nombre del escenario", "¿Cómo se llama el escenario %d de SC2?\n"
                                   "(Tip: escucha su música con «▶ La suya» para reconocerlo)" % e,
                                   initialvalue=actual, parent=tab)
        if n is None:
            return
        if n.strip():
            cfg["nombres_sc2"][str(e)] = n.strip()
        else:
            cfg["nombres_sc2"].pop(str(e), None)
        guardar_config(cfg)
        poner_titulos()
        llenar_escenarios()
        mostrar_canciones()
    esc.bind("<Double-1>", renombrar)

    def escuchar_la_del_escenario():
        """Toca la canción elegida del escenario marcado, o la suya (la original de SC2)."""
        k = esc.focus()
        if not k or ":" not in k:
            sonando_l.configure(text="Marca un escenario de la izquierda.")
            return
        clave = cfg["jukebox"].get(k)
        if not clave and k.startswith("sc2:"):
            pista = jukebox.PISTA_ORIGINAL.get(int(k.split(":")[1])) or \
                min(i for i, (e, _) in jukebox.PISTAS_SC2.items() if e == int(k.split(":")[1]))
            clave = next((c for c, p in pistas.items() if p.fuente == "sc2" and p.indice == pista), None)
        if not clave or clave not in pistas:
            sonando_l.configure(text="No tengo su canción (¿cargaste las de SC2? Carpetas…)")
            return
        tocar_pista(pistas[clave])

    def mostrar_canciones():
        """La lista de la derecha según la búsqueda y la fuente elegidas."""
        texto, fuente = buscar.get().strip().lower(), fuente_v.get()
        sel = can.selection()
        can.delete(*can.get_children())
        elegidas = {cfg["jukebox"].get(k) for k in esc.selection() if k in cfg["jukebox"]}
        for f, titulo, lista, aviso in listas_cargadas:
            if fuente != "todas" and fuente != f:
                continue
            vistas = [p for p in lista if not texto or texto in p.titulo.lower() or texto in p.nombre.lower()]
            g = can.insert("", "end", text="%s  (%d)" % (titulo, len(vistas)), open=True, tags=("grupo",))
            if aviso:
                can.insert(g, "end", text="   " + aviso, tags=("aviso",))
            for p in vistas:
                dur = "%d:%02d" % divmod(int(p.segundos), 60) if p.segundos else ""
                can.insert(g, "end", iid=p.clave, text=p.titulo, values=(dur,),
                           tags=("actual",) if p.clave in elegidas else ())
        for k in sel:
            if can.exists(k):
                can.selection_set(k)
    buscar.trace_add("write", lambda *_: mostrar_canciones())

    def al_marcar_escenario(_e=None):
        """Marcar un escenario muestra (y marca) su canción a la derecha."""
        sel = [k for k in esc.selection() if k in cfg["jukebox"] or k.startswith(("sc2:", "nuevo:"))]
        mostrar_canciones()
        if len(sel) == 1 and cfg["jukebox"].get(sel[0]) and can.exists(cfg["jukebox"][sel[0]]):
            can.selection_set(cfg["jukebox"][sel[0]])
            can.see(cfg["jukebox"][sel[0]])
    esc.bind("<<TreeviewSelect>>", al_marcar_escenario)

    def cargar():
        rutas = dict(cfg)

        def tarea():
            listas = []
            for fuente, titulo in (("sc2", "SoulCalibur II"), ("sc3", "SoulCalibur III")):
                ruta, lista, aviso = rutas.get(fuente), [], ""
                if not ruta:
                    aviso = "elige su carpeta en «Carpetas…»"
                else:
                    u = jukebox.ubicar_bgm(ruta)
                    if not u:
                        aviso = "no encontré bgm.afs en " + ruta
                    else:
                        try:
                            # (de SC3 solo las de los escenarios: bgm_stgNNN)
                            if fuente == "sc3":
                                lista = jukebox.pistas_afs(fuente, u[0], u[1], "stg")
                                if not lista:
                                    aviso = "ese bgm.afs no tiene pistas stg"
                            else:   # (de SC2 solo las que el juego toca en los escenarios)
                                lista = jukebox.pistas_afs(fuente, u[0], u[1], indices=set(jukebox.PISTAS_SC2))
                                lista.sort(key=lambda p: jukebox.PISTAS_SC2[p.indice])
                        except (OSError, ValueError) as e:
                            aviso = str(e)
                listas.append((fuente, titulo, lista, aviso))
            propias = jukebox.pistas_propias(rutas.get("propia"))
            listas.append(("propia", "Tu música (.wav)", propias,
                           "" if propias else "pon archivos .wav en tu carpeta de música (Carpetas…)"))
            print("Canciones: %s" % ", ".join("%s %d" % (t, len(l)) for _, t, l, _ in listas))

            def listo():
                pistas.clear()
                listas_cargadas[:] = listas
                for _, _, lista, _ in listas:
                    for p in lista:
                        pistas[p.clave] = p
                poner_titulos()
                cargadas[0] = True
                llenar_escenarios()
                mostrar_canciones()
            cola.put(("ui", listo))
        estado.configure(text="Buscando canciones...")
        trabajar([tarea], "Cargar canciones", avisar=False)

    sonando = [False]

    def escuchar(_evento=None):
        sel = can.selection()
        if not sel or sel[0] not in pistas:
            sonando_l.configure(text="Elige una canción de la derecha.")
            return
        tocar_pista(pistas[sel[0]])

    def tocar_pista(p):
        if winsound is None:
            messagebox.showinfo("Escuchar", "Escuchar solo funciona en Windows.")
            return
        sonando_l.configure(text="Preparando %s..." % p.titulo)

        def preparar():
            ruta, motivo = jukebox.preparar_escucha(p)

            def tocar():
                if motivo:
                    sonando_l.configure(text="No puedo tocar %s: %s" % (p.titulo, motivo))
                    return
                try:
                    winsound.PlaySound(ruta, winsound.SND_FILENAME | winsound.SND_ASYNC)
                    sonando[0] = True
                    sonando_l.configure(text="♪ %s%s" % (p.titulo, "" if p.fuente == "propia" else " (40 s)"))
                except RuntimeError as e:
                    sonando_l.configure(text="No se pudo tocar: %s" % e)
            cola.put(("ui", tocar))
        threading.Thread(target=preparar, daemon=True).start()

    def detener():
        if winsound and sonando[0]:
            winsound.PlaySound(None, 0)
            sonando[0] = False
        sonando_l.configure(text="")

    def guardar_solo():
        """Escribe guest\\jukebox con lo elegido (en otro hilo); si hay algo corriendo, espera."""
        if esta_ocupado():
            tab.after(800, guardar_solo)
            return
        elegidos = {k: v for k, v in cfg["jukebox"].items() if v in pistas}
        cache = os.path.join(carpeta_config(), "cache_adx")

        def tarea():
            if not os.path.isdir(carpeta_guest()):
                raise SystemExit("No existe %s: abre el juego una vez." % carpeta_guest())
            jukebox.aplicar(carpeta_guest(), elegidos, pistas, cache,
                            avance=lambda f: print("  ... %d%%" % int(f * 100)))
            cola.put(("ui", lambda: estado.configure(text=estado.cget("text") + "   Guardado ✓")))
        trabajar([tarea], "Jukebox", avisar=False)

    def marcados():
        return [k for k in esc.selection() if k.startswith(("sc2:", "nuevo:"))]

    def asignar():
        sel = can.selection()
        ks = marcados()
        if not ks:
            messagebox.showinfo("Usar en el escenario", "Primero marca uno o varios escenarios en la lista de la "
                                                         "izquierda (Ctrl+clic para varios).")
            return
        if not sel or sel[0] not in pistas:
            messagebox.showinfo("Usar en el escenario", "Ahora elige una canción en la lista de la derecha.")
            return
        for k in ks:
            cfg["jukebox"][k] = sel[0]
        guardar_config(cfg)
        llenar_escenarios()
        mostrar_canciones()
        guardar_solo()

    def original():
        ks = marcados()
        if not ks:
            messagebox.showinfo("Volver a la original", "Marca los escenarios que deben volver a su música.")
            return
        for k in ks:
            cfg["jukebox"].pop(k, None)
        guardar_config(cfg)
        llenar_escenarios()
        mostrar_canciones()
        guardar_solo()

    can.bind("<Double-1>", escuchar)
    can.bind("<Return>", escuchar)
    llenar_escenarios()

    def al_abrir():
        if not cargadas[0]:
            cargar()
        else:
            llenar_escenarios()
    return al_abrir, cargar


# ---------------------------------------------------------------- la ventana

def ventana():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    cfg = cargar_config()
    cfg.setdefault("sc2", "")
    if not cfg.get("propia"):
        cfg["propia"] = os.path.join(carpeta_config(), "Musica propia")
    os.makedirs(cfg["propia"], exist_ok=True)
    inst = Instalador(cfg)
    cola = queue.Queue()
    ocupado = [False]

    raiz = tk.Tk()
    raiz.title("SoulCalibur II Recomp — Instalador del mod (v%d)" % VERSION)
    raiz.geometry("940x700")
    raiz.minsize(780, 600)
    estilo = ttk.Style()
    if "vista" in estilo.theme_names():
        estilo.theme_use("vista")
    estilo.configure("Grande.TButton", font=("Segoe UI", 11, "bold"), padding=(14, 8))
    estilo.configure("Titulo.TLabel", font=("Segoe UI", 11, "bold"))
    estilo.configure("Sub.TLabel", foreground="#666")
    estilo.configure("Ok.TLabel", foreground="#1a7f37", font=("Segoe UI", 10, "bold"))
    estilo.configure("Nuevo.TLabel", foreground="#b35c00", font=("Segoe UI", 10, "bold"))
    estilo.configure("Falta.TLabel", foreground="#888", font=("Segoe UI", 10))
    estilo.configure("Paso.TLabel", foreground="#333", font=("Segoe UI", 9, "bold"))
    estilo.configure("Info.TLabel", foreground="#0a5bd8")
    estilo.configure("Treeview", rowheight=24)
    pad = {"padx": 8, "pady": 4}
    nb = ttk.Notebook(raiz)
    nb.pack(fill="both", expand=True, padx=4, pady=4)
    tab_inicio, tab_jk, tab_aj = ttk.Frame(nb), ttk.Frame(nb), ttk.Frame(nb)
    nb.add(tab_inicio, text="  Inicio  ")
    nb.add(tab_jk, text="  Jukebox  ")
    nb.add(tab_aj, text="  Ajustes  ")
    todos_botones = []

    # ======== Ajustes: las carpetas
    ttk.Label(tab_aj, text="Carpetas (se guardan solas; casi nunca hay que tocarlas)", style="Titulo.TLabel"
              ).pack(anchor="w", padx=12, pady=(10, 4))
    marco = ttk.Frame(tab_aj)
    marco.pack(fill="x", **pad)
    vars_carpeta = {}
    filas = (("juego", "Carpeta del juego", "donde está soulcalibur2.exe", "carpeta"),
             ("paquetes", "Carpeta de los zips", "donde guardas los zips que te mando", "carpeta"),
             ("sc3", "SoulCalibur III", "para la música de los escenarios y el jukebox", "carpeta"),
             ("sc2", "SoulCalibur II (ISO o carpeta del disco)", "para las canciones de SC2 en el jukebox", "iso"),
             ("propia", "Tu música propia", "pon aquí los .wav que quieras usar en el jukebox", "carpeta"))

    def guardar_carpetas(*_):
        for k, v in vars_carpeta.items():
            cfg[k] = v.get().strip()
        guardar_config(cfg)

    for i, (clave, titulo, ayuda, tipo) in enumerate(filas):
        ttk.Label(marco, text=titulo, style="Titulo.TLabel").grid(row=2 * i, column=0, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(marco, text=ayuda, style="Sub.TLabel").grid(row=2 * i, column=1, sticky="w", padx=6, pady=(8, 0))
        v = tk.StringVar(value=cfg.get(clave, ""))
        vars_carpeta[clave] = v
        e = ttk.Entry(marco, textvariable=v)
        e.grid(row=2 * i + 1, column=0, columnspan=2, sticky="ew", padx=6)
        e.bind("<FocusOut>", lambda _e: (guardar_carpetas(), refrescar()))

        def elegir(clave=clave, v=v, tipo=tipo):
            r = None
            if tipo == "iso":
                r = filedialog.askopenfilename(title="Tu ISO de SoulCalibur II (cancela para elegir una carpeta)",
                                               filetypes=[("ISO de Xbox", "*.iso"), ("Todo", "*.*")])
            if not r:
                r = filedialog.askdirectory(initialdir=v.get() or None, title="Elige la carpeta")
            if r:
                v.set(os.path.normpath(r))
                guardar_carpetas()
                refrescar()
        ttk.Button(marco, text="Examinar…", command=elegir).grid(row=2 * i + 1, column=2, padx=6)
        if clave == "propia":
            ttk.Button(marco, text="Abrir", command=lambda v=v: os.startfile(v.get()) if hasattr(os, "startfile")
                       else None).grid(row=2 * i + 1, column=3, padx=(0, 6))
    marco.columnconfigure(1, weight=1)

    # ======== Inicio: una fila por parte del mod
    ttk.Label(tab_inicio, text="Estado de tu mod", style="Titulo.TLabel").pack(anchor="w", padx=12, pady=(10, 0))
    ttk.Label(tab_inicio, text="Guarda en tu carpeta de zips lo que te mando y aprieta «Instalar todo lo nuevo».",
              style="Sub.TLabel").pack(anchor="w", padx=12)
    tabla = ttk.Frame(tab_inicio)
    tabla.pack(fill="x", padx=12, pady=8)
    for c, t in enumerate(("", "Tienes", "Disponible", "", "")):
        ttk.Label(tabla, text=t, style="Sub.TLabel").grid(row=0, column=c, sticky="w", padx=8)
    partes = (("exe", "Exe del mod", "el juego con lo nuevo (escenarios, jukebox...)"),
              ("soki", "Soki", "el personaje"),
              ("escenarios", "Escenarios de SC3", "Ling Sheng-Su, Jyurakudai..."),
              ("jukebox", "Jukebox", "qué canción suena en cada escenario"))
    fila = {}
    for r, (tipo, titulo, ayuda) in enumerate(partes, start=1):
        sep = ttk.Separator(tabla)
        sep.grid(row=2 * r - 1, column=0, columnspan=5, sticky="ew", pady=4)
        caja = ttk.Frame(tabla)
        caja.grid(row=2 * r, column=0, sticky="w", padx=8)
        ttk.Label(caja, text=titulo, style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(caja, text=ayuda, style="Sub.TLabel").pack(anchor="w")
        tiene = ttk.Label(tabla, text="")
        tiene.grid(row=2 * r, column=1, sticky="w", padx=8)
        hay = ttk.Label(tabla, text="")
        hay.grid(row=2 * r, column=2, sticky="w", padx=8)
        accion = ttk.Button(tabla, text="", width=17)
        accion.grid(row=2 * r, column=3, padx=6)
        quitar_b = ttk.Button(tabla, text="Quitar", width=8)
        quitar_b.grid(row=2 * r, column=4, padx=4)
        fila[tipo] = (tiene, hay, accion, quitar_b)
        todos_botones += [accion, quitar_b]
    tabla.columnconfigure(0, minsize=230, weight=1)
    tabla.columnconfigure(1, minsize=170)
    tabla.columnconfigure(2, minsize=110)

    abajo = ttk.Frame(tab_inicio)
    abajo.pack(fill="x", padx=12, pady=(4, 8))
    b_todo = ttk.Button(abajo, text="Instalar todo lo nuevo", style="Grande.TButton")
    b_todo.pack(side="left")
    todos_botones.append(b_todo)
    aviso = ttk.Label(abajo, text="", style="Sub.TLabel")
    aviso.pack(side="left", padx=12)
    b_ver = ttk.Button(abajo, text="Ver todas las versiones…")
    b_ver.pack(side="right")
    b_refrescar = ttk.Button(abajo, text="↻ Buscar nuevos")
    b_refrescar.pack(side="right", padx=(0, 6))
    b_zip = ttk.Button(abajo, text="Agregar zip…")
    b_zip.pack(side="right", padx=6)
    todos_botones += [b_ver, b_zip]

    # ======== progreso y registro (abajo, para todas las pestañas)
    progreso = ttk.Progressbar(raiz, mode="determinate", value=0)
    progreso.pack(fill="x", padx=12)
    marco3 = ttk.LabelFrame(raiz, text=" Detalles ")
    marco3.pack(fill="both", expand=False, **pad)
    registro = tk.Text(marco3, height=7, wrap="word", font=("Consolas", 9), state="disabled",
                       background="#111", foreground="#ddd", insertbackground="#ddd")
    registro.pack(side="left", fill="both", expand=True)
    barra2 = ttk.Scrollbar(marco3, orient="vertical", command=registro.yview)
    barra2.pack(side="right", fill="y"); registro.configure(yscrollcommand=barra2.set)
    registro.tag_configure("error", foreground="#ff6b6b")
    registro.tag_configure("ok", foreground="#7ee787")

    def escribir(s, tag=None):
        registro.configure(state="normal")
        registro.insert("end", s, tag or ("error" if "ERROR" in s else None))
        registro.see("end")
        registro.configure(state="disabled")

    def trabajar(tareas, titulo, avisar=True):
        """Corre las tareas en otro hilo (la ventana no se congela) y manda lo que imprimen a «Detalles»."""
        if ocupado[0]:
            return
        guardar_carpetas()
        ocupado[0] = True
        for b in todos_botones:
            b.state(["disabled"])
        progreso.configure(mode="indeterminate"); progreso.start(12)

        class Escritor:
            def write(self, s):
                if s:
                    cola.put(("txt", s))

            def flush(self):
                pass

        def hilo():
            ok = True
            with contextlib.redirect_stdout(Escritor()):
                for t in tareas:
                    try:
                        t()
                    except SystemExit as e:
                        ok = False
                        print("\nERROR: %s" % e)
                        break
                    except Exception:
                        ok = False
                        print("\nERROR inesperado (mándale esto a Claude):\n" + traceback.format_exc())
                        break
            cola.put(("fin", (ok, titulo, avisar)))
        threading.Thread(target=hilo, daemon=True).start()

    # ======== actualización del propio instalador (Releases de GitHub)
    actualizar.limpiar_viejo()
    AMARILLO = "#fff4d6"
    banner = tk.Frame(raiz, background=AMARILLO, highlightbackground="#e0b84c", highlightthickness=1)
    b_txt = tk.Label(banner, text="", background=AMARILLO, font=("Segoe UI", 10, "bold"))
    b_txt.pack(side="left", padx=10, pady=6)
    b_act = ttk.Button(banner, text="Actualizar ahora", style="Grande.TButton")
    b_act.pack(side="right", padx=8, pady=4)
    b_notas = ttk.Button(banner, text="Qué cambió")
    b_notas.pack(side="right", pady=4)

    def mostrar_actualizacion(info, avisar_si_no=False):
        if not info or info["version"] <= VERSION:
            if avisar_si_no:
                messagebox.showinfo("Actualización", "Tienes la última versión del instalador (v%d)." % VERSION
                                    if info else "No pude consultar GitHub (¿sin internet?, ¿el repo no tiene Releases?).")
            return
        b_txt.configure(text="Hay una versión nueva del instalador: v%d  (tienes la v%d)" % (info["version"], VERSION))
        b_notas.configure(command=lambda: messagebox.showinfo("Qué cambió en la v%d" % info["version"],
                                                              info["notas"] or "(sin notas)"))
        b_act.configure(command=lambda: actualizar_ahora(info))
        banner.pack(fill="x", padx=4, pady=(4, 0), before=nb)

    def actualizar_ahora(info):
        if ocupado[0]:
            return

        def tarea():
            print("Bajando la v%d del instalador..." % info["version"])
            cmd = actualizar.aplicar(info, avance=lambda f: print("  ... %d%%" % int(f * 100)) if int(f * 100) % 25 == 0 else None)
            print("Listo: el instalador se vuelve a abrir.")
            cola.put(("cerrar", cmd))
        trabajar([tarea], "Actualización", avisar=False)

    def buscar_actualizacion(avisar_si_no=False):
        def hilo():
            info = actualizar.ultima(cfg.get("repo") or actualizar.REPO, cfg.get("api"))
            cola.put(("ui", lambda: mostrar_actualizacion(info, avisar_si_no)))
        threading.Thread(target=hilo, daemon=True).start()
    buscar_actualizacion()
    ttk.Button(tab_aj, text="Buscar actualización del instalador",
               command=lambda: buscar_actualizacion(True)).pack(anchor="w", padx=12, pady=(14, 0))
    ttk.Label(tab_aj, text="Las versiones nuevas salen de github.com/%s (Releases)" % (cfg.get("repo") or actualizar.REPO),
              style="Sub.TLabel").pack(anchor="w", padx=12)

    # ======== el estado de cada parte
    pendientes = []   # (paquetes por instalar con «Instalar todo lo nuevo»)

    def refrescar():
        if ocupado[0]:
            return
        paquetes = buscar_paquetes(cfg.get("paquetes"))
        nuevo = {p.tipo: p for p in mas_nuevos(paquetes)}
        pendientes.clear()

        def poner(tipo, tiene_txt, al_dia, puede_quitar, sin_zip_txt="no hay zip"):
            tiene, hay, accion, quitar_b = fila[tipo]
            p = nuevo.get(tipo)
            tiene.configure(text=tiene_txt, style="TLabel" if tiene_txt != "No instalado" else "Falta.TLabel")
            hay.configure(text=("v%d" % p.version) if p else sin_zip_txt, style="TLabel" if p else "Falta.TLabel")
            if p and not al_dia(p):
                accion.configure(text="Instalar v%d" % p.version if tiene_txt == "No instalado" else
                                 "Actualizar a v%d" % p.version, style="Grande.TButton",
                                 command=lambda p=p: trabajar([lambda: inst.instalar(p)], "Instalación"))
                pendientes.append(p)
            elif tiene_txt != "No instalado":
                accion.configure(text="✓ Al día", style="TButton", command=lambda: None)
            else:
                accion.configure(text="Falta el zip", style="TButton", command=lambda: messagebox.showinfo(
                    "Falta el zip", "Guarda el zip en tu carpeta de zips (%s) o usa «Agregar zip…»." %
                    (cfg.get("paquetes") or "elígela en Ajustes")))
            quitar_b.configure(command=lambda: quitar(tipo))
            quitar_b.state(["!disabled"] if puede_quitar else ["disabled"])

        v = version_exe(cfg.get("juego"))
        if v is None:
            t = "No instalado" if cfg.get("juego") else "elige la carpeta del juego en Ajustes"
        else:
            t = ("v%d" % v) if v else "exe original (sin el mod)"
        poner("exe", t if v is not None else "No instalado", lambda p: bool(v) and p.version <= v,
              os.path.exists(os.path.join(cfg.get("juego") or "", "soulcalibur2.ORIGINAL.exe")))
        if v is None and not cfg.get("juego"):
            fila["exe"][0].configure(text="elige la carpeta del juego (Ajustes)")

        hay_soki = soki_presente()
        reg = cfg["instalado"].get("soki")
        t = "No instalado" if not hay_soki else ("v%d" % reg["version"] if reg else "sí (versión ?)")
        if hay_soki is None:
            t = "No instalado"
        poner("soki", t, lambda p: bool(hay_soki) and bool(reg) and p.version <= reg["version"], bool(hay_soki))

        ve, nombres = escenarios_instalados()
        t = "No instalado" if ve is None else "v%d (%s)" % (ve, ", ".join(n.split()[0] for n in nombres) or "—")
        poner("escenarios", t, lambda p: ve is not None and p.version <= ve, ve is not None)

        n_jk = sum(1 for _ in cfg.get("jukebox", {}))
        guardado = os.path.exists(os.path.join(carpeta_guest(), "jukebox", "jukebox.txt"))
        tiene, hay, accion, quitar_b = fila["jukebox"]
        tiene.configure(text=("%d elegida(s)" % n_jk) if n_jk else "sin canciones elegidas",
                        style="TLabel" if n_jk else "Falta.TLabel")
        hay.configure(text="(exe v94+)" if not v or v < 94 else "", style="Falta.TLabel")
        accion.configure(text="Abrir Jukebox", style="TButton", command=lambda: nb.select(tab_jk))
        quitar_b.configure(command=lambda: quitar("jukebox"))
        quitar_b.state(["!disabled"] if guardado else ["disabled"])

        if pendientes:
            b_todo.configure(text="Instalar todo lo nuevo (%d)" % len(pendientes), style="Grande.TButton")
            b_todo.state(["!disabled"])
            aviso.configure(text="Hay: " + ", ".join(TIPOS[p.tipo] + " v%d" % p.version for p in pendientes))
        else:
            b_todo.configure(text="✓ Todo al día", style="TButton")
            b_todo.state(["disabled"])
            aviso.configure(text="")

    def instalar_todo():
        if pendientes:
            lista = sorted(pendientes, key=lambda p: ORDEN.index(p.tipo))
            reponer = "escenarios" not in [p.tipo for p in lista]
            trabajar([lambda p=p: inst.instalar(p, reponer) for p in lista], "Instalación")

    def quitar(tipo):
        nombres = {"exe": "volver al exe original", "soki": "quitar a Soki", "escenarios": "quitar los escenarios de SC3",
                   "jukebox": "quitar el jukebox (cada escenario vuelve a su música)"}
        if not messagebox.askyesno("Quitar", "¿Seguro que quieres %s?" % nombres[tipo]):
            return
        if tipo == "jukebox":
            cfg["jukebox"].clear()
            guardar_config(cfg)
            trabajar([lambda: jukebox.aplicar(carpeta_guest(), {}, {}, "")], "Quitar")
            return
        if tipo == "soki" and "soki" not in cfg["instalado"]:
            messagebox.showinfo("Quitar", "Soki se instaló sin este programa: instálalo una vez desde aquí y "
                                          "después se puede quitar.")
            return
        if tipo == "escenarios" and "escenarios" not in cfg["instalado"]:
            messagebox.showinfo("Quitar", "Los escenarios se instalaron sin este programa: instálalos una vez desde "
                                          "aquí y después se pueden quitar.")
            return
        trabajar([lambda: inst.quitar(tipo)], "Quitar")

    def agregar_zip():
        rutas = filedialog.askopenfilenames(title="Elige los zips", filetypes=[("Zip", "*.zip")])
        malos, dest = [], cfg.get("paquetes")
        if rutas and not (dest and os.path.isdir(dest)):
            messagebox.showwarning("Carpeta de zips", "Primero elige tu carpeta de zips en Ajustes.")
            return
        for r in rutas:
            p = leer_paquete(r)
            if not p:
                malos.append(os.path.basename(r)); continue
            if os.path.dirname(os.path.abspath(r)) != os.path.abspath(dest):
                shutil.copyfile(r, os.path.join(dest, p.nombre))
        if malos:
            messagebox.showwarning("No reconocidos", "Estos zips no son del mod:\n" + "\n".join(malos))
        refrescar()

    def ver_versiones():
        """Todas las versiones de la carpeta de zips, para instalar una en particular (p. ej. volver a una anterior)."""
        v = tk.Toplevel(raiz)
        v.title("Todas las versiones")
        v.geometry("620x420")
        ttk.Label(v, text="Elige una versión y aprieta «Instalar esta». Sirve para volver a una anterior.",
                  style="Sub.TLabel").pack(anchor="w", padx=10, pady=6)
        arbol = ttk.Treeview(v, columns=("version",), show="tree headings", selectmode="browse")
        arbol.heading("#0", text="Archivo"); arbol.column("#0", width=380)
        arbol.heading("version", text="Versión"); arbol.column("version", width=80, anchor="center")
        arbol.pack(fill="both", expand=True, padx=10)
        por_id = {}
        grupos = {}
        for p in buscar_paquetes(cfg.get("paquetes")):
            if p.tipo not in grupos:
                grupos[p.tipo] = arbol.insert("", "end", text=TIPOS[p.tipo], open=True)
            por_id[arbol.insert(grupos[p.tipo], "end", text=p.nombre, values=(p.version,))] = p

        def instalar_esta():
            sel = [por_id[i] for i in arbol.selection() if i in por_id]
            if sel:
                v.destroy()
                trabajar([lambda: inst.instalar(sel[0])], "Instalación")
        ttk.Button(v, text="Instalar esta", style="Grande.TButton", command=instalar_esta).pack(pady=8)

    b_todo.configure(command=instalar_todo)

    # ======== zips nuevos: se ven solos (la carpeta se revisa cada 2 s y al volver a la ventana)
    def firma():
        c = cfg.get("paquetes")
        try:
            return tuple(sorted((n, os.path.getmtime(os.path.join(c, n)), os.path.getsize(os.path.join(c, n)))
                                for n in os.listdir(c) if n.lower().endswith(".zip")))
        except (OSError, TypeError):
            return None
    vista = [firma()]

    def buscar_nuevos(_e=None, avisar=False):
        f = firma()
        cambio = f != vista[0]
        vista[0] = f
        if cambio or avisar:
            refrescar()
            if avisar:
                aviso.configure(text=(aviso.cget("text") or "No hay nada nuevo en tu carpeta de zips."))

    def vigilar():
        if not ocupado[0]:
            try:
                buscar_nuevos()
            except Exception:
                pass
        raiz.after(2000, vigilar)
    b_refrescar.configure(command=lambda: buscar_nuevos(avisar=True))
    raiz.bind("<FocusIn>", lambda e: buscar_nuevos() if e.widget is raiz and not ocupado[0] else None)
    raiz.after(2000, vigilar)
    b_zip.configure(command=agregar_zip)
    b_ver.configure(command=ver_versiones)

    al_abrir_jk, recargar_jk = armar_jukebox(tab_jk, cfg, cola, trabajar, todos_botones, pad,
                                             lambda: nb.select(tab_aj), lambda: ocupado[0])
    vista_aj = [False]

    def cambio_pestana(_e):
        if nb.select() == str(tab_aj):
            vista_aj[0] = True
        elif nb.select() == str(tab_jk):
            if vista_aj[0]:   # (al volver de Ajustes: las carpetas pueden haber cambiado)
                vista_aj[0] = False
                recargar_jk()
            else:
                al_abrir_jk()
        elif nb.select() == str(tab_inicio):
            refrescar()
    nb.bind("<<NotebookTabChanged>>", cambio_pestana)

    def revisar_cola():
        try:
            while True:
                tipo, dato = cola.get_nowait()
                if tipo == "txt":
                    escribir(dato)
                elif tipo == "ui":
                    dato()
                elif tipo == "cerrar":   # (actualización lista: abre la versión nueva y se cierra)
                    actualizar.reabrir(dato)
                    raiz.destroy()
                    return
                else:
                    ok, titulo, avisar = dato
                    ocupado[0] = False
                    progreso.stop(); progreso.configure(mode="determinate", value=0)
                    for b in todos_botones:
                        b.state(["!disabled"])
                    escribir("\n%s %s.\n" % (titulo, "terminada" if ok else "con errores"), "ok" if ok else "error")
                    refrescar()
                    if ok and avisar:
                        messagebox.showinfo(titulo, "%s terminada." % titulo)
                    elif not ok:
                        messagebox.showerror(titulo, "Hubo un error: míralo en «Detalles», abajo.")
        except queue.Empty:
            pass
        raiz.after(100, revisar_cola)

    escribir("Instalador del mod v%d. Archivo de invitados: %s\n" % (VERSION, ruta_olk()))
    if not os.path.exists(ruta_olk()):
        escribir("Aviso: aún no existe; abre el juego una vez para que el launcher lo arme.\n", "error")
    refrescar()
    if not cfg.get("juego") or not os.path.isdir(cfg.get("juego")):
        nb.select(tab_aj)
    revisar_cola()
    raiz.mainloop()


if __name__ == "__main__":
    if "--instalar" in sys.argv:   # (sin ventana: --instalar zip1 zip2 ...; usa las carpetas guardadas)
        cfg = cargar_config()
        zips = sorted((leer_paquete(r) for r in sys.argv[sys.argv.index("--instalar") + 1:]),
                      key=lambda p: ORDEN.index(p.tipo) if p else 9)
        for p in zips:
            if p:
                Instalador(cfg).instalar(p, "escenarios" not in [q.tipo for q in zips if q])
    else:
        ventana()
