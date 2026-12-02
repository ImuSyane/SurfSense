#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"
export SURFSENSE_LOCAL_DATA_DIR="${SURFSENSE_LOCAL_DATA_DIR:-${ROOT_DIR}/surfsense_data}"
export SURFSENSE_PORT="${SURFSENSE_PORT:-4929}"
export SURFSENSE_BIND="${SURFSENSE_BIND:-0.0.0.0}"
export SURFSENSE_LISTEN="${SURFSENSE_LISTEN:-${SURFSENSE_BIND}:${SURFSENSE_PORT}}"
export SURFSENSE_LOCAL_PUBLIC_PORT="${SURFSENSE_PORT}"
export SURFSENSE_LOCAL_CADDY="${SURFSENSE_LOCAL_CADDY:-/opt/homebrew/bin/caddy}"
export SURFSENSE_LOCAL_CADDYFILE="${ROOT_DIR}/docker/surfsense/caddy/Caddyfile"
export SURFSENSE_LOCAL_FRONTEND_DIR="${ROOT_DIR}/surfsense_local/frontend/dist-web"
export SURFSENSE_HOST_NATIVE=1
export SURFSENSE_USE_BUILT_SPA=1

LOG_DIR="${SURFSENSE_LOCAL_DATA_DIR}/logs"
PID_FILE="${SURFSENSE_LOCAL_DATA_DIR}/headless.pid"
mkdir -p "${LOG_DIR}"

is_running() {
  if [[ -f "${PID_FILE}" ]]; then
    local pid
    pid="$(cat "${PID_FILE}" 2>/dev/null || true)"
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

cmd_start() {
  if is_running; then
    echo "SurfSense headless service is already running (PID $(cat "${PID_FILE}"))."
    return 0
  fi
  echo "Starting SurfSense headless service on http://${SURFSENSE_LISTEN} ..."
  cd "${ROOT_DIR}/surfsense_local/headless"
  nohup /opt/homebrew/bin/node main.ts >> "${LOG_DIR}/headless.log" 2>&1 &
  local pid=$!
  echo "${pid}" > "${PID_FILE}"

  for _ in {1..60}; do
    if [[ -f "${SURFSENSE_LOCAL_DATA_DIR}/api-url" ]]; then
      local api_url
      api_url="$(cat "${SURFSENSE_LOCAL_DATA_DIR}/api-url")"
      if curl -fsS "${api_url}/health" >/dev/null 2>&1; then
        echo "SurfSense ready!"
        echo "  - Local API:  ${api_url}"
        echo "  - Web Portal: http://127.0.0.1:${SURFSENSE_PORT} (Password protected)"
        return 0
      fi
    fi
    if ! kill -0 "${pid}" 2>/dev/null; then
      echo "SurfSense headless exited unexpectedly. Recent logs:" >&2
      tail -n 40 "${LOG_DIR}/headless.log" >&2
      exit 1
    fi
    sleep 1
  done
  echo "Timed out waiting for SurfSense API health. Check ${LOG_DIR}/headless.log" >&2
  exit 1
}

cmd_stop() {
  if ! is_running; then
    echo "SurfSense headless service is not running."
    rm -f "${PID_FILE}"
    return 0
  fi
  local pid
  pid="$(cat "${PID_FILE}")"
  echo "Stopping SurfSense headless service (PID ${pid})..."
  kill -TERM "${pid}" 2>/dev/null || true
  for _ in {1..20}; do
    if ! kill -0 "${pid}" 2>/dev/null; then
      rm -f "${PID_FILE}"
      echo "Stopped."
      return 0
    fi
    sleep 0.5
  done
  kill -KILL "${pid}" 2>/dev/null || true
  rm -f "${PID_FILE}"
  echo "Force stopped."
}

cmd_desktop() {
  echo "Launching SurfSense macOS Desktop window (attached to shared backend)..."
  cd "${ROOT_DIR}/surfsense_local/electron"
  nohup ./node_modules/.bin/electron . >> "${LOG_DIR}/desktop.log" 2>&1 &
  echo "Desktop launched (PID $!)."
}

cmd_status() {
  if is_running; then
    echo "Headless Service: RUNNING (PID $(cat "${PID_FILE}"))"
    if [[ -f "${SURFSENSE_LOCAL_DATA_DIR}/api-url" ]]; then
      echo "Internal API URL: $(cat "${SURFSENSE_LOCAL_DATA_DIR}/api-url")"
    fi
    echo "Web Port URL:     http://127.0.0.1:${SURFSENSE_PORT}"
  else
    echo "Headless Service: STOPPED"
  fi
}

cmd_install_autostart() {
  local plist="${HOME}/Library/LaunchAgents/com.surfsense.headless.plist"
  local runner="${HOME}/Library/Application Support/SurfSense/run-headless.sh"
  mkdir -p "${HOME}/Library/LaunchAgents" "${HOME}/Library/Application Support/SurfSense" "${HOME}/Library/Logs"
  cat > "${runner}" <<RUNNER
#!/usr/bin/env bash
set -euo pipefail
cd "${ROOT_DIR}/surfsense_local/headless"
exec /opt/homebrew/bin/node "${ROOT_DIR}/surfsense_local/headless/main.ts"
RUNNER
  chmod +x "${runner}"
  cat > "${plist}" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.surfsense.headless</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${runner}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${HOME}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>HOME</key>
    <string>${HOME}</string>
    <key>SURFSENSE_LOCAL_DATA_DIR</key>
    <string>${SURFSENSE_LOCAL_DATA_DIR}</string>
    <key>SURFSENSE_PORT</key>
    <string>${SURFSENSE_PORT}</string>
    <key>SURFSENSE_BIND</key>
    <string>${SURFSENSE_BIND}</string>
    <key>SURFSENSE_LISTEN</key>
    <string>${SURFSENSE_LISTEN}</string>
    <key>SURFSENSE_LOCAL_PUBLIC_PORT</key>
    <string>${SURFSENSE_PORT}</string>
    <key>SURFSENSE_PASSWORD</key>
    <string>${SURFSENSE_PASSWORD:-}</string>
    <key>SURFSENSE_LOCAL_SECRET</key>
    <string>${SURFSENSE_LOCAL_SECRET:-}</string>
    <key>SURFSENSE_LOCAL_CADDY</key>
    <string>${SURFSENSE_LOCAL_CADDY}</string>
    <key>SURFSENSE_LOCAL_CADDYFILE</key>
    <string>${SURFSENSE_LOCAL_CADDYFILE}</string>
    <key>SURFSENSE_LOCAL_FRONTEND_DIR</key>
    <string>${SURFSENSE_LOCAL_FRONTEND_DIR}</string>
    <key>SURFSENSE_HOST_NATIVE</key>
    <string>1</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${HOME}/Library/Logs/surfsense-headless.log</string>
  <key>StandardErrorPath</key>
  <string>${HOME}/Library/Logs/surfsense-headless.log</string>
</dict>
</plist>
PLIST
  echo "Wrote LaunchAgent to ${plist}"
}

cmd_uninstall_autostart() {
  local plist="${HOME}/Library/LaunchAgents/com.surfsense.headless.plist"
  launchctl unload "${plist}" 2>/dev/null || true
  rm -f "${plist}"
  echo "Removed LaunchAgent ${plist}"
}

cmd_sync_upstream() {
  echo "Fetching upstream MODSetter/SurfSense main..."
  cd "${ROOT_DIR}"
  git fetch upstream main
  echo "Rebasing current branch ($(git branch --show-current)) onto upstream/main..."
  git rebase upstream/main
  echo "Syncing backend dependencies and rebuilding frontend (desktop + web)..."
  cd "${ROOT_DIR}/surfsense_local"
  uv --directory backend sync
  VITE_API_BASE=/api VITE_SURFSENSE_VERSION="$(cat VERSION)" pnpm --dir frontend build
  VITE_API_BASE=/api VITE_SURFSENSE_RUNTIME=docker VITE_SURFSENSE_VERSION="$(cat VERSION)" pnpm --dir frontend exec vite build --outDir dist-web
  pnpm --dir electron build
  echo "Restarting SurfSense launchd service..."
  launchctl kickstart -k "gui/$(id -u)/com.surfsense.headless" 2>/dev/null || {
    cmd_stop
    cmd_start
  }
  echo "Upstream sync complete! Push your updated fork branch with: git push --force-with-lease origin local-custom"
}

case "${1:-status}" in
  start)               cmd_start ;;
  stop)                cmd_stop ;;
  restart)             cmd_stop; cmd_start ;;
  desktop)             cmd_desktop ;;
  status)              cmd_status ;;
  install-autostart)   cmd_install_autostart ;;
  uninstall-autostart) cmd_uninstall_autostart ;;
  sync-upstream)       cmd_sync_upstream ;;
  *)
    echo "Usage: $0 {start|stop|restart|desktop|status|install-autostart|uninstall-autostart|sync-upstream}" >&2
    exit 1
    ;;
esac
