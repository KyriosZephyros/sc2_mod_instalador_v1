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

VERSION = 1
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


# ---------------------------------------------------------------- la ventana

def ventana():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    cfg = cargar_config()
    inst = Instalador(cfg)
    cola = queue.Queue()
    ocupado = [False]

    raiz = tk.Tk()
    raiz.title("SoulCalibur II Recomp — Instalador del mod (v%d)" % VERSION)
    raiz.geometry("820x620")
    raiz.minsize(700, 520)
    estilo = ttk.Style()
    if "vista" in estilo.theme_names():
        estilo.theme_use("vista")
    pad = {"padx": 8, "pady": 4}

    # --- carpetas
    marco = ttk.LabelFrame(raiz, text="Carpetas")
    marco.pack(fill="x", **pad)
    vars_carpeta = {}
    filas = (("juego", "Juego (soulcalibur2.exe):"), ("sc3", "SoulCalibur III (para la música):"),
             ("paquetes", "Donde guardas los zips:"))
    for i, (clave, texto) in enumerate(filas):
        ttk.Label(marco, text=texto).grid(row=i, column=0, sticky="w", padx=6, pady=3)
        v = tk.StringVar(value=cfg.get(clave, ""))
        vars_carpeta[clave] = v
        ttk.Entry(marco, textvariable=v).grid(row=i, column=1, sticky="ew", padx=6)

        def elegir(clave=clave, v=v):
            c = filedialog.askdirectory(initialdir=v.get() or None, title="Elige la carpeta")
            if c:
                v.set(os.path.normpath(c))
                cfg[clave] = v.get(); guardar_config(cfg)
                if clave == "paquetes":
                    refrescar()
        ttk.Button(marco, text="Examinar…", command=elegir).grid(row=i, column=2, padx=6)
    marco.columnconfigure(1, weight=1)

    # --- estado
    estado = ttk.Label(raiz, text="", foreground="#333")
    estado.pack(fill="x", padx=12)

    # --- lista de paquetes
    marco2 = ttk.LabelFrame(raiz, text="Paquetes encontrados (marca los que quieres instalar)")
    marco2.pack(fill="both", expand=False, **pad)
    arbol = ttk.Treeview(marco2, columns=("tipo", "version", "estado"), show="tree headings", height=7,
                         selectmode="extended")
    arbol.heading("#0", text="Archivo"); arbol.column("#0", width=330)
    arbol.heading("tipo", text="Tipo"); arbol.column("tipo", width=130, anchor="center")
    arbol.heading("version", text="Versión"); arbol.column("version", width=70, anchor="center")
    arbol.heading("estado", text="Estado"); arbol.column("estado", width=200)
    arbol.pack(side="left", fill="both", expand=True)
    barra = ttk.Scrollbar(marco2, orient="vertical", command=arbol.yview)
    barra.pack(side="right", fill="y"); arbol.configure(yscrollcommand=barra.set)
    por_id = {}

    def texto_estado(p):
        info = cfg["instalado"].get(p.tipo)
        if not info:
            return ""
        if info["nombre"] == p.nombre:
            return "instalado (%s)" % info["fecha"]
        if p.version > info.get("version", 0):
            return "más nuevo que el instalado"
        return "más viejo que el instalado"

    def refrescar():
        arbol.delete(*arbol.get_children()); por_id.clear()
        paquetes = buscar_paquetes(vars_carpeta["paquetes"].get())
        nuevos = {id(p) for p in mas_nuevos(paquetes)}
        for p in paquetes:
            iid = arbol.insert("", "end", text=p.nombre, values=(TIPOS[p.tipo], p.version, texto_estado(p)))
            por_id[iid] = p
            if id(p) in nuevos and not texto_estado(p).startswith("instalado"):
                arbol.selection_add(iid)
        partes = []
        for t in ORDEN:
            info = cfg["instalado"].get(t)
            partes.append("%s: %s" % (TIPOS[t], ("v%d" % info["version"]) if info else "—"))
        estado.configure(text="Instalado con este programa →  " + "   ·   ".join(partes))

    # --- botones
    botones = ttk.Frame(raiz)
    botones.pack(fill="x", **pad)
    todos_botones = []

    def boton(texto, cmd, lado="left"):
        b = ttk.Button(botones, text=texto, command=cmd)
        b.pack(side=lado, padx=4)
        todos_botones.append(b)
        return b

    def trabajar(tareas, titulo):
        """Corre las tareas en otro hilo (la ventana no se congela) y manda lo que imprimen al registro."""
        if ocupado[0]:
            return
        for k in ("juego", "sc3", "paquetes"):
            cfg[k] = vars_carpeta[k].get().strip()
        guardar_config(cfg)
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
            cola.put(("fin", (ok, titulo)))
        threading.Thread(target=hilo, daemon=True).start()

    def instalar_marcados():
        elegidos = [por_id[i] for i in arbol.selection()]
        if not elegidos:
            messagebox.showinfo("Nada marcado", "Marca en la lista lo que quieres instalar (Ctrl+clic para varios).")
            return
        tipos = [p.tipo for p in elegidos]
        if len(tipos) != len(set(tipos)):
            messagebox.showwarning("Repetidos", "Marcaste dos paquetes del mismo tipo: deja solo uno de cada tipo.")
            return
        elegidos.sort(key=lambda p: ORDEN.index(p.tipo))
        reponer = "escenarios" not in tipos   # (si también van escenarios nuevos, no se repone la copia vieja)
        trabajar([lambda p=p: inst.instalar(p, reponer) for p in elegidos], "Instalación")

    def agregar_zip():
        rutas = filedialog.askopenfilenames(title="Elige los zips", filetypes=[("Zip", "*.zip")],
                                            initialdir=vars_carpeta["paquetes"].get() or None)
        malos = []
        for r in rutas:
            p = leer_paquete(r)
            if not p:
                malos.append(os.path.basename(r)); continue
            dest = vars_carpeta["paquetes"].get()
            if dest and os.path.isdir(dest) and os.path.dirname(os.path.abspath(r)) != os.path.abspath(dest):
                shutil.copyfile(r, os.path.join(dest, p.nombre))
        if malos:
            messagebox.showwarning("No reconocidos", "Estos zips no son del mod:\n" + "\n".join(malos))
        refrescar()

    def quitar(tipo):
        if messagebox.askyesno("Quitar", "¿Quitar %s?" % TIPOS[tipo]):
            trabajar([lambda: inst.quitar(tipo)], "Quitar")

    boton("Instalar lo marcado", instalar_marcados)
    boton("Agregar zip…", agregar_zip)
    boton("Actualizar lista", refrescar)
    menu_quitar = tk.Menu(raiz, tearoff=0)
    menu_quitar.add_command(label="Quitar escenarios", command=lambda: quitar("escenarios"))
    menu_quitar.add_command(label="Quitar Soki", command=lambda: quitar("soki"))
    menu_quitar.add_command(label="Volver al exe original", command=lambda: quitar("exe"))
    bq = boton("Quitar…", lambda: menu_quitar.tk_popup(bq.winfo_rootx(), bq.winfo_rooty() + bq.winfo_height()),
               "right")

    progreso = ttk.Progressbar(raiz, mode="determinate", value=0)
    progreso.pack(fill="x", padx=12)

    # --- registro
    marco3 = ttk.LabelFrame(raiz, text="Registro")
    marco3.pack(fill="both", expand=True, **pad)
    registro = tk.Text(marco3, height=10, wrap="word", font=("Consolas", 9), state="disabled",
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

    def revisar_cola():
        try:
            while True:
                tipo, dato = cola.get_nowait()
                if tipo == "txt":
                    escribir(dato)
                else:
                    ok, titulo = dato
                    ocupado[0] = False
                    progreso.stop(); progreso.configure(mode="determinate", value=0)
                    for b in todos_botones:
                        b.state(["!disabled"])
                    escribir("\n%s %s.\n" % (titulo, "terminada" if ok else "con errores"), "ok" if ok else "error")
                    refrescar()
                    if ok:
                        messagebox.showinfo(titulo, "%s terminada." % titulo)
                    else:
                        messagebox.showerror(titulo, "Hubo un error: míralo en el registro.")
        except queue.Empty:
            pass
        raiz.after(100, revisar_cola)

    escribir("Instalador del mod v%d. Archivo de invitados: %s\n" % (VERSION, ruta_olk()))
    if not os.path.exists(ruta_olk()):
        escribir("Aviso: aún no existe; abre el juego una vez para que el launcher lo arme.\n", "error")
    refrescar()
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
