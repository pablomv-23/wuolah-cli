# wuolah-cli

Herramienta rápida de terminal para **Linux, macOS y Windows** que descarga apuntes de **Wuolah** desde su URL o el portapapeles y elimina automáticamente la publicidad en local usando el motor WebAssembly de **GulagCleaner** (`gulagcleaner_wasm` + `qpdf`), sin abrir el navegador ni subir PDFs a servidores externos.

## Características

- **Multiplataforma real**: funciona de forma nativa en **Linux** (Arch/Omarchy, Ubuntu/Debian, Fedora, openSUSE, Alpine, Void), **macOS** y **Windows 10/11** (`PowerShell` y `CMD`).
- **Descarga directa por URL o portapapeles** (`-p` / alias `wp` y `wi`), con renombrado y creación automática de carpetas.
- **Limpieza local en ~0.3s**: desencripta con `qpdf` y limpia anuncios en local con `gulagcleaner_wasm` (Node.js), eliminando además el prefijo `wuolah-free-` del nombre por defecto.
- **Sesión auto-renovable (30 días)**: usa tu cookie `refreshToken` para renovar el `accessToken` (24 h) automáticamente cuando caduca.
- **Historial inteligente** (`--history`): evita descargas duplicadas y avisa si el autor subió una versión más reciente (`updatedAt`).
- **Modo lote paralelo** (`-b archivo.txt -j 3`): descarga varios apuntes a la vez solapando red y limpieza WASM.
- **Integración de escritorio** (`--hotkey` / `--tui`): descarga directa a `Descargas` / `Downloads` y apertura rápida de archivos/carpetas.

---

## 1. Requisitos

- **Obligatorio**: `python3` (`>= 3.9`).
  - Los instaladores (`install.sh` e `install.ps1`) crean automáticamente un entorno aislado con `requests` si hace falta (compatible con PEP 668 en Linux y sin ensuciar el Python del sistema en Windows).
- **Para limpiar los anuncios de los PDFs en local** (muy recomendado):
  - `nodejs` (`>= 16` recomendado)
  - `qpdf`
- **Para usar el portapapeles (`-p`, `wp`, `wi`, `--hotkey`)**:
  - **Windows**: incluido de forma nativa vía API de Win32 (sin dependencias extra).
  - **Linux Wayland**: `wl-clipboard` (`wl-paste`).
  - **Linux X11**: `xclip` o `xsel`.
  - **macOS**: `pbpaste` (incluido).

---

## 2. Instalación

### En Linux / macOS

Clona el repositorio y ejecuta `install.sh` (detecta `pacman`, `apt`, `dnf`, `zypper`, `apk`, `xbps-install` o `brew` y te ofrece instalar lo que falte):

```bash
git clone https://github.com/pablomv-23/wuolah-cli.git
cd wuolah-cli
bash install.sh
```

Para instalación totalmente desatendida (dependencias + `~/.bashrc` / `~/.zshrc` / `config.fish`):

```bash
bash install.sh --yes
```

Opciones de `install.sh`:
- `--install-deps` / `--no-deps`: instala (u omite) paquetes faltantes del sistema.
- `--shell` / `--no-shell`: añade (u omite) `~/.local/bin` al `PATH` y los alias `wp` y `wi`.
- `--uninstall`: elimina el comando, los módulos y el bloque del shell (conservando `~/.local/state/wuolah`).

### En Windows 10 / 11

Clona o descarga el repositorio, abre **PowerShell** en la carpeta `wuolah-cli` y ejecuta `install.ps1`:

```powershell
git clone https://github.com/pablomv-23/wuolah-cli.git
cd wuolah-cli
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

El instalador de Windows:
1. Detecta si te falta **Python**, **Node.js** o **qpdf** y te ofrece instalarlos automáticamente con `winget` (`Python.Python.3.12`, `OpenJS.NodeJS.LTS`, `QPDF.QPDF`).
2. Instala el proyecto en `%LOCALAPPDATA%\wuolah\` (con entorno virtual aislado para `requests` y motor `cleaner/`).
3. Añade `%LOCALAPPDATA%\wuolah\bin` a tu `PATH` de usuario (`wuolah.cmd` funciona tanto en **PowerShell** como en **Símbolo del sistema / CMD**).
4. Opcionalmente crea los atajos rápidos **`wp`** y **`wi`** (`wp.cmd` / `wi.cmd` y funciones en tu `$PROFILE` de PowerShell).

Para instalación desatendida en Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Yes
```

Opciones de `install.ps1`:
- `-Yes`: acepta automáticamente dependencias faltantes vía `winget` y atajos `wp`/`wi`.
- `-InstallDeps` / `-NoDeps`: instala (u omite) dependencias con `winget`.
- `-Shell` / `-NoShell`: configura (u omite) `wp`/`wi` en CMD y PowerShell `$PROFILE`.
- `-Uninstall`: elimina `%LOCALAPPDATA%\wuolah\bin`, `app`, `venv`, limpia la entrada de `PATH` y los bloques del perfil (conservando tus tokens e historial en `%LOCALAPPDATA%\wuolah\state`).

> **Uso portable sin instalar en Windows**: si ya tienes Python y `requests` (`pip install -r requirements.txt`), puedes ejecutar directamente `.\wuolah.cmd --help` o `python -m wuolah_cli --help` desde la carpeta del repo.

---

## 3. Configurar tu sesión (solo 1 vez cada 30 días)

Wuolah utiliza dos tokens JWT:
- **`token`** (`accessToken`): caduca cada **24 horas**.
- **`refreshToken`**: caduca a los **30 días** y sirve para renovar el `accessToken` de forma automática.

### Cómo conseguir tu `refreshToken` paso a paso

1. Entra en [https://wuolah.com](https://wuolah.com) en tu navegador e inicia sesión.
2. Pulsa `F12` (o clic derecho → *Inspeccionar*).
3. Abre las cookies del sitio:
   - **Chrome / Chromium / Edge / Brave**: pestaña **Application** (o **Aplicación**) → **Cookies** → `https://wuolah.com`.
   - **Firefox**: pestaña **Storage** (o **Almacenamiento**) → **Cookies** → `https://wuolah.com`.
4. Selecciona la cookie **`refreshToken`** y copia su valor completo (`eyJ...`).
5. Ejecuta en tu terminal (Linux, macOS o Windows):
   ```bash
   wuolah --set-refresh
   ```
   *(Lo detecta automáticamente del portapapeles o te pide pegarlo y lo guarda de forma local).*

6. Comprueba el estado de tus tokens:
   ```bash
   wuolah --refresh
   wuolah --token-info
   ```

> **Privacidad**: nunca subas ni compartas tus cookies `token`, `refreshToken` ni tu carpeta de estado local — dan acceso personal a tu cuenta.

---

## 4. Uso rápido

### Descarga básica con URL
```bash
wuolah "https://wuolah.com/apuntes/asignatura/nombre-del-archivo-12345678"
```

### Renombrar o guardar en una carpeta
Si el segundo argumento no termina en `.pdf`, se añade automáticamente; si termina en `/` (o `\` en Windows) o es una carpeta existente, guarda dentro manteniendo el nombre limpio:

```bash
# Linux / macOS
wuolah "https://wuolah.com/apuntes/..." "Tema 4"
wuolah "https://wuolah.com/apuntes/..." ~/Documentos/Apuntes/

# Windows (PowerShell / CMD)
wuolah "https://wuolah.com/apuntes/..." "Tema 4"
wuolah "https://wuolah.com/apuntes/..." "$HOME\Documents\Apuntes\"
```

### Modo rápido con portapapeles (`wp` / `wi`)
Copia la URL de un apunte (`Ctrl + C`) y ejecuta:
```bash
wp                 # descarga con el nombre original limpio
wp "Tema 4"        # descarga y guarda como "Tema 4.pdf"
wi                 # descarga y pregunta el nombre antes de guardar
```

### Descarga en lote en paralelo (`-b`)
Crea un archivo `urls.txt` con una línea por apunte (`URL` o `URL "Nombre"`):
```txt
https://wuolah.com/apuntes/asignatura/tema-1-11111111 "Tema 1"
https://wuolah.com/apuntes/asignatura/tema-2-22222222 "Tema 2"
```
Y descárgalos en paralelo:
```bash
wuolah -b urls.txt -j 3
```

### Historial y resto de opciones
```bash
wuolah --history            # ver todos los archivos descargados
wuolah --history calculo    # filtrar el historial
wuolah --clear-history      # borrar el historial local
wuolah --help               # ver todas las opciones (-f, --no-clean, --keep-prefix, --preflight, -v...)
```

---

## 5. Integración opcional con atajo de teclado (Hyprland / Omarchy)

Si usas **Hyprland / Omarchy**, puedes mapear un atajo en `~/.config/hypr/bindings.lua` (por ejemplo `SUPER + ALT + W`) para descargar cualquier URL de Wuolah que tengas copiada directamente a tu carpeta `Descargas` / `Downloads` con notificaciones efímeras:

```lua
bindd = SUPER ALT, W, Wuolah download, exec, ~/.local/bin/wuolah --hotkey
```

Y para abrir el selector interactivo de carpetas (`--tui <URL>`, compatible con Linux, macOS y Windows):
```bash
wuolah --tui "https://wuolah.com/apuntes/..."
```

---

## Estructura de archivos instalados

### En Linux / macOS
- `~/.local/bin/wuolah`: ejecutable principal.
- `~/.local/share/wuolah/wuolah_cli/`: módulos Python de la CLI.
- `~/.local/share/wuolah/cleaner/`: motor local WebAssembly de GulagCleaner.
- `~/.local/share/wuolah/venv/`: entorno Python (solo si el sistema no incluía `requests`).
- `~/.local/state/wuolah/`: `token`, `refresh_token`, `machine_id` y `history.json` (`chmod 700` / `600`).

### En Windows
- `%LOCALAPPDATA%\wuolah\bin\`: `wuolah.cmd` (y opcionalmente `wp.cmd`, `wi.cmd`).
- `%LOCALAPPDATA%\wuolah\app\`: módulos Python (`wuolah_cli\`) y motor `cleaner\`.
- `%LOCALAPPDATA%\wuolah\venv\`: entorno Python aislado con `requests`.
- `%LOCALAPPDATA%\wuolah\state\`: `token`, `refresh_token`, `machine_id` y `history.json`.

## Créditos y licencia

- Proyecto distribuido bajo licencia **GPL-3.0** (ver [LICENSE](LICENSE)).
- Limpieza local de PDFs basada en **GulagCleaner** (`gulagcleaner_wasm` v0.16.4, licencia GPL-3.0).
