# PC-Monitor-Optimizer

Monitor ligero para Windows 10/11, construido con Tkinter estándar. Muestra CPU, RAM y disco, lista los seis procesos con mayor consumo de CPU y RAM, y ofrece un escáner informativo de configuraciones de Windows. No cambia ajustes del sistema automáticamente.

## Descargar el ejecutable

Cada `push` a `main` compila `PC-Monitor-Optimizer.exe` con GitHub Actions. También puedes iniciar la compilación manualmente desde **Actions > Compilar ejecutable de Windows > Run workflow**. Al terminar, abre la ejecución y descarga el artifact **PC-Monitor-Optimizer-Windows**. Extrae el `.exe` y ejecútalo en Windows; no necesita instalación.

## Uso

- En **Rendimiento**, revisa las métricas y los procesos. Para finalizar uno, selecciónalo, pulsa el botón y confirma. Algunos procesos críticos están protegidos.
- En **Configuraciones a desactivar**, pulsa **Escanear configuraciones**. El resultado muestra el estado detectado, el motivo para revisarlo y pasos manuales; usa los accesos directos para abrir las pantallas oficiales de Windows.
- Pulsa **Modo Compacto** para mostrar el overlay flotante. Arrástralo con el mouse, usa **Liberar Temp** para intentar borrar archivos sueltos de la carpeta TEMP o pulsa **Expandir** para volver a la ventana completa.
- La guía de diagnóstico local funciona sin clave. Opcionalmente, pega una API Key de Google AI Studio para solicitar una recomendación a Gemini 2.5 Flash. La clave se usa solo durante la solicitud y no se guarda en disco.

## Compilar localmente

Con Python instalado, ejecuta `python -m pip install -r requirements.txt` y después `python -m PyInstaller --onefile --noconsole --name PC-Monitor-Optimizer main.py`. Para generar el `.exe`, compila en Windows.
