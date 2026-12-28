#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
SHARE_DIR="$HOME/.local/share/wuolah"
STATE_DIR="$HOME/.local/state/wuolah"
PKG_DIR="$SHARE_DIR/wuolah_cli"
CLEANER_DIR="$SHARE_DIR/cleaner"
VENV_DIR="$SHARE_DIR/venv"
TARGET_BIN="$BIN_DIR/wuolah"

MARKER_START="# >>> wuolah-cli >>>"
MARKER_END="# <<< wuolah-cli <<<"

INSTALL_DEPS="ask"
CONFIGURE_SHELL="ask"
ASSUME_YES="no"
DO_UNINSTALL="no"

usage() {
  cat <<'EOF'
Uso: ./install.sh [opciones]

Opciones:
  -y, --yes         Acepta automáticamente instalar dependencias y atajos de shell
  --install-deps    Instala dependencias faltantes del sistema sin preguntar
  --no-deps         No intenta instalar paquetes del sistema
  --shell, --bashrc Añade ~/.local/bin al PATH y alias wp/wi al shell sin preguntar
  --no-shell,
  --no-bashrc       No modifica ~/.bashrc, ~/.zshrc ni config.fish
  --uninstall       Desinstala wuolah y limpia los atajos del shell
  -h, --help        Muestra esta ayuda
EOF
}

while (($# > 0)); do
  case "$1" in
    -y|--yes)
      ASSUME_YES="yes"
      INSTALL_DEPS="yes"
      CONFIGURE_SHELL="yes"
      ;;
    --install-deps)
      INSTALL_DEPS="yes"
      ;;
    --no-deps)
      INSTALL_DEPS="no"
      ;;
    --shell|--bashrc)
      CONFIGURE_SHELL="yes"
      ;;
    --no-shell|--no-bashrc)
      CONFIGURE_SHELL="no"
      ;;
    --uninstall)
      DO_UNINSTALL="yes"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: opción desconocida '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

ask_confirm() {
  local prompt="$1"
  if [[ "$ASSUME_YES" == "yes" ]]; then
    return 0
  fi
  if [[ ! -t 0 ]]; then
    return 1
  fi
  local resp=""
  local resp_lc
  read -r -p "$prompt [S/n] " resp
  resp_lc="$(printf '%s' "$resp" | tr '[:upper:]' '[:lower:]')"
  case "$resp_lc" in
    ""|s|si|sí|y|yes) return 0 ;;
    *) return 1 ;;
  esac
}

run_priv() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  elif command -v doas >/dev/null 2>&1; then
    doas "$@"
  else
    echo "Error: se necesitan permisos de administrador (sudo/doas) para ejecutar: $*" >&2
    return 1
  fi
}

strip_marker_block() {
  local rc_file="$1"
  [[ -f "$rc_file" ]] || return 0
  grep -qF "$MARKER_START" "$rc_file" || return 0
  local tmp_file
  tmp_file="$(mktemp)"
  awk -v start="$MARKER_START" -v end="$MARKER_END" '
    $0 == start { skip=1; next }
    $0 == end { skip=0; next }
    !skip { print }
  ' "$rc_file" > "$tmp_file"
  mv "$tmp_file" "$rc_file"
  echo "[OK] Eliminado bloque wuolah-cli de $rc_file"
}

uninstall_wuolah() {
  rm -f "$TARGET_BIN"
  rm -rf "$PKG_DIR" "$CLEANER_DIR" "$VENV_DIR"
  rmdir "$SHARE_DIR" 2>/dev/null || true

  strip_marker_block "$HOME/.bashrc"
  strip_marker_block "$HOME/.zshrc"
  strip_marker_block "$HOME/.config/fish/config.fish"

  echo "[OK] wuolah desinstalado de $TARGET_BIN y $SHARE_DIR"
  if [[ -d "$STATE_DIR" ]]; then
    echo "[i] Tus tokens e historial locales se conservan en $STATE_DIR (bórralo a mano si quieres)."
  fi
  exit 0
}

if [[ "$DO_UNINSTALL" == "yes" ]]; then
  uninstall_wuolah
fi

detect_pkg_manager() {
  if command -v pacman >/dev/null 2>&1; then
    echo "pacman"
  elif command -v apt-get >/dev/null 2>&1; then
    echo "apt"
  elif command -v dnf >/dev/null 2>&1; then
    echo "dnf"
  elif command -v zypper >/dev/null 2>&1; then
    echo "zypper"
  elif command -v apk >/dev/null 2>&1; then
    echo "apk"
  elif command -v xbps-install >/dev/null 2>&1; then
    echo "xbps"
  elif [[ "$(uname -s)" == "Darwin" ]] && command -v brew >/dev/null 2>&1; then
    echo "brew"
  else
    echo "unknown"
  fi
}

find_node_bin() {
  if command -v node >/dev/null 2>&1; then
    command -v node
    return 0
  fi
  if command -v nodejs >/dev/null 2>&1; then
    command -v nodejs
    return 0
  fi
  local p
  for p in \
    "/opt/homebrew/bin/node" \
    "/usr/local/bin/node" \
    "$HOME/.volta/bin/node" \
    "$HOME/.local/share/mise/shims/node"
  do
    if [[ -x "$p" ]]; then
      echo "$p"
      return 0
    fi
  done
  shopt -s nullglob
  local globs=(
    "$HOME/.local/share/mise/installs/node"/*/bin/node
    "$HOME/.nvm/versions/node"/*/bin/node
    "$HOME/.local/share/fnm/node-versions"/*/installation/bin/node
  )
  shopt -u nullglob
  if ((${#globs[@]} > 0)); then
    echo "${globs[${#globs[@]}-1]}"
    return 0
  fi
  return 1
}

python_is_usable() {
  command -v python3 >/dev/null 2>&1 &&
    python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

has_clipboard_tool() {
  if [[ "$(uname -s)" == "Darwin" ]]; then
    command -v pbpaste >/dev/null 2>&1
    return $?
  fi
  command -v wl-paste >/dev/null 2>&1 ||
    command -v xclip >/dev/null 2>&1 ||
    command -v xsel >/dev/null 2>&1
}

check_and_install_deps() {
  local pm
  pm="$(detect_pkg_manager)"
  local need_python="no"
  local need_requests_or_venv="no"
  local need_node="no"
  local need_qpdf="no"
  local need_clipboard="no"

  python_is_usable || need_python="yes"
  if [[ "$need_python" == "no" ]]; then
    if ! python3 -c "import requests" >/dev/null 2>&1 &&
       ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
      need_requests_or_venv="yes"
    fi
  fi
  find_node_bin >/dev/null 2>&1 || need_node="yes"
  command -v qpdf >/dev/null 2>&1 || need_qpdf="yes"
  has_clipboard_tool || need_clipboard="yes"

  local pkgs=()
  local missing_labels=()

  if [[ "$need_python" == "yes" ]]; then
    missing_labels+=("python3 (>=3.9)")
    case "$pm" in
      pacman|brew) pkgs+=("python") ;;
      apt|dnf|zypper|apk|xbps) pkgs+=("python3") ;;
    esac
  fi

  if [[ "$need_python" == "yes" || "$need_requests_or_venv" == "yes" ]]; then
    case "$pm" in
      pacman) pkgs+=("python-requests") ;;
      apt)
        missing_labels+=("python3-venv/requests")
        pkgs+=("python3-requests" "python3-venv")
        ;;
      dnf|zypper|xbps) pkgs+=("python3-requests") ;;
      apk) pkgs+=("py3-requests") ;;
    esac
  fi

  if [[ "$need_node" == "yes" ]]; then
    missing_labels+=("nodejs")
    case "$pm" in
      brew) pkgs+=("node") ;;
      pacman|apt|dnf|zypper|apk|xbps) pkgs+=("nodejs") ;;
    esac
  fi

  if [[ "$need_qpdf" == "yes" ]]; then
    missing_labels+=("qpdf")
    case "$pm" in
      pacman|apt|dnf|zypper|apk|xbps|brew) pkgs+=("qpdf") ;;
    esac
  fi

  if [[ "$need_clipboard" == "yes" && "$(uname -s)" != "Darwin" ]]; then
    if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
      missing_labels+=("wl-clipboard")
      case "$pm" in
        pacman|apt|dnf|zypper|apk|xbps) pkgs+=("wl-clipboard") ;;
      esac
    elif [[ -n "${DISPLAY:-}" ]]; then
      missing_labels+=("xclip")
      case "$pm" in
        pacman|apt|dnf|zypper|apk|xbps) pkgs+=("xclip") ;;
      esac
    else
      missing_labels+=("wl-clipboard/xclip")
      case "$pm" in
        pacman|apt|dnf|zypper|apk|xbps) pkgs+=("wl-clipboard" "xclip") ;;
      esac
    fi
  fi

  if ((${#missing_labels[@]} == 0)); then
    return 0
  fi

  echo "[*] Dependencias recomendadas/necesarias no detectadas: ${missing_labels[*]}"

  if [[ "$pm" == "unknown" || ${#pkgs[@]} -eq 0 ]]; then
    echo "[!] No se detectó un gestor de paquetes compatible; instala manualmente: ${missing_labels[*]}"
    return 0
  fi

  local should_install="no"
  if [[ "$INSTALL_DEPS" == "yes" ]]; then
    should_install="yes"
  elif [[ "$INSTALL_DEPS" == "ask" ]]; then
    if ask_confirm "¿Instalar paquetes faltantes con '$pm' (${pkgs[*]})?"; then
      should_install="yes"
    fi
  fi

  if [[ "$should_install" != "yes" ]]; then
    return 0
  fi

  case "$pm" in
    pacman)
      run_priv pacman -S --needed --noconfirm "${pkgs[@]}"
      ;;
    apt)
      run_priv apt-get update
      run_priv apt-get install -y "${pkgs[@]}"
      ;;
    dnf)
      run_priv dnf install -y "${pkgs[@]}"
      ;;
    zypper)
      run_priv zypper --non-interactive install "${pkgs[@]}"
      ;;
    apk)
      run_priv apk add --no-cache "${pkgs[@]}"
      ;;
    xbps)
      run_priv xbps-install -Sy "${pkgs[@]}"
      ;;
    brew)
      brew install "${pkgs[@]}"
      ;;
  esac
}

verify_required_repo_files() {
  local required=(
    "$SCRIPT_DIR/wuolah"
    "$SCRIPT_DIR/wuolah_cli/__init__.py"
    "$SCRIPT_DIR/wuolah_cli/cli.py"
    "$SCRIPT_DIR/cleaner/clean.mjs"
    "$SCRIPT_DIR/cleaner/package.json"
    "$SCRIPT_DIR/cleaner/gulagcleaner_wasm.js"
    "$SCRIPT_DIR/cleaner/gulagcleaner_wasm_bg.wasm"
  )
  local item
  for item in "${required[@]}"; do
    if [[ ! -f "$item" ]]; then
      echo "Error: falta un archivo necesario del paquete: $item" >&2
      exit 1
    fi
  done
}

resolve_python_shebang() {
  local active_py
  active_py="$(command -v python3)"

  if [[ -x "/usr/bin/python3" ]] &&
     /usr/bin/python3 -c 'import sys, requests; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    echo "#!/usr/bin/python3"
    return 0
  fi

  if [[ "$active_py" != *"/shims/"* ]] &&
     "$active_py" -c "import requests" >/dev/null 2>&1; then
    echo "#!$active_py"
    return 0
  fi

  echo "[*] Configurando entorno Python aislado en $VENV_DIR..." >&2
  if [[ -d "$VENV_DIR" ]] && ! "$VENV_DIR/bin/python" -c "import sys" >/dev/null 2>&1; then
    rm -rf "$VENV_DIR"
  fi
  if [[ ! -d "$VENV_DIR" ]] && ! "$active_py" -m venv "$VENV_DIR" 2>/dev/null; then
    echo "Error: no se pudo crear el entorno virtual en $VENV_DIR." >&2
    echo "En Ubuntu/Debian instala 'python3-venv' o 'python3-requests' y vuelve a ejecutar ./install.sh" >&2
    exit 1
  fi

  if ! "$VENV_DIR/bin/python" -c "import requests" >/dev/null 2>&1; then
    "$VENV_DIR/bin/python" -m pip install --quiet --upgrade pip requests
  fi
  echo "#!$VENV_DIR/bin/python3"
}

configure_posix_rc() {
  local rc_file="$1"
  touch "$rc_file"
  if grep -qF "$MARKER_START" "$rc_file"; then
    echo "[OK] Los atajos ya estaban en $rc_file"
    return 0
  fi
  cat >> "$rc_file" <<EOF

$MARKER_START
case ":\$PATH:" in
  *":\$HOME/.local/bin:"*) ;;
  *) export PATH="\$HOME/.local/bin:\$PATH" ;;
esac
alias wp='wuolah -p'
alias wi='wuolah -p -i'
$MARKER_END
EOF
  echo "[OK] Añadidos PATH, 'wp' y 'wi' a $rc_file"
  MODIFIED_RCS+=("$rc_file")
}

configure_fish_rc() {
  local fish_rc="$HOME/.config/fish/config.fish"
  mkdir -p "$(dirname "$fish_rc")"
  touch "$fish_rc"
  if grep -qF "$MARKER_START" "$fish_rc"; then
    echo "[OK] Los atajos ya estaban en $fish_rc"
    return 0
  fi
  cat >> "$fish_rc" <<EOF

$MARKER_START
fish_add_path -m "\$HOME/.local/bin"
alias wp 'wuolah -p'
alias wi 'wuolah -p -i'
$MARKER_END
EOF
  echo "[OK] Añadidos PATH, 'wp' y 'wi' a $fish_rc"
  MODIFIED_RCS+=("$fish_rc")
}

setup_shell_integration() {
  MODIFIED_RCS=()
  local targets=()
  local user_shell
  user_shell="$(basename "${SHELL:-bash}")"

  if [[ -f "$HOME/.bashrc" || "$user_shell" == "bash" ]]; then
    targets+=("bash")
  fi
  if [[ -f "$HOME/.zshrc" || "$user_shell" == "zsh" ]]; then
    targets+=("zsh")
  fi
  if [[ -f "$HOME/.config/fish/config.fish" || "$user_shell" == "fish" ]]; then
    targets+=("fish")
  fi
  if ((${#targets[@]} == 0)); then
    targets+=("bash")
  fi

  local t
  for t in "${targets[@]}"; do
    case "$t" in
      bash) configure_posix_rc "$HOME/.bashrc" ;;
      zsh) configure_posix_rc "$HOME/.zshrc" ;;
      fish) configure_fish_rc ;;
    esac
  done
}

verify_required_repo_files
check_and_install_deps

if ! python_is_usable; then
  echo "Error: se necesita Python >= 3.9 instalado en el sistema." >&2
  exit 1
fi

PYTHON_SHEBANG="$(resolve_python_shebang)"

mkdir -p "$BIN_DIR" "$CLEANER_DIR"
rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR"
cp -f "$SCRIPT_DIR/wuolah_cli/"*.py "$PKG_DIR/"
cp -f \
  "$SCRIPT_DIR/cleaner/clean.mjs" \
  "$SCRIPT_DIR/cleaner/package.json" \
  "$SCRIPT_DIR/cleaner/gulagcleaner_wasm.js" \
  "$SCRIPT_DIR/cleaner/gulagcleaner_wasm_bg.wasm" \
  "$CLEANER_DIR/"

{
  printf '%s\n' "$PYTHON_SHEBANG"
  tail -n +2 "$SCRIPT_DIR/wuolah"
} > "$TARGET_BIN"
chmod +x "$TARGET_BIN"

echo "[OK] Ejecutable instalado en $TARGET_BIN"
echo "[OK] Módulos Python instalados en $PKG_DIR"
echo "[OK] Limpiador GulagCleaner instalado en $CLEANER_DIR"

missing_runtime=()
if ! find_node_bin >/dev/null 2>&1; then
  missing_runtime+=("nodejs")
else
  node_path="$(find_node_bin)"
  node_major="$("$node_path" -p 'parseInt(process.versions.node.split(".")[0], 10)' 2>/dev/null || echo 0)"
  if [[ "$node_major" =~ ^[0-9]+$ ]] && ((node_major > 0 && node_major < 16)); then
    echo "[!] Aviso: tu versión de Node.js ($("$node_path" -v)) es antigua; se recomienda Node >= 16 para GulagCleaner WASM."
  fi
fi
command -v qpdf >/dev/null 2>&1 || missing_runtime+=("qpdf")
if ((${#missing_runtime[@]} > 0)); then
  echo "[!] Aviso: sin ${missing_runtime[*]} no se podrán limpiar los anuncios en local (solo descarga el PDF original)."
fi

if ! has_clipboard_tool; then
  echo "[!] Aviso: para usar -p / wp / wi instala 'wl-clipboard' (Wayland) o 'xclip' (X11)."
fi

DO_SHELL="no"
if [[ "$CONFIGURE_SHELL" == "yes" ]]; then
  DO_SHELL="yes"
elif [[ "$CONFIGURE_SHELL" == "ask" ]]; then
  if ask_confirm "¿Añadir ~/.local/bin al PATH y alias 'wp'/'wi' a tu shell?"; then
    DO_SHELL="yes"
  fi
fi

MODIFIED_RCS=()
if [[ "$DO_SHELL" == "yes" ]]; then
  setup_shell_integration
  if ((${#MODIFIED_RCS[@]} > 0)); then
    echo "Recarga tu shell (ej. 'source ${MODIFIED_RCS[0]}') o abre una terminal nueva para activar 'wp' y 'wi'."
  fi
else
  echo "Recuerda añadir ~/.local/bin a tu PATH si no lo tienes ya."
fi

echo ""
echo "Comprobación rápida: wuolah --help"
echo "Primer uso (1 vez cada 30 días):"
echo "  1. Copia tu cookie 'refreshToken' desde wuolah.com en el navegador"
echo "  2. Ejecuta: wuolah --set-refresh"
