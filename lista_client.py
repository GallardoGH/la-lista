# -*- coding: utf-8 -*-
"""La Lista — cliente PC (PC) contra el servidor (192.168.1.9:8802).

Doble clic = abre ventana propia del navegador contra http://192.168.1.9:8802.
NO levanta servidor local ni toca la DB local: el servidor es la unica
fuente (su app.py hace push al USB arbitro tras cada escritura).

Si servidor no responde, levanta el perfil OpenVPN de casa (casa) y reintenta,
igual que el antiguo launcher. Al cerrar la ventana no hay sync que hacer:
servidor ya subio cada escritura al USB.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

SERVER = os.environ.get('LA_LISTA_SERVER', 'http://192.168.1.9:8802')
ROOT = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

VPN_CANDIDATES = [
    r'C:\Program Files\OpenVPN\bin\openvpn.exe',
    r'C:\Program Files (x86)\OpenVPN\bin\openvpn.exe',
]
VPN_CONFIGS = [
    r'C:\Program Files\OpenVPN\config\LaLista\casa.ovpn',
    r'casa.ovpn',
]


def server_ok(timeout=2.0):
    try:
        urllib.request.urlopen(SERVER + '/api/health', timeout=timeout).read()
        return True
    except Exception:
        return False


def vpn_start():
    exe = next((p for p in VPN_CANDIDATES if os.path.exists(p)), None)
    cfg = next((p for p in VPN_CONFIGS if os.path.exists(p)), None)
    if not exe or not cfg:
        return None
    try:
        return subprocess.Popen([exe, '--config', cfg],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=NO_WINDOW)
    except OSError:
        return None


def vpn_stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def find_browser():
    for c in (
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    ):
        if os.path.exists(c):
            return c
    return None


def profile_windows(name):
    """Numero de procesos del navegador vivos usando el perfil de La Lista."""
    cmd = ("$ErrorActionPreference='SilentlyContinue';"
           "(Get-CimInstance Win32_Process -Filter \"Name='" + name + ".exe'\")"
           " | Where-Object { $_.CommandLine -like '*la-lista-window*' }"
           " | Measure-Object | Select-Object -ExpandProperty Count")
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                           capture_output=True, text=True, timeout=15,
                           creationflags=NO_WINDOW)
        return int((r.stdout or '0').strip() or 0)
    except Exception:
        return 1  # duda -> asumir vivo


def wait_window_close(browser):
    name = os.path.splitext(os.path.basename(browser))[0]
    appeared = False
    zeros = 0
    t0 = time.time()
    while True:
        n = profile_windows(name)
        if n > 0:
            appeared = True
            zeros = 0
        elif appeared:
            zeros += 1
            if zeros >= 2:
                break          # ventana cerrada del todo
        elif time.time() - t0 > 40:
            break              # no llego a abrir: no esperar eternamente
        time.sleep(1.5)


def main():
    vpn = None
    if not server_ok():
        vpn = vpn_start()
        if vpn:
            # 17-12 (usuario: "conecta pero tarda"): tras lanzar la VPN, primera espera
            # corta y luego sondeo cada 0.8 s (antes 1.5 s). Margen total 30 s.
            time.sleep(0.8)
            deadline = time.time() + 30       # VPN_WAIT
            while time.time() < deadline and not server_ok(timeout=1.5):
                if vpn.poll() is not None:
                    break
                time.sleep(0.8)
    if not server_ok(timeout=2.5):
        print('La Lista: el servidor (%s) no responde.' % SERVER)
        print('Si estas fuera de casa, revisa que OpenVPN haya conectado (perfil casa).')
        print('Si estas en casa, revisa que el servidor este encendido.')
        if vpn:
            vpn_stop(vpn)
        return 2

    browser = find_browser()
    if not browser:
        os.startfile(SERVER)
        if vpn:
            vpn_stop(vpn)
        return 0
    prof = os.path.join(os.environ.get('LOCALAPPDATA', ROOT), 'la-lista-window')
    subprocess.Popen([browser, '--app=%s' % SERVER,
                      '--user-data-dir=%s' % prof, '--no-first-run',
                      '--no-default-browser-check'], creationflags=NO_WINDOW)
    wait_window_close(browser)
    if vpn:
        vpn_stop(vpn)
    return 0


if __name__ == '__main__':
    sys.exit(main())
