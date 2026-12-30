"""Monitor ligero de rendimiento para Windows."""

import os
import queue
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import psutil
import requests

try:
    import winreg
except ImportError:
    winreg = None


COLOR_FONDO = "#17191f"
COLOR_PANEL = "#22252d"
COLOR_TEXTO = "#e7e9ee"
COLOR_SECUNDARIO = "#aab0bc"
COLOR_ACENTO = "#68a7ff"
COLOR_VERDE = "#63d69a"
COLOR_AMARILLO = "#f4c95d"
COLOR_ROJO = "#f47777"
PROCESOS_BLOQUEADOS = {
    "csrss.exe",
    "winlogon.exe",
    "explorer.exe",
    "svchost.exe",
}
MODELO_GEMINI = "gemini-2.5-flash"


def texto_estado(activo):
    return "ACTIVADO" if activo else "DESACTIVADO"


def leer_valor_registro(ruta, nombre, predeterminado=None, raiz=None):
    if winreg is None:
        return predeterminado
    try:
        with winreg.OpenKey(raiz or winreg.HKEY_CURRENT_USER, ruta) as clave:
            return winreg.QueryValueEx(clave, nombre)[0]
    except OSError:
        return predeterminado


def leer_programas_inicio(raiz):
    ruta = r"Software\Microsoft\Windows\CurrentVersion\Run"
    if winreg is None:
        return []
    try:
        with winreg.OpenKey(raiz, ruta) as clave:
            cantidad = winreg.QueryInfoKey(clave)[1]
            return [
                winreg.EnumValue(clave, indice)[0]
                for indice in range(cantidad)
            ]
    except OSError:
        return []


def diagnosticar_configuraciones():
    resultados = []
    if winreg is None:
        resultados.append(
            {
                "nombre": "Registro de Windows",
                "activo": None,
                "detalle": "Este escáner solo puede leer configuraciones en Windows.",
                "pasos": "Ejecuta la aplicación en Windows 10 u 11.",
            }
        )
        return resultados

    inicio_usuario = leer_programas_inicio(winreg.HKEY_CURRENT_USER)
    inicio_equipo = leer_programas_inicio(winreg.HKEY_LOCAL_MACHINE)
    total_inicio = len(inicio_usuario) + len(inicio_equipo)
    nombres = ", ".join((inicio_usuario + inicio_equipo)[:5])
    detalle_inicio = (
        f"Se encontraron {total_inicio} entradas de inicio"
        + (f": {nombres}" if nombres else "")
        + ". Las aplicaciones innecesarias pueden ralentizar el arranque."
    )
    resultados.append(
        {
            "nombre": "Programas en el inicio",
            "activo": total_inicio > 0,
            "detalle": detalle_inicio,
            "pasos": "Configuración > Aplicaciones > Inicio; desactiva solo las que reconozcas y no necesites.",
        }
    )

    acceso_fondo = leer_valor_registro(
        r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications",
        "GlobalUserDisabled",
        0,
    )
    resultados.append(
        {
            "nombre": "Aplicaciones en segundo plano",
            "activo": not bool(acceso_fondo),
            "detalle": "Las aplicaciones permitidas en segundo plano pueden consumir recursos y red.",
            "pasos": "Configuración > Aplicaciones > Aplicaciones instaladas > opciones de cada aplicación. La disponibilidad de controles varía según la versión de Windows.",
        }
    )

    efectos = leer_valor_registro(
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects",
        "VisualFXSetting",
        None,
    )
    resultados.append(
        {
            "nombre": "Efectos visuales y animaciones",
            "activo": None if efectos is None else efectos != 2,
            "detalle": (
                "No se pudo leer VisualFXSetting."
                if efectos is None
                else (
                    "Windows prioriza el rendimiento visual."
                    if efectos == 2
                    else "Windows no está configurado explícitamente para priorizar el rendimiento visual."
                )
            ),
            "pasos": "Abre Opciones de rendimiento y elige «Ajustar para obtener el mejor rendimiento» o personaliza los efectos.",
        }
    )

    plan = "No se pudo consultar el plan de energía."
    plan_activo = None
    try:
        salida = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if salida.returncode == 0:
            plan = salida.stdout.strip() or "Plan activo no identificado."
            plan_normalizado = plan.casefold()
            plan_activo = not (
                "high performance" in plan_normalizado
                or "alto rendimiento" in plan_normalizado
            )
        elif salida.stderr.strip():
            plan = f"No se pudo consultar: {salida.stderr.strip()[:180]}"
    except (OSError, subprocess.SubprocessError) as error:
        plan = f"No se pudo consultar: {error}"
    resultados.append(
        {
            "nombre": "Plan de energía",
            "activo": plan_activo,
            "detalle": f"{plan} Un plan equilibrado o economizador puede limitar el rendimiento máximo.",
            "pasos": "En Opciones de energía, selecciona un plan de alto rendimiento si está disponible y es apropiado para tu equipo.",
        }
    )

    servicios = []
    for servicio in ("SysMain", "Fax", "DiagTrack"):
        try:
            actual = psutil.win_service_get(servicio).as_dict()
            servicios.append((servicio, actual.get("status", "desconocido") == "running"))
        except (psutil.Error, OSError):
            continue
    for servicio, activo in servicios:
        resultados.append(
            {
                "nombre": f"Servicio opcional: {servicio}",
                "activo": activo,
                "detalle": (
                    "El servicio está en ejecución; su utilidad depende del equipo y de las funciones que uses."
                    if activo
                    else "El servicio no está en ejecución."
                ),
                "pasos": "Comprueba su función antes de cambiarlo en services.msc. No desactives servicios si no conoces sus dependencias.",
            }
        )
    if not servicios:
        resultados.append(
            {
                "nombre": "Servicios opcionales",
                "activo": None,
                "detalle": "No se pudieron consultar SysMain, Fax o DiagTrack (puede requerir Windows).",
                "pasos": "Abre services.msc y revisa cada servicio manualmente antes de realizar cambios.",
            }
        )
    return resultados


def recolectar_rendimiento():
    disco_ruta = os.environ.get("SystemDrive", "C:") + "\\"
    try:
        disco = psutil.disk_usage(disco_ruta)
    except (OSError, psutil.Error):
        disco = psutil.disk_usage(os.path.abspath(os.sep))

    procesos = []
    for proceso in psutil.process_iter(
        ["pid", "name", "memory_info", "cpu_percent"]
    ):
        try:
            datos = proceso.info
            memoria = datos.get("memory_info")
            procesos.append(
                {
                    "pid": datos.get("pid"),
                    "nombre": datos.get("name") or "Proceso sin nombre",
                    "ram": memoria.rss if memoria else 0,
                    "cpu": float(datos.get("cpu_percent") or 0),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    por_ram = sorted(procesos, key=lambda item: item["ram"], reverse=True)[:6]
    por_cpu = sorted(procesos, key=lambda item: item["cpu"], reverse=True)[:6]
    memoria = psutil.virtual_memory()
    return {
        "cpu": psutil.cpu_percent(interval=None),
        "ram_percent": memoria.percent,
        "ram_usada": memoria.used,
        "ram_total": memoria.total,
        "disco_percent": disco.percent,
        "procesos_ram": por_ram,
        "procesos_cpu": por_cpu,
    }


def formatear_gb(bytes_totales):
    return f"{bytes_totales / (1024 ** 3):.1f} GB"


def color_carga(valor):
    if valor >= 85:
        return COLOR_ROJO
    if valor >= 65:
        return COLOR_AMARILLO
    return COLOR_VERDE


class MonitorApp:
    def __init__(self, raiz):
        self.raiz = raiz
        self.raiz.title("PC-Monitor-Optimizer")
        self.raiz.geometry("960x700")
        self.raiz.minsize(760, 560)
        self.raiz.configure(bg=COLOR_FONDO)
        self.raiz.protocol("WM_DELETE_WINDOW", self.cerrar)
        self.cerrando = False
        self.compacto = False
        self.datos_actuales = None
        self.escaneo_actual = []
        self.cola = queue.Queue()
        self.trabajo_rendimiento_activo = threading.Lock()
        self.ventana_completa = None

        self.configurar_estilos()
        self.crear_interfaz()
        self.raiz.after(100, self.actualizar)
        self.raiz.after(150, self.procesar_cola)

    def configurar_estilos(self):
        estilo = ttk.Style()
        estilo.theme_use("clam")
        estilo.configure(
            "TNotebook",
            background=COLOR_FONDO,
            borderwidth=0,
        )
        estilo.configure(
            "TNotebook.Tab",
            background=COLOR_PANEL,
            foreground=COLOR_TEXTO,
            padding=(12, 8),
        )
        estilo.map("TNotebook.Tab", background=[("selected", "#343945")])
        estilo.configure(
            "Treeview",
            background=COLOR_PANEL,
            fieldbackground=COLOR_PANEL,
            foreground=COLOR_TEXTO,
            rowheight=25,
        )
        estilo.configure(
            "Treeview.Heading",
            background="#343945",
            foreground=COLOR_TEXTO,
            font=("Segoe UI", 9, "bold"),
        )
        for nombre, color in (
            ("Cpu.Horizontal.TProgressbar", COLOR_ACENTO),
            ("Ram.Horizontal.TProgressbar", COLOR_VERDE),
            ("Disco.Horizontal.TProgressbar", COLOR_AMARILLO),
        ):
            estilo.configure(
                nombre,
                troughcolor="#343945",
                background=color,
                bordercolor="#343945",
                lightcolor=color,
                darkcolor=color,
            )

    def crear_interfaz(self):
        encabezado = tk.Frame(self.raiz, bg=COLOR_FONDO)
        encabezado.pack(fill="x", padx=18, pady=(14, 8))
        tk.Label(
            encabezado,
            text="PC-Monitor-Optimizer",
            bg=COLOR_FONDO,
            fg=COLOR_TEXTO,
            font=("Segoe UI", 17, "bold"),
        ).pack(side="left")
        tk.Button(
            encabezado,
            text="Modo Compacto",
            command=self.activar_compacto,
            bg="#343945",
            fg=COLOR_TEXTO,
            activebackground="#454b5a",
            activeforeground=COLOR_TEXTO,
            relief="flat",
            padx=12,
            pady=6,
        ).pack(side="right")

        self.pestanas = ttk.Notebook(self.raiz)
        self.pestanas.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.pestana_monitor = tk.Frame(self.pestanas, bg=COLOR_FONDO)
        self.pestana_config = tk.Frame(self.pestanas, bg=COLOR_FONDO)
        self.pestanas.add(self.pestana_monitor, text="Rendimiento")
        self.pestanas.add(self.pestana_config, text="Configuraciones a desactivar")
        self.crear_panel_rendimiento()
        self.crear_panel_configuraciones()

    def crear_panel_rendimiento(self):
        resumen = tk.Frame(self.pestana_monitor, bg=COLOR_FONDO)
        resumen.pack(fill="x", padx=10, pady=(12, 4))
        self.indicadores = {}
        for clave, etiqueta, estilo in (
            ("cpu", "CPU", "Cpu.Horizontal.TProgressbar"),
            ("ram", "Memoria RAM", "Ram.Horizontal.TProgressbar"),
            ("disco", "Disco", "Disco.Horizontal.TProgressbar"),
        ):
            panel = tk.Frame(resumen, bg=COLOR_PANEL, padx=13, pady=12)
            panel.pack(side="left", fill="x", expand=True, padx=5)
            tk.Label(
                panel,
                text=etiqueta,
                bg=COLOR_PANEL,
                fg=COLOR_SECUNDARIO,
                font=("Segoe UI", 10),
            ).pack(anchor="w")
            valor = tk.Label(
                panel,
                text="--%",
                bg=COLOR_PANEL,
                fg=COLOR_TEXTO,
                font=("Segoe UI", 16, "bold"),
            )
            valor.pack(anchor="w", pady=(2, 6))
            barra = ttk.Progressbar(
                panel, maximum=100, style=estilo, mode="determinate"
            )
            barra.pack(fill="x")
            nota = tk.Label(
                panel,
                text="",
                bg=COLOR_PANEL,
                fg=COLOR_SECUNDARIO,
                font=("Segoe UI", 8),
            )
            nota.pack(anchor="w", pady=(5, 0))
            self.indicadores[clave] = (valor, barra, nota)

        acciones = tk.Frame(self.pestana_monitor, bg=COLOR_FONDO)
        acciones.pack(fill="x", padx=15, pady=(8, 2))
        tk.Label(
            acciones,
            text="Procesos con mayor consumo",
            bg=COLOR_FONDO,
            fg=COLOR_TEXTO,
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")
        tk.Button(
            acciones,
            text="Finalizar proceso seleccionado",
            command=self.finalizar_seleccionado,
            bg="#7a3439",
            fg="white",
            activebackground="#99444b",
            relief="flat",
            padx=10,
            pady=5,
        ).pack(side="right")

        contenedor = tk.Frame(self.pestana_monitor, bg=COLOR_FONDO)
        contenedor.pack(fill="both", expand=True, padx=10, pady=4)
        self.tablas = {}
        for clave, titulo in (("ram", "Top 6 por RAM"), ("cpu", "Top 6 por CPU")):
            panel = tk.Frame(contenedor, bg=COLOR_FONDO)
            panel.pack(side="left", fill="both", expand=True, padx=5)
            tk.Label(
                panel,
                text=titulo,
                bg=COLOR_FONDO,
                fg=COLOR_SECUNDARIO,
                font=("Segoe UI", 9, "bold"),
            ).pack(anchor="w", pady=(3, 5))
            tabla = ttk.Treeview(
                panel,
                columns=("pid", "proceso", "ram", "cpu"),
                show="headings",
                height=8,
                selectmode="browse",
            )
            for col, nombre, ancho in (
                ("pid", "PID", 48),
                ("proceso", "Proceso", 135),
                ("ram", "RAM", 80),
                ("cpu", "CPU", 65),
            ):
                tabla.heading(col, text=nombre)
                tabla.column(col, width=ancho, anchor="w" if col == "proceso" else "center")
            tabla.pack(fill="both", expand=True)
            self.tablas[clave] = tabla
        self.tablas["ram"].bind(
            "<Double-1>", lambda _evento: self.finalizar_seleccionado("ram")
        )
        self.tablas["cpu"].bind(
            "<Double-1>", lambda _evento: self.finalizar_seleccionado("cpu")
        )

    def crear_panel_configuraciones(self):
        barra = tk.Frame(self.pestana_config, bg=COLOR_FONDO)
        barra.pack(fill="x", padx=12, pady=(12, 6))
        tk.Button(
            barra,
            text="Escanear configuraciones",
            command=self.escanear,
            bg="#345d84",
            fg="white",
            activebackground="#416f9c",
            relief="flat",
            padx=12,
            pady=7,
        ).pack(side="left")
        tk.Label(
            barra,
            text="El programa solo detecta y explica; no cambia ajustes automáticamente.",
            bg=COLOR_FONDO,
            fg=COLOR_SECUNDARIO,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=10)

        atajos = tk.Frame(self.pestana_config, bg=COLOR_FONDO)
        atajos.pack(fill="x", padx=12, pady=(0, 8))
        for texto, comando in (
            ("Inicio", lambda: self.abrir_destino("ms-settings:startupapps")),
            ("Segundo plano", lambda: self.abrir_destino("ms-settings:privacy-backgroundapps")),
            ("Efectos visuales", lambda: self.abrir_destino("SystemPropertiesPerformance.exe")),
            ("Energía", lambda: self.abrir_destino("powercfg.cpl")),
            ("Servicios", lambda: self.abrir_destino("services.msc")),
        ):
            tk.Button(
                atajos,
                text=texto,
                command=comando,
                bg="#343945",
                fg=COLOR_TEXTO,
                activebackground="#454b5a",
                relief="flat",
                padx=8,
                pady=5,
            ).pack(side="left", padx=(0, 5))

        self.lista_config = tk.Text(
            self.pestana_config,
            wrap="word",
            bg=COLOR_PANEL,
            fg=COLOR_TEXTO,
            insertbackground=COLOR_TEXTO,
            relief="flat",
            padx=12,
            pady=10,
            font=("Segoe UI", 9),
        )
        self.lista_config.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.lista_config.insert(
            "end", "Pulsa «Escanear configuraciones» para revisar el sistema.\n"
        )
        self.lista_config.configure(state="disabled")

        ia = tk.Frame(self.pestana_config, bg=COLOR_FONDO)
        ia.pack(fill="x", padx=12, pady=(0, 12))
        tk.Label(
            ia,
            text="API Key Gemini (opcional):",
            bg=COLOR_FONDO,
            fg=COLOR_SECUNDARIO,
        ).pack(side="left")
        self.campo_api = tk.Entry(
            ia,
            show="*",
            bg=COLOR_PANEL,
            fg=COLOR_TEXTO,
            insertbackground=COLOR_TEXTO,
            relief="flat",
            width=30,
        )
        self.campo_api.pack(side="left", padx=7, ipady=5)
        tk.Button(
            ia,
            text="Analizar escaneo con IA",
            command=self.analizar,
            bg="#345d84",
            fg="white",
            activebackground="#416f9c",
            relief="flat",
            padx=10,
            pady=5,
        ).pack(side="left")

    def actualizar(self):
        if self.cerrando:
            return
        if self.trabajo_rendimiento_activo.acquire(blocking=False):
            threading.Thread(target=self._recolectar_en_hilo, daemon=True).start()
        self.raiz.after(2000, self.actualizar)

    def _recolectar_en_hilo(self):
        try:
            self.cola.put(("rendimiento", recolectar_rendimiento()))
        except (OSError, psutil.Error) as error:
            self.cola.put(("error_rendimiento", str(error)))
        finally:
            self.trabajo_rendimiento_activo.release()

    def procesar_cola(self):
        if self.cerrando:
            return
        try:
            while True:
                tipo, valor = self.cola.get_nowait()
                if tipo == "rendimiento":
                    self.datos_actuales = valor
                    self.mostrar_rendimiento(valor)
                elif tipo == "error_rendimiento":
                    self.mostrar_error("Monitor", valor)
                elif tipo == "analisis":
                    self.mostrar_analisis(valor)
                elif tipo == "error_analisis":
                    messagebox.showerror("Análisis", valor, parent=self.raiz)
        except queue.Empty:
            pass
        self.raiz.after(150, self.procesar_cola)

    def mostrar_rendimiento(self, datos):
        valores = {
            "cpu": (datos["cpu"], ""),
            "ram": (
                datos["ram_percent"],
                f'{formatear_gb(datos["ram_usada"])} usados / {formatear_gb(datos["ram_total"])}',
            ),
            "disco": (datos["disco_percent"], "Unidad del sistema"),
        }
        for clave, (porcentaje, nota) in valores.items():
            etiqueta, barra, detalle = self.indicadores[clave]
            etiqueta.configure(text=f"{porcentaje:.0f}%", fg=color_carga(porcentaje))
            barra["value"] = porcentaje
            detalle.configure(text=nota)
        for clave, filas in (
            ("ram", datos["procesos_ram"]),
            ("cpu", datos["procesos_cpu"]),
        ):
            tabla = self.tablas[clave]
            tabla.delete(*tabla.get_children())
            for proceso in filas:
                tabla.insert(
                    "",
                    "end",
                    values=(
                        proceso["pid"],
                        proceso["nombre"][:24],
                        formatear_gb(proceso["ram"]),
                        f'{proceso["cpu"]:.1f}%',
                    ),
                )
        if self.compacto and self.raiz.winfo_exists():
            porcentaje = max(
                datos["cpu"], datos["ram_percent"], datos["disco_percent"]
            )
            self.etiqueta_compacta.configure(
                text=(
                    f'CPU: {datos["cpu"]:.0f}% | RAM: {datos["ram_percent"]:.0f}%'
                    f' | DISCO: {datos["disco_percent"]:.0f}%'
                ),
                fg=color_carga(porcentaje),
            )

    def finalizar_seleccionado(self, tabla_nombre=None):
        if tabla_nombre is None:
            tabla_nombre = "ram"
            if not self.tablas["ram"].selection() and self.tablas["cpu"].selection():
                tabla_nombre = "cpu"
        tabla = self.tablas[tabla_nombre]
        seleccion = tabla.selection()
        if not seleccion:
            messagebox.showinfo(
                "Finalizar proceso",
                "Selecciona un proceso de una de las listas.",
                parent=self.raiz,
            )
            return
        valores = tabla.item(seleccion[0], "values")
        pid, nombre = int(valores[0]), str(valores[1])
        if nombre.casefold() in PROCESOS_BLOQUEADOS:
            messagebox.showwarning(
                "Proceso protegido",
                f"No se permite finalizar {nombre}, un proceso crítico de Windows.",
                parent=self.raiz,
            )
            return
        if not messagebox.askyesno(
            "Confirmar",
            f"¿Quieres solicitar la finalización de {nombre} (PID {pid})?",
            parent=self.raiz,
        ):
            return
        try:
            proceso = psutil.Process(pid)
            if (proceso.name() or "").casefold() in PROCESOS_BLOQUEADOS:
                messagebox.showwarning(
                    "Proceso protegido",
                    "El proceso seleccionado es crítico y no se finalizará.",
                    parent=self.raiz,
                )
                return
            proceso.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess) as error:
            messagebox.showerror(
                "No se pudo finalizar",
                f"Windows no permitió finalizar el proceso: {error}",
                parent=self.raiz,
            )

    def escanear(self):
        try:
            self.escaneo_actual = diagnosticar_configuraciones()
            self.lista_config.configure(state="normal")
            self.lista_config.delete("1.0", "end")
            for resultado in self.escaneo_actual:
                activo = resultado["activo"]
                estado = "NO DISPONIBLE" if activo is None else texto_estado(activo)
                self.lista_config.insert(
                    "end",
                    f'[{resultado["nombre"]}] -> Estado actual: {estado}\n'
                    f'Por qué revisarlo: {resultado["detalle"]}\n'
                    f'Cómo hacerlo: {resultado["pasos"]}\n\n',
                )
            self.lista_config.configure(state="disabled")
        except Exception as error:
            self.mostrar_error("Escáner", str(error))

    def abrir_destino(self, destino):
        try:
            if destino.startswith("ms-settings:"):
                subprocess.Popen(["explorer.exe", destino])
            elif destino == "services.msc":
                subprocess.Popen(["mmc.exe", destino])
            else:
                subprocess.Popen([destino])
        except OSError as error:
            messagebox.showerror(
                "No se pudo abrir",
                f"No se pudo abrir {destino}: {error}",
                parent=self.raiz,
            )

    def analizar(self):
        if self.datos_actuales is None:
            messagebox.showinfo(
                "Análisis",
                "Espera a que el monitor obtenga sus primeras métricas.",
                parent=self.raiz,
            )
            return
        datos = self.datos_actuales.copy()
        escaneo = list(self.escaneo_actual)
        api_key = self.campo_api.get().strip()
        threading.Thread(
            target=self._analizar_en_hilo,
            args=(datos, escaneo, api_key),
            daemon=True,
        ).start()

    def _analizar_en_hilo(self, datos, escaneo, api_key):
        try:
            if not api_key:
                texto = self.diagnostico_local(datos, escaneo)
            else:
                texto = self.consultar_gemini(datos, escaneo, api_key)
            self.cola.put(("analisis", texto))
        except (requests.RequestException, ValueError, KeyError) as error:
            self.cola.put(("error_analisis", f"No se pudo completar el análisis: {error}"))
        except Exception as error:
            self.cola.put(("error_analisis", f"No se pudo completar el análisis: {error}"))

    @staticmethod
    def diagnostico_local(datos, escaneo):
        recomendaciones = []
        for nombre, valor in (
            ("CPU", datos["cpu"]),
            ("RAM", datos["ram_percent"]),
            ("Disco", datos["disco_percent"]),
        ):
            if valor >= 85:
                recomendaciones.append(f"{nombre}: carga alta ({valor:.0f}%).")
        if not recomendaciones:
            recomendaciones.append("Las cargas actuales no indican un cuello de botella alto.")
        activos = [
            item["nombre"]
            for item in escaneo
            if item.get("activo") is True
        ]
        if activos:
            recomendaciones.append(
                "Revisa primero, de forma manual, estas opciones detectadas: "
                + ", ".join(activos[:5])
                + ". Desactiva solo lo que reconozcas y no necesites."
            )
        else:
            recomendaciones.append(
                "No hay opciones activas confirmadas por el escáner; revisa el inicio de Windows y las aplicaciones que consumen recursos."
            )
        return "\n\n".join(recomendaciones)

    @staticmethod
    def consultar_gemini(datos, escaneo, api_key):
        configuraciones = "\n".join(
            f'- {item["nombre"]}: {texto_estado(item["activo"])}'
            if item["activo"] is not None
            else f'- {item["nombre"]}: NO DISPONIBLE'
            for item in escaneo
        ) or "Todavía no se ha ejecutado el escáner."
        prompt = (
            "Eres un asistente de diagnóstico de rendimiento de Windows. "
            "Da una guía breve, prudente y priorizada. No recomiendes desactivar "
            "servicios críticos ni afirmes que una opción mejora siempre el rendimiento. "
            "No solicites ni reveles datos personales.\n\n"
            f'CPU: {datos["cpu"]:.1f}%; RAM: {datos["ram_percent"]:.1f}% '
            f'({formatear_gb(datos["ram_usada"])} / {formatear_gb(datos["ram_total"])}); '
            f'Disco: {datos["disco_percent"]:.1f}%.\n'
            f"Escaneo:\n{configuraciones}\n"
            "Indica qué revisar primero y recuerda que los cambios son manuales."
        )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{MODELO_GEMINI}:generateContent"
        )
        respuesta = requests.post(
            url,
            headers={"x-goog-api-key": api_key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=30,
        )
        respuesta.raise_for_status()
        contenido = respuesta.json()
        return contenido["candidates"][0]["content"]["parts"][0]["text"]

    def mostrar_analisis(self, texto):
        ventana = tk.Toplevel(self.raiz)
        ventana.title("Guía de diagnóstico")
        ventana.geometry("520x360")
        ventana.configure(bg=COLOR_FONDO)
        area = tk.Text(
            ventana,
            wrap="word",
            bg=COLOR_PANEL,
            fg=COLOR_TEXTO,
            padx=12,
            pady=12,
            relief="flat",
        )
        area.pack(fill="both", expand=True, padx=12, pady=12)
        area.insert("1.0", texto)
        area.configure(state="disabled")

    def activar_compacto(self):
        if self.compacto:
            return
        self.compacto = True
        self.ventana_completa = self.raiz.geometry()
        for widget in self.raiz.winfo_children():
            widget.pack_forget()
        self.raiz.overrideredirect(True)
        self.raiz.attributes("-topmost", True)
        self.raiz.attributes("-alpha", 0.90)
        self.raiz.geometry("390x78+40+40")
        panel = tk.Frame(self.raiz, bg=COLOR_PANEL, padx=9, pady=6)
        panel.pack(fill="both", expand=True)
        self.etiqueta_compacta = tk.Label(
            panel,
            text="CPU: --% | RAM: --% | DISCO: --%",
            bg=COLOR_PANEL,
            fg=COLOR_VERDE,
            font=("Segoe UI", 9, "bold"),
        )
        self.etiqueta_compacta.pack(anchor="w")
        botones = tk.Frame(panel, bg=COLOR_PANEL)
        botones.pack(anchor="e", pady=(4, 0))
        tk.Button(
            botones,
            text="Liberar Temp",
            command=self.liberar_temporales,
            bg="#343945",
            fg=COLOR_TEXTO,
            relief="flat",
            padx=7,
        ).pack(side="left", padx=3)
        tk.Button(
            botones,
            text="Expandir",
            command=self.desactivar_compacto,
            bg="#345d84",
            fg="white",
            relief="flat",
            padx=7,
        ).pack(side="left", padx=3)
        for widget in (panel, self.etiqueta_compacta):
            widget.bind("<ButtonPress-1>", self.iniciar_arrastre)
            widget.bind("<B1-Motion>", self.arrastrar)

    def iniciar_arrastre(self, evento):
        self._arrastre_x = evento.x_root - self.raiz.winfo_x()
        self._arrastre_y = evento.y_root - self.raiz.winfo_y()

    def arrastrar(self, evento):
        self.raiz.geometry(
            f"+{evento.x_root - self._arrastre_x}+{evento.y_root - self._arrastre_y}"
        )

    def desactivar_compacto(self):
        if not self.compacto:
            return
        self.compacto = False
        for widget in self.raiz.winfo_children():
            widget.destroy()
        self.raiz.overrideredirect(False)
        self.raiz.attributes("-topmost", False)
        self.raiz.attributes("-alpha", 1.0)
        self.raiz.geometry(self.ventana_completa or "960x700")
        self.crear_interfaz()

    def liberar_temporales(self):
        if not messagebox.askyesno(
            "Liberar temporales",
            "Se intentarán borrar archivos temporales sueltos (no carpetas) de tu carpeta TEMP. ¿Continuar?",
            parent=self.raiz,
        ):
            return
        eliminados = 0
        errores = 0
        try:
            with os.scandir(tempfile.gettempdir()) as entradas:
                for entrada in entradas:
                    try:
                        if entrada.is_file(follow_symlinks=False):
                            os.remove(entrada.path)
                            eliminados += 1
                    except OSError:
                        errores += 1
        except OSError as error:
            messagebox.showerror(
                "Limpieza temporal",
                f"No se pudo acceder a la carpeta TEMP: {error}",
                parent=self.raiz,
            )
            return
        mensaje = f"Se eliminaron {eliminados} archivos temporales."
        if errores:
            mensaje += f" Se omitieron {errores} archivos bloqueados o inaccesibles."
        messagebox.showinfo("Limpieza temporal", mensaje, parent=self.raiz)

    def mostrar_error(self, titulo, mensaje):
        messagebox.showerror(titulo, mensaje, parent=self.raiz)

    def cerrar(self):
        self.cerrando = True
        self.raiz.destroy()


def main():
    raiz = tk.Tk()
    MonitorApp(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
