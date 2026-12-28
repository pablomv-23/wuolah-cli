# wuolah-cli

Herramienta rápida de terminal para descargar apuntes de **Wuolah** desde su URL o el portapapeles y eliminar automáticamente la publicidad en local usando el motor WebAssembly de **GulagCleaner** (`gulagcleaner_wasm` + `qpdf`), sin abrir el navegador ni subir PDFs a servidores externos.

## Características

- **Descarga directa por URL o portapapeles** (`-p` / alias `wp` y `wi`), con renombrado y creación automática de carpetas.
- **Limpieza local en ~0.3s**: desencripta con `qpdf` y limpia anuncios en local con `gulagcleaner_wasm` (Node.js), eliminando además el prefijo `wuolah-free-` del nombre por defecto.
- **Sesión auto-renovable (30 días)**: usa tu cookie `refreshToken` para renovar el `accessToken` (24 h) automáticamente cuando caduca.
- **Historial inteligente** (`--history`): evita descargas duplicadas y avisa si el autor subió una versión más reciente (`updatedAt`).
- **Modo lote paralelo** (`-b archivo.txt -j 3`): descarga varios apuntes a la vez solapando red y limpieza WASM.
- **Integración de escritorio** (`--hotkey` / `--tui`): atajo para descargar directo a `Descargas` / `Downloads` con notificaciones en Omarchy / Linux (`notify-send`).

---

## 1. Requisitos

- **Obligatorio**: `python3` (`>= 3.9`).
  - El instalador usa `requests` del sistema si existe o crea un entorno aislado automáticamente en `~/.local/share/wuolah/venv` (compatible con PEP 668 en Ubuntu 24+, Arch, Debian 12+, Fedora, etc.).
- **Para limpiar los anuncios de los PDFs en local** (muy recomendado):
  - `nodejs` (`>= 16` recomendado)
  - `qpdf`
- **Para usar el portapapeles (`-p`, `wp`, `wi`, `--hotkey`)**:
  - Wayland: `wl-clipboard` (`wl-paste`)
  - X11: `xclip` o `xsel`
  - macOS: `pbpaste` (incluido)

---

## 2. Instalación automática

Clona el repositorio y ejecuta el instalador (detecta tu gestor de paquetes en **Ubuntu/Debian**, **Arch/Omarchy/Manjaro**, **Fedora**, **openSUSE**, **Alpine**, **Void** y **macOS/Homebrew** e instala lo que falte si confirmas):

```bash
git clone <URL_DEL_REPOSITORIO>
cd wuolah-cli
bash install.sh
```

Para instalación totalmente desatendida (instala dependencias faltantes + configura `~/.bashrc` / `~/.zshrc` / `config.fish`):

```bash
bash install.sh --yes
```

Opciones del instalador:
- `--install-deps` / `--no-deps`: instala (o omite) paquetes faltantes del sistema.
- `--shell` / `--no-shell`: añade (o omite) `~/.local/bin` al `PATH` y los alias `wp` y `wi`.
- `--uninstall`: elimina el comando, los módulos y el bloque del shell (conservando `~/.local/state/wuolah` por si quieres mantener tus tokens/historial).

### Atajos añadidos en el shell

El instalador puede añadir este bloque a `~/.bashrc`, `~/.zshrc` o `config.fish`:

```bash
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
alias wp='wuolah -p'
alias wi='wuolah -p -i'
```

Recarga tu shell tras instalar (`source ~/.bashrc` o `source ~/.zshrc`).

---

## 3. Configurar tu sesión (solo 1 vez cada 30 días)

Wuolah utiliza dos tokens JWT:
- **`token`** (`accessToken`): caduca cada **24 horas**.
- **`refreshToken`**: caduca a los **30 días** y sirve para renovar el `accessToken` de forma automática.

### Cómo conseguir tu `refreshToken` paso a paso

1. Entra en [https://wuolah.com](https://wuolah.com) en tu navegador e inicia sesión.
2. Pulsa `F12` (o clic derecho → *Inspeccionar*).
3. Abre las cookies del sitio:
   - **Chrome / Chromium / Brave**: pestaña **Application** (o **Aplicación**) → **Cookies** → `https://wuolah.com`.
   - **Firefox**: pestaña **Storage** (o **Almacenamiento**) → **Cookies** → `https://wuolah.com`.
4. Selecciona la cookie **`refreshToken`** y copia su valor completo (`eyJ...`).
5. Ejecuta en la terminal:
   ```bash
   wuolah --set-refresh
   ```
   *(Lo detecta del portapapeles o te pide pegarlo y lo guarda con permisos `600` en `~/.local/state/wuolah/refresh_token`).*

6. Comprueba el estado de tus tokens:
   ```bash
   wuolah --refresh
   wuolah --token-info
   ```

> **Privacidad**: nunca subas ni compartas tus cookies `token`, `refreshToken` ni `~/.local/state/wuolah/` — dan acceso personal a tu cuenta.

---

## 4. Uso rápido

### Descarga básica con URL
```bash
wuolah "https://wuolah.com/apuntes/asignatura/nombre-del-archivo-12345678"
```

### Renombrar o guardar en una carpeta
Si el segundo argumento no termina en `.pdf`, se añade automáticamente; si termina en `/` o es una carpeta existente, guarda dentro manteniendo el nombre limpio:

```bash
wuolah "https://wuolah.com/apuntes/..." "Tema 4"
wuolah "https://wuolah.com/apuntes/..." ~/Documentos/Apuntes/
wuolah "https://wuolah.com/apuntes/..." ~/Documentos/Apuntes/"Tema 4"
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

Y para abrir un selector interactivo en terminal flotante (`--tui <URL>`):
```bash
wuolah --tui "https://wuolah.com/apuntes/..."
```

---

## Estructura de archivos instalados

- `~/.local/bin/wuolah`: ejecutable principal.
- `~/.local/share/wuolah/wuolah_cli/`: módulos Python de la CLI.
- `~/.local/share/wuolah/cleaner/`: motor local WebAssembly de GulagCleaner.
- `~/.local/share/wuolah/venv/`: entorno Python (solo si el sistema no incluía `requests`).
- `~/.local/state/wuolah/`: `token`, `refresh_token`, `machine_id` y `history.json` (`chmod 700` / `600`).

## Créditos y licencia

- Proyecto distribuido bajo licencia **GPL-3.0** (ver [LICENSE](LICENSE)).
- Limpieza local de PDFs basada en **GulagCleaner** (`gulagcleaner_wasm` v0.16.4, licencia GPL-3.0).
